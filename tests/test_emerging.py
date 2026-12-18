import json
from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.emerging import WEEK, detect, utc_start, week_of
from backend.intelligence import Prediction
from scripts.users import provision
from tests.test_offline import AUTH, PAYLOAD

DAY = date(2026, 1, 12)


def prediction(issue='fixture-a'):
    return Prediction(issue_type_id=issue, severity='medium', actionable=True, confidence=.8,
                      model_version='test-only', evidence=[{'start':0,'end':3,'quote':PAYLOAD['text'][:3]}])


def records(location, day, count, issue, *, offset=0):
    region, store = location
    return [dict(id=f'{region}/{store}/{day}/{issue}/{index+offset}', region=region, store_id=store,
                 created=utc_start(day)+index+offset, prediction=prediction(issue)) for index in range(count)]


def test_low_volume_scope_and_deterministic_cap():
    rows = []
    for region, store in [('West','A'),('West','B'),('West','C'),('East','A')]:
        location = (region,store)
        for index in range(1,9):
            rows.extend(records(location, DAY-index*WEEK, 3, 'fixture-b'))
        rows.extend(records(location, DAY, 2, 'fixture-a'))
        rows.extend(records(location, DAY, 1, 'fixture-b', offset=2))
    result = detect(DAY, rows, {})
    flags = result['flags']
    assert result['candidate_count'] == 4 and len(flags) == result['flag_limit'] == 3
    assert [f['region'] for f in flags] == ['East','West','West']
    assert {f['pattern'] for f in flags} == {'multi_region'}
    for flag in flags:
        assert flag['observed']==2 and flag['expected']==0 and flag['basis']=='feedback_volume'
        assert all(item['complaint_id'].startswith(f"{flag['region']}/{flag['store_id']}/") for item in flag['evidence'])
    assert detect(DAY, list(reversed(rows)), {})['candidate_count'] == 4


def test_footfall_explains_higher_volume_and_sparse_history_is_insufficient():
    location=('West','A')
    rows=records(location,DAY,20,'fixture-a') + records(location,DAY,80,'fixture-b',offset=20)
    footfall={(location,DAY):1000}
    for index in range(1,9):
        prior=DAY-index*WEEK
        rows.extend(records(location,prior,2,'fixture-a'))
        rows.extend(records(location,prior,98,'fixture-b',offset=2))
        footfall[location,prior]=100
    assert detect(DAY,rows,{})['flags'][0]['issue_type_id']=='fixture-a'
    assert detect(DAY,rows,footfall)['flags']==[]
    sparse=[row for row in rows if week_of(row['created']) in (DAY,DAY-WEEK)]
    assert detect(DAY,sparse,{})['eligible_stores']==0


def test_store_signal_with_stable_peers_and_single_report_never_flags():
    rows=[]
    for store in ('A','B','C','D'):
        location=('West',store)
        for index in range(1,9):
            rows.extend(records(location,DAY-index*WEEK,5,'fixture-b'))
        rows.extend(records(location,DAY,2 if store=='A' else 1,'fixture-a'))
        rows.extend(records(location,DAY,1,'fixture-b',offset=2))
    assert [(flag['store_id'],flag['pattern'],flag['peer_stores']) for flag in detect(DAY,rows,{})['flags']]==[
        ('A','store',3)]


def test_unclassified_history_does_not_turn_model_rollout_into_a_signal():
    location=('West','A')
    rows=records(location,DAY,4,'fixture-a')
    footfall={(location,DAY):1000}
    for index in range(1,9):
        prior=DAY-index*WEEK
        rows.extend({**row,'prediction':None} for row in records(location,prior,5,'fixture-b'))
        footfall[location,prior]=1000
    assert detect(DAY,rows,footfall)['eligible_stores']==0


