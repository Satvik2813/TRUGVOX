import json

import httpx
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.delivery import SupabaseDelivery
from backend.transports import SupabaseAdapter
from backend.workspace_sync import WorkspaceSync
from scripts.users import provision
from tests.test_offline import AUTH, PAYLOAD, submit


class FixtureModel:
    def analyze(self, text):
        return dict(issue_type_id='fixture', severity='medium', actionable=True, confidence=.8,
                    model_version='test-only', evidence=[dict(start=0,end=4,quote=text[:4])])


def test_local_records_flow_to_normalized_rpc_after_restart(tmp_path):
    c = TestClient(create_app(tmp_path,'test-token', intelligence_engine=FixtureModel(), taxonomy={'fixture'}))
    cid = submit(c).json()['id']
    body = dict(complaint_id=cid,title='Checkout incident',department='Digital',note='Staff observed')
    iid = c.post('/api/v1/incidents',headers=AUTH,json=body).json()['id']
    assert c.patch(f'/api/v1/incidents/{iid}',headers=AUTH,
                   json=dict(version=1,state='ASSIGNED',department='Digital',note='Assigned')).status_code == 200
    prediction = c.post(f'/api/v1/complaints/{cid}/predict',headers=AUTH).json()
    assert c.post(f'/api/v1/complaints/{cid}/predict',headers=AUTH).json()['id'] == prediction['id']
    assert c.get(f'/api/v1/complaints/{cid}',headers=AUTH).json()['prediction']['id'] == prediction['id']
    assert c.get('/api/v1/analytics',headers=AUTH).json()['classified'] == 1
    dates = dict(region='West',period_start='2020-01-01',period_end='2099-12-31')
    report = c.post('/api/v1/reports/regional/publications',headers=AUTH,json=dates).json()
    assert c.post('/api/v1/reports/regional/publications',headers=AUTH,json=dates).json()['id'] == report['id']
    assert report['summary'] == dict(total=1,reviewed=0,incidents=1)
    assert len(c.get('/api/v1/delivery/workspace',headers=AUTH).json()['events']) == 4
    seen = []

    def server(request):
        assert request.url.path == '/rest/v1/rpc/trugvox_write_workspace'
        event = json.loads(request.content)
        seen.append(event)
        return httpx.Response(200,json={'event_id':event['p_event']})

    with httpx.Client(transport=httpx.MockTransport(server)) as client:
        cloud = SupabaseDelivery(SupabaseAdapter(client,'https://example.test','key','user',enabled=True),'org')
        restarted = create_app(tmp_path,'test-token')
        sync = WorkspaceSync(tmp_path/'trugvox.db',cloud)
        assert sync.run_once() == 'DONE'  # Only the independent summary can go first.
        assert sync.run_once() == 'IDLE'
        with restarted.state.delivery_worker.db() as db:
            db.execute('INSERT INTO cloud_receipts VALUES(?,?,?)',(cid,1,'fixture-complaint-receipt'))
        assert [sync.run_once() for _ in range(4)] == ['DONE','DONE','DONE','IDLE']
    assert [event['p_kind'] for event in seen] == ['report','incident','incident','prediction']
    assert seen[0]['p_document']['summary'] == report['summary'] and 'evidence' not in seen[0]['p_document']
    assert [event['p_document']['version'] for event in seen if event['p_kind']=='incident'] == [1,2]
    assert seen[2]['p_document']['history'][0]['id'] == seen[1]['p_document']['history'][0]['id']
    assert seen[3]['p_document']['evidence'][0]['quote'] == PAYLOAD['text'][:4]


def test_store_scope_cannot_publish_and_missing_model_cannot_enqueue(tmp_path):
    c = TestClient(create_app(tmp_path,'test-token'))
    cid = submit(c).json()['id']
    assert c.post(f'/api/v1/complaints/{cid}/predict',headers=AUTH).status_code == 503
    token = provision(tmp_path,'reviewer','reviewer',['West'],['S-1'])
    assert c.post('/api/v1/reports/regional/publications',headers={'Authorization':'Bearer '+token},
                  json=dict(region='West',period_start='2020-01-01',period_end='2099-12-31')).status_code == 403
    assert c.get('/api/v1/delivery/workspace',headers=AUTH).json()['events'] == []


def test_conflicted_incident_blocks_its_next_revision_without_blocking_other_work(tmp_path):
    app = create_app(tmp_path,'test-token')
    c = TestClient(app)
    cid = submit(c).json()['id']
    iid = c.post('/api/v1/incidents',headers=AUTH,
        json=dict(complaint_id=cid,title='Fixture',department='Digital',note='Opened')).json()['id']
    c.patch(f'/api/v1/incidents/{iid}',headers=AUTH,
            json=dict(version=1,state='ASSIGNED',department='Digital',note='Assigned'))
    c.post('/api/v1/reports/regional/publications',headers=AUTH,
           json=dict(region='West',period_start='2020-01-01',period_end='2099-12-31'))
    with app.state.delivery_worker.db() as db:
        db.execute('INSERT INTO cloud_receipts VALUES(?,?,?)',(cid,1,'fixture'))
    seen = []
    def server(request):
        event = json.loads(request.content)
        seen.append(event['p_kind'])
        if event['p_kind']=='incident':
            return httpx.Response(409)
        return httpx.Response(200,json={'event_id':event['p_event']})

    with httpx.Client(transport=httpx.MockTransport(server)) as client:
        cloud = SupabaseDelivery(SupabaseAdapter(client,'https://example.test','key','user',enabled=True),'org')
        worker = WorkspaceSync(tmp_path/'trugvox.db',cloud)
        assert [worker.run_once() for _ in range(3)] == ['CONFLICT','DONE','IDLE']
    assert seen == ['incident','report']


def test_admin_can_retry_a_held_prediction_delivery(tmp_path):
    import json as _json
    import sqlite3 as _sqlite3
    from fastapi.testclient import TestClient as _Client
    from backend.app import create_app as _create
    caller = _Client(_create(tmp_path, 'operator'))
    created = caller.post('/api/v1/customer/online', json={'text': 'Queue was long', 'rating': 2, 'store': 'unknown'},
                          headers={'Idempotency-Key': 'retry-1'}).json()
    with _sqlite3.connect(tmp_path / 'trugvox.db') as c:
        c.execute("INSERT INTO delivery_jobs(id,key,payload,state) VALUES('ev1','prediction:p1',?,'CONFLICT')",
                  (_json.dumps({'kind': 'prediction', 'id': 'p1', 'complaint_id': created['feedback_id']}),))
    admin = {'Authorization': 'Bearer operator'}
    assert caller.post('/api/v1/delivery/workspace/ev1/retry', json={'note': ''}, headers=admin).status_code == 422
    assert caller.post('/api/v1/delivery/workspace/ev1/retry', json={'note': 'Registered model version'}, headers=admin).json()['state'] == 'PENDING'
    assert caller.post('/api/v1/delivery/workspace/ev1/retry', json={'note': 'again'}, headers=admin).status_code == 422
    with _sqlite3.connect(tmp_path / 'trugvox.db') as c:
        assert c.execute("SELECT count(*) FROM audit WHERE event='WORKSPACE_DELIVERY_RETRY'").fetchone()[0] == 1
