import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from backend.app import create_app
from scripts.users import provision

HEADER = 'feedback_id,channel,created_at,store_id,rating,text\n'
FIRST = 'FB-1,online_review,2026-07-13T01:15:00,S1,,  Queue was slow.  \n'
SECOND = 'FB-2,call_centre_ticket,2026-07-13T02:00:00,,,Original supplied transcript\n'


def test_offline_organizer_import_is_atomic_original_and_never_cloud_bound(tmp_path, monkeypatch):
    stores = tmp_path / 'stores.csv'
    stores.write_text('store_id,store_name,region\nS1,Test Store,West\n')
    monkeypatch.setenv('TRUGVOX_STORE_MASTER', str(stores))
    monkeypatch.setenv('TRUGVOX_MODE', 'offline')
    local = TestClient(create_app(tmp_path, 'operator'))
    admin = {'Authorization':'Bearer operator'}
    scoped = provision(tmp_path, 'scoped-admin', 'admin', ['West'], hr=True)

    def upload(text, headers=admin, client=local):
        return client.post('/api/v1/import/organizer', headers=headers, files={'file':('feedback.csv',text.encode())})

    assert upload(HEADER + FIRST, {'Authorization':'Bearer '+scoped}).status_code == 403
    assert upload(HEADER + FIRST + SECOND).json()['inserted'] == 2
    assert upload(HEADER + FIRST + SECOND).json()['existing'] == 2
    extra = 'FB-3,in_app,2026-07-13T02:15:00,S1,3,Some feedback\n'
    assert upload(HEADER + extra + FIRST.replace('Queue','Line')).status_code == 409
    assert upload(HEADER + extra + SECOND.replace('FB-2','FB-3')).status_code == 422

    with sqlite3.connect(tmp_path/'trugvox.db') as db:
        records = {p['source_feedback_id']: (cid,created,p) for cid,created,raw in
                   db.execute('SELECT id,created,payload FROM complaints') if (p:=json.loads(raw))}
        assert set(records) == {'FB-1','FB-2'}
        first, received, payload = records['FB-1']
        from datetime import datetime
        assert received == datetime.fromisoformat('2026-07-13T01:15:00+05:30').timestamp()
        assert payload['text'] == '  Queue was slow.  ' and payload['rating'] is None
        assert records['FB-2'][2]['store_id'] is None
        assert db.execute('SELECT count(*) FROM jobs').fetchone()[0] == 2

    review = local.post('/api/v1/complaints/'+first+'/review', headers=admin,
                        json={'version':1,'note':'Reviewed','severity':'low','actionable':True,'department':'Store Ops'})
    assert review.status_code == 200
    assert local.post('/api/v1/incidents', headers=admin,
                      json={'complaint_id':first,'title':'Review case','department':'Store Ops','note':'Follow up'}).status_code == 201
    with sqlite3.connect(tmp_path/'trugvox.db') as db:
        assert db.execute('SELECT count(*) FROM outbox').fetchone()[0] == 0
        assert db.execute('SELECT count(*) FROM delivery_jobs').fetchone()[0] == 0

    monkeypatch.setenv('TRUGVOX_MODE','online')
    online = TestClient(create_app(tmp_path, 'operator'))
    assert upload(HEADER + FIRST, client=online).status_code == 409
    assert online.get('/api/v1/complaints', headers=admin).json() == []
    assert online.get('/api/v1/complaints/'+first, headers=admin).status_code == 404

def test_cross_channel_duplicate_review_is_versioned_and_scoped(tmp_path):
    app = create_app(tmp_path, 'operator')
    caller = TestClient(app)
    admin = {'Authorization':'Bearer operator'}
    evidence = 'The dairy freezer was warm during the evening shift.'
    ids = []
    for channel, text, restricted in [
        ('online',evidence,False), ('staff',evidence.upper(),False), ('call_centre',evidence,True),
    ]:
        saved = caller.post('/api/v1/complaints', headers={**admin,'Idempotency-Key':channel},
                            json={'channel':channel,'store_id':'S1','region':'West','text':text,'sensitive_hr':restricted})
        assert saved.status_code == 201
        ids.append(saved.json()['id'])
    ordinary = {'Authorization':'Bearer '+provision(tmp_path,'reviewer','reviewer',['West'])}
    read_only = {'Authorization':'Bearer '+provision(tmp_path,'viewer','viewer',['West'])}
    url = '/api/v1/duplicates'
    assert len(caller.get(url,headers=admin).json()['pairs']) == 3
    pair = caller.get(url,headers=ordinary).json()['pairs'][0]
    assert {pair['first']['id'],pair['second']['id']} == set(ids[:2])
    path = url+'/decision'
    body = {'first':ids[0],'second':ids[1],'version':0,'state':'LINKED','note':'Same reported freezer'}
    assert caller.post(path,headers=read_only,json=body).status_code == 403
    assert caller.post(path,headers=ordinary,json={**body,'second':ids[2]}).status_code == 404
    assert caller.post(path,headers=ordinary,json=body).status_code == 200
    assert caller.post(path,headers=ordinary,json=body).status_code == 409
    assert caller.get(url,headers=ordinary).json()['pairs'][0]['state'] == 'LINKED'
    with sqlite3.connect(tmp_path/'trugvox.db') as db:
        assert db.execute('SELECT actor,version FROM duplicate_decision_history').fetchall() == [('reviewer',1)]
        assert db.execute('SELECT count(*) FROM complaints').fetchone()[0] == 3

