import json

import httpx
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.delivery import SupabaseDelivery
from backend.transports import SupabaseAdapter
from scripts.users import provision
from tests.test_offline import AUTH, submit


def fixture(tmp_path):
    app = create_app(tmp_path, 'test-token')
    client = TestClient(app)
    cid = submit(client).json()['id']
    iid = client.post('/api/v1/incidents', headers=AUTH, json={
        'complaint_id':cid,'title':'Local incident','department':'Digital','note':'Opened'}).json()['id']
    workspace = app.state.workspace_sync
    remote = dict(id=iid, complaint_id=cid, organization_id='org', title='Cloud incident',
                  state='ASSIGNED', department='Digital', version=7, sensitive_hr=False, history=[],
                  complaint=dict(region='West', store_id='S-1', sensitive_hr=False))
    calls = []

    def provider(request):
        if request.method == 'GET':
            return httpx.Response(200, json=[remote])
        event = json.loads(request.content)
        calls.append(event)
        if request.url.path.endswith('/trugvox_write_workspace'):
            return httpx.Response(409)
        if event['p_document']['expected_cloud_version'] != remote['version']:
            return httpx.Response(409)
        remote['version'] += 1
        return httpx.Response(200, json={'event_id':event['p_event']})

    http = httpx.Client(transport=httpx.MockTransport(provider))
    workspace.cloud = SupabaseDelivery(SupabaseAdapter(http, 'https://local.test', 'key', 'user', enabled=True), 'org')
    with workspace.queue.connect() as db:
        db.execute('INSERT INTO cloud_receipts VALUES(?,?,?)',(cid,1,'parent'))
    assert workspace.run_once() == 'CONFLICT'
    eid = client.get('/api/v1/delivery/workspace',headers=AUTH).json()['events'][0]['id']
    return client, workspace, iid, cid, remote, calls, '/api/v1/delivery/workspace/'+eid+'/conflict'


def decide(client, path, action, token):
    return client.post(path, headers=AUTH, json={'action':action,'review_token':token,'note':'Reviewed both versions'})


def advance(client, iid):
    assert client.patch('/api/v1/incidents/'+iid,headers=AUTH,json={
        'version':1,'state':'ASSIGNED','department':'Digital','note':'Local assignment'}).status_code==200


def test_keep_cloud_retires_reviewed_edits_and_future_change_checks_cloud_version(tmp_path):
    c, worker, iid, cid, remote, calls, path = fixture(tmp_path)
    advance(c,iid)
    reviewed = c.get(path,headers=AUTH).json()
    assert reviewed['local']['version']==2 and reviewed['remote']['version']==7
    assert decide(c,path,'keep_cloud',reviewed['review_token']).json()['superseded']==2
    assert worker.run_once()=='IDLE' and len(calls)==1
    assert c.get('/api/v1/incidents/'+iid,headers=AUTH).json()['version']==2
    assert c.patch('/api/v1/incidents/'+iid,headers=AUTH,json={
        'version':2,'state':'ACKNOWLEDGED','department':'Digital','note':'New action'}).status_code==200
    assert worker.run_once()=='DONE'
    assert calls[-1]['p_document']['expected_cloud_version']==7
    assert [e['note'] for e in calls[-1]['p_document']['history']]==['New action']
    with worker.queue.connect() as db:
        detail=json.loads(db.execute("SELECT detail FROM audit WHERE complaint_id=? AND event='INCIDENT_DELIVERY_RECONCILED'",(cid,)).fetchone()[0])
    assert detail['action']=='keep_cloud' and detail['superseded']==2


def test_publish_local_rejects_stale_decisions_and_detects_a_later_cloud_edit(tmp_path):
    c, worker, iid, _, remote, calls, path = fixture(tmp_path)
    first = c.get(path,headers=AUTH).json()['review_token']
    advance(c,iid)
    assert decide(c,path,'publish_local',first).status_code==409
    current = c.get(path,headers=AUTH).json()['review_token']
    remote['version']=8
    assert decide(c,path,'publish_local',current).status_code==409
    token = c.get(path,headers=AUTH).json()['review_token']
    replacement = decide(c,path,'publish_local',token).json()['replacement_event_id']
    assert decide(c,path,'publish_local',token).status_code==409
    remote['version']=9
    assert worker.run_once()=='CONFLICT'
    assert calls[-1]['p_document']['expected_cloud_version']==8
    assert calls[-1]['p_document']['history'][0]['note'].startswith('Administrator reconciliation:')
    new_path='/api/v1/delivery/workspace/'+replacement+'/conflict'
    assert decide(c,new_path,'publish_local',c.get(new_path,headers=AUTH).json()['review_token']).status_code==200
    assert worker.run_once()=='DONE'


def test_requires_scoped_admin_and_cloud_hr_access(tmp_path):
    c, _, _, _, remote, _, path = fixture(tmp_path)
    reviewer=provision(tmp_path,'r','reviewer',['West'],['S-1'])
    assert c.get(path,headers={'Authorization':'Bearer '+reviewer}).status_code==403
    outside=provision(tmp_path,'outside','admin',['West'],['S-2'])
    assert c.get(path,headers={'Authorization':'Bearer '+outside}).status_code==404
    remote['sensitive_hr']=True
    admin=provision(tmp_path,'admin','admin',['West'],['S-1'])
    assert c.get(path,headers={'Authorization':'Bearer '+admin}).status_code==404