def test_endpoint_respects_scope_and_uses_as_of_predictions_and_exposure(tmp_path):
    app=create_app(tmp_path,'test-token')
    c=TestClient(app)
    week=week_of(datetime.now(timezone.utc).timestamp())-WEEK
    cutoff=utc_start(week+WEEK)
    assert c.get('/api/v1/emerging-issues').status_code==401
    admin=provision(tmp_path,'limited','admin',['West'],['S-1'])
    auth={'Authorization':'Bearer '+admin}
    source=dict(region='West',store_id='S-1',week=str(week),visits=400,
                available_at=datetime.fromtimestamp(cutoff, timezone.utc).isoformat())
    assert c.put('/api/v1/emerging-issues/footfall',headers=auth,json=source).status_code==200
    assert c.put('/api/v1/emerging-issues/footfall',headers=auth,json={**source,'visits':500}).status_code==409
    assert c.put('/api/v1/emerging-issues/footfall',headers=auth,json={**source,'store_id':'S-2'}).status_code==403
    assert c.put('/api/v1/emerging-issues/footfall',headers=auth,json={**source,'available_at':'2000-01-01T00:00:00Z'}).status_code==422
    qualifying=[]
    future_prediction=None
    with app.state.workspace_sync.queue.connect() as db:
        for store in ('S-1','S-2'):
            for period in [week]+[week-index*WEEK for index in range(1,9)]:
                for index in range(5):
                    target=period==week and index<3
                    cid=f'{store}/{period}/{index}'
                    created=utc_start(period)+60+index
                    payload={**PAYLOAD,'store_id':store,'sensitive_hr':period==week and index==3}
                    db.execute('INSERT INTO complaints(id,idempotency,payload,status,created) VALUES(?,?,?,?,?)',
                               (cid,cid,json.dumps(payload),'ANALYSIS_PENDING',created))
                    result=prediction('fixture-a' if target or (period==week and index==3) else 'fixture-b')
                    predicted=cutoff if target and index==2 else created+1
                    db.execute("INSERT INTO local_predictions VALUES(?,?,?,?)",('p-'+cid,cid,result.model_dump_json(),predicted))
                    if period==week and store=='S-1':
                        if index<2:
                            qualifying.append(cid)
                        if index==2:
                            future_prediction=cid
            # A future revision must leave the already validated result eligible.
        db.execute('INSERT INTO local_predictions VALUES(?,?,?,?)',
                   ('future-revision',qualifying[0],prediction('fixture-b').model_dump_json(),cutoff+1))
        for index in range(1,9):
            prior=week-index*WEEK
            db.execute('INSERT INTO weekly_footfall VALUES(?,?,?,?,?,?)',
                       ('West','S-1',str(prior),utc_start(prior+WEEK),400,'fixture'))
        db.execute('INSERT INTO weekly_footfall VALUES(?,?,?,?,?,?)',
                   ('West','S-1',str(week),cutoff+60,900,'fixture'))
    report=c.get('/api/v1/emerging-issues',headers=auth,params={'week':str(week)}).json()
    flag,=report['flags']
    assert flag['store_id']=='S-1' and flag['basis']=='footfall' and flag['exposure']==400
    assert flag['observed']==2 and [item['complaint_id'] for item in flag['evidence']]==qualifying
    assert future_prediction not in [item['complaint_id'] for item in flag['evidence']]
    assert c.get('/api/v1/emerging-issues',headers=auth,params={'week':str(week+timedelta(days=1))}).status_code==422


def test_imported_organizer_history_counts_with_labels_added_after_import(tmp_path):
    # Imported records are labelled after import by the pinned model from their own text; those labels count for
    # the week the record belongs to. A live record labelled after the week's close still does not count.
    app = create_app(tmp_path, 'test-token')
    c = TestClient(app)
    week = week_of(datetime.now(timezone.utc).timestamp()) - 3 * WEEK
    labelled_later = datetime.now(timezone.utc).timestamp()
    with app.state.workspace_sync.queue.connect() as db:
        for source in ('organizer_csv', None):
            store = 'S-1' if source else 'S-2'
            for period in [week] + [week - index * WEEK for index in range(1, 9)]:
                for index in range(5):
                    cid = f'{store}/{period}/{index}'
                    created = utc_start(period) + 60 + index
                    payload = {**PAYLOAD, 'store_id': store, **({'intake_source': source} if source else {})}
                    db.execute('INSERT INTO complaints(id,idempotency,payload,status,created) VALUES(?,?,?,?,?)',
                               (cid, cid, json.dumps(payload), 'ANALYSIS_PENDING', created))
                    issue = 'fixture-a' if period == week and index < 3 else 'fixture-b'
                    db.execute('INSERT INTO local_predictions VALUES(?,?,?,?)',
                               ('p-' + cid, cid, prediction(issue).model_dump_json(), labelled_later))
    report = c.get('/api/v1/emerging-issues', headers=AUTH, params={'week': str(week)}).json()
    assert report['eligible_stores'] == 1
    flag, = report['flags']
    assert flag['store_id'] == 'S-1' and flag['issue_type_id'] == 'fixture-a' and flag['observed'] == 3