@pytest.mark.parametrize('mode', ['offline', 'online'])
def test_local_checkpoint_hash_gate_and_taxonomy_routing(tmp_path, monkeypatch, mode):
    import hashlib

    tax = tmp_path/'taxonomy.csv'
    tax.write_text('issue_type_id,issue_type,owner_function,policy_severity_floor,is_actionable_category,description\n'
                   'IT01,Queue,Store Ops,high,1,Queue\n')
    taxonomy_hash = hashlib.sha256(tax.read_bytes()).hexdigest()
    model = tmp_path/'weights.json'
    model.write_text(json.dumps({'schema':'rt05-sparse-text-v1','taxonomy_sha256':taxonomy_hash,
                                 'models':{target:{'priors':{label:0},'denominators':{label:1},'weights':{}}
                                           for target,label in [('issue_type_id','IT01'),('severity','low'),('actionable','1')]}}))
    monkeypatch.setenv('TRUGVOX_MODE', mode)
    monkeypatch.setenv('TRUGVOX_LOCAL_CHECKPOINT',str(model))
    monkeypatch.setenv('TRUGVOX_LOCAL_CHECKPOINT_SHA256',hashlib.sha256(model.read_bytes()).hexdigest())
    monkeypatch.setenv('TRUGVOX_ISSUE_TAXONOMY',str(tax))
    run = create_app(tmp_path/'trusted','operator')
    caller = TestClient(run)
    admin = {'Authorization':'Bearer operator'}
    evidence = caller.post('/api/v1/complaints', headers={**admin,'Idempotency-Key':'local-model'},
                           json={'text':'Long wait at checkout','store_id':'S1','region':'West','channel':'online'}).json()
    assert run.state.inference_worker.run_once() == 'DONE'
    prediction = caller.get('/api/v1/complaints/'+evidence['id'],headers=admin).json()['prediction']
    assert prediction['provider'] == 'local'
    assert prediction['execution_mode'] == mode
    assert prediction['severity'] == 'high'
    assert prediction['owner_department'] == 'Store Ops'
    assert prediction['evidence'][0]['quote'] == 'Long wait at checkout'
    tax.write_text(tax.read_text().replace('Queue,Store Ops','Queue,Digital'))
    rejected = TestClient(create_app(tmp_path/'altered','operator')).get('/api/v1/health').json()
    assert rejected['inference'] == 'UNAVAILABLE' and 'failed verification' in rejected['reason']


def test_near_duplicate_reports_are_matched_across_channels(tmp_path):
    from backend.duplicates import similarity, normalized
    assert similarity(normalized('Freezer in aisle 4 was warm and ice cream melted tonight'),
                      normalized('freezer in aisle 4 was warm, ice cream melted tonight!')) >= 0.6
    caller = TestClient(create_app(tmp_path, 'operator'))
    admin = {'Authorization':'Bearer operator'}
    rows = [('online','Freezer in aisle 4 was warm and the ice cream had melted tonight'),
            ('staff','Freezer in aisle 4 was warm, ice cream had melted tonight. Raised ticket.'),
            ('call_centre','Billing counter queue took forty minutes and only one till open')]
    ids = [caller.post('/api/v1/complaints', headers={**admin,'Idempotency-Key':'near-'+c},
                       json={'channel':c,'store_id':'S1','region':'West','text':t}).json()['id'] for c,t in rows]
    pairs = caller.get('/api/v1/duplicates', headers=admin).json()['pairs']
    assert len(pairs) == 1 and pairs[0]['match'] == 'near' and 0.6 <= pairs[0]['similarity'] < 1
    assert {pairs[0]['first']['id'], pairs[0]['second']['id']} == set(ids[:2])
    decision = {'first':ids[0],'second':ids[2],'version':0,'state':'LINKED','note':'Not the same'}
    assert caller.post('/api/v1/duplicates/decision', headers=admin, json=decision).status_code == 422


def test_live_feedback_is_analysed_before_a_bulk_organizer_import(tmp_path, monkeypatch):
    stores = tmp_path / 'stores.csv'
    stores.write_text('store_id,store_name,region\nS1,Test Store,West\n')
    monkeypatch.setenv('TRUGVOX_STORE_MASTER', str(stores))
    monkeypatch.setenv('TRUGVOX_MODE', 'offline')

    class Engine:
        provider = 'local'
        version = 'test'
        def analyze_feedback(self, text, payload):
            raise AssertionError('not called by claim')

    app = create_app(tmp_path, 'operator', intelligence_engine=Engine())
    client = TestClient(app)
    admin = {'Authorization': 'Bearer operator'}
    assert client.post('/api/v1/import/organizer', headers=admin,
                       files={'file': ('feedback.csv', (HEADER + FIRST + SECOND).encode())}).status_code == 201
    live = client.post('/api/v1/customer/online', json={'text': 'Freezer broken today', 'rating': 1, 'store': 'S1'},
                       headers={'Idempotency-Key': 'live-1'}).json()['feedback_id']
    job = app.state.inference_worker.claim()
    assert job is not None and job['complaint_id'] == live
