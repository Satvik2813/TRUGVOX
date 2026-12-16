import json
import sqlite3
import pytest
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.delivery import DeliveryWorker, SupabaseDelivery
from backend.transports import ConflictError
from scripts.users import provision
from tests.test_offline import AUTH, PAYLOAD, submit

def setup(tmp_path):
    app = create_app(tmp_path, 'test-token')
    c = TestClient(app)
    own = submit(c).json()['id']
    other = c.post('/api/v1/complaints', headers={**AUTH, 'Idempotency-Key':'other'}, json={**PAYLOAD,'store_id':'S-2'}).json()['id']
    hr = c.post('/api/v1/complaints', headers={**AUTH, 'Idempotency-Key':'hr'}, json={**PAYLOAD,'sensitive_hr':True}).json()['id']
    viewer = provision(tmp_path, 'viewer', 'viewer', ['West'], ['S-1'])
    reviewer = provision(tmp_path, 'reviewer', 'reviewer', ['West'], ['S-1'])
    return app,c,own,other,hr,{'Authorization':'Bearer '+viewer},{'Authorization':'Bearer '+reviewer}

def test_scoped_reads_counts_exports_and_direct_ids(tmp_path):
    app,c,own,other,hr,viewer,reviewer = setup(tmp_path)
    assert c.get('/api/v1/me',headers=viewer).json()['role']=='viewer'
    assert c.get('/api/v1/analytics',headers=viewer).json()['total']==1
    assert c.get('/api/v1/search',headers=viewer).json()['total']==1
    assert c.get('/api/v1/reports/regional?region=West',headers=viewer).json()['total']==1
    assert len(c.get('/api/v1/jobs',headers=viewer).json())==1
    assert len(c.get('/api/v1/delivery',headers=viewer).json()['events'])==1
    assert c.get('/api/v1/operations/analytics',headers=viewer).json()['stores']=={'S-1':1}
    for cid in [other,hr]:
        for suffix in ['', '/privacy', '/media']:
            assert c.get('/api/v1/complaints/'+cid+suffix,headers=viewer).status_code==404
    csv=c.get('/api/v1/reports/complaints.csv',headers=viewer).text
    assert own in csv and other not in csv and hr not in csv
    assert c.get('/api/v1/complaints/'+own,headers=viewer).status_code==200

def test_write_scope_hr_and_revocation(tmp_path):
    app,c,own,other,hr,viewer,reviewer=setup(tmp_path)
    assert c.post('/api/v1/complaints',headers={**viewer,'Idempotency-Key':'x'},json=PAYLOAD).status_code==403
    assert c.post('/api/v1/complaints',headers={**reviewer,'Idempotency-Key':'x'},json={**PAYLOAD,'region':'East'}).status_code==403
    body={'version':1,'note':'Reviewed','severity':'high','actionable':True,'department':'Digital'}
    assert c.post('/api/v1/complaints/'+other+'/review',headers=reviewer,json=body).status_code==404
    assert c.post('/api/v1/complaints/'+own+'/review',headers=reviewer,json={**body,'department':'HR'}).status_code==403
    assert c.post('/api/v1/complaints/'+own+'/review',headers=reviewer,json=body).status_code==200
    history=c.get('/api/v1/complaints/'+own,headers=reviewer).json()['history']
    assert json.loads(history[-1]['detail'])['actor']=='reviewer'
    with sqlite3.connect(tmp_path/'trugvox.db') as db:
        db.execute("UPDATE local_users SET active=0 WHERE id='reviewer'")
    assert c.get('/api/v1/me',headers=reviewer).status_code==401

def test_incident_hr_scope_and_import_prevalidation(tmp_path):
    app,c,own,other,hr,viewer,reviewer=setup(tmp_path)
    iid=c.post('/api/v1/incidents',headers=AUTH,json={'complaint_id':own,'title':'Private concern','department':'HR','note':'Sensitive'}).json()['id']
    assert c.get('/api/v1/incidents/'+iid,headers=viewer).status_code==404
    assert c.get('/api/v1/complaints/'+own,headers=viewer).status_code==404
    assert c.get('/api/v1/analytics',headers=viewer).json()['total']==0
    raw=b'text,store_id,region,channel\nNew,S-1,West,staff\nOutside,S-2,West,staff\n'
    assert c.post('/api/v1/import/csv',headers=reviewer,files={'file':('x.csv',raw)}).status_code==403
    assert c.get('/api/v1/analytics',headers=AUTH).json()['total']==3

def test_delivery_snapshot_order_and_disabled_mode(tmp_path):
    app=create_app(tmp_path,'test-token'); c=TestClient(app); cid=submit(c).json()['id']
    c.post('/api/v1/complaints/'+cid+'/review',headers=AUTH,json={'version':1,'note':'Review','severity':'medium','actionable':True,'department':'Digital'})
    received=[]
    def handler(eid,snapshot,expected):
        received.append((eid,snapshot,expected)); return {'version':expected+1}
    w=DeliveryWorker(tmp_path/'trugvox.db',handler)
    assert w.run_once(now=10)=='DISABLED' and not received
    w.enabled=True
    assert w.run_once(now=10)=='DONE'
    assert received[0][1]['review'] is None
    assert w.run_once(now=11)=='DONE'
    assert received[1][1]['review']['note']=='Review' and received[1][2]==1
    assert w.run_once(now=12)=='IDLE'
    assert all(e['status']=='DONE' for e in c.get('/api/v1/delivery',headers=AUTH).json()['events'])

def test_delivery_retry_expired_lease_conflict_and_restart(tmp_path):
    app=create_app(tmp_path,'test-token'); c=TestClient(app); cid=submit(c).json()['id']
    calls=[]
    def broken(*args):
        calls.append(1); raise RuntimeError('secret-provider-token')
    w=DeliveryWorker(tmp_path/'trugvox.db',broken,enabled=True)
    assert w.run_once(now=10)=='PENDING'
    assert w.run_once(now=11)=='IDLE'
    assert len(calls)==1
    claimed=w.claim(30)
    assert claimed and w.claim(31) is None
    w2=DeliveryWorker(tmp_path/'trugvox.db',lambda *args:{'version':1},enabled=True)
    assert w2.run_once(now=151)=='DONE'
    with pytest.raises(ValueError):
        w.complete(claimed,'DONE',{'version':1},now=152)
    submit(c,'new')
    w3=DeliveryWorker(tmp_path/'trugvox.db',lambda *args: (_ for _ in ()).throw(ConflictError()),enabled=True)
    assert w3.run_once(now=200)=='CONFLICT'
    rows=c.get('/api/v1/delivery',headers=AUTH).json()['events']
    assert all('secret-provider-token' not in (r['error'] or '') for r in rows)

def test_lost_response_recovery_preserves_remote_review():
    class Fake:
        def compare_and_swap(self,cid,expected,document):
            self.doc=document
            raise ConflictError()
        def get_complaint(self,cid):
            return {'version':3,'payload':self.doc,'human_review':{'note':'cloud correction'}}
    handler=SupabaseDelivery(Fake(),'organization')
    result=handler('event',{'id':'cid','version':1,'payload':PAYLOAD,'review':None,'status':'ANALYSIS_PENDING','checksum':None},0)
    assert result['version']==3

def test_outbox_snapshot_is_immutable(tmp_path):
    c=TestClient(create_app(tmp_path,'test-token')); submit(c)
    with sqlite3.connect(tmp_path/'trugvox.db') as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE outbox SET snapshot='{}'")

def test_delivery_exhaustion_manual_retry_and_audit(tmp_path):
    app=create_app(tmp_path,'test-token');c=TestClient(app);submit(c)
    def broken(*args):raise RuntimeError('private')
    worker=DeliveryWorker(tmp_path/'trugvox.db',broken,enabled=True)
    for attempt in range(8):
        assert worker.run_once(now=10000*(attempt+1))==('FAILED' if attempt==7 else 'PENDING')
    event=c.get('/api/v1/delivery',headers=AUTH).json()['events'][0]
    assert event['attempts']==8
    viewer=provision(tmp_path,'viewer','viewer')
    assert c.post('/api/v1/delivery/'+event['id']+'/retry',headers={'Authorization':'Bearer '+viewer},json={'note':'retry'}).status_code==403
    reviewer=provision(tmp_path,'reviewer','reviewer')
    assert c.post('/api/v1/delivery/'+event['id']+'/retry',headers={'Authorization':'Bearer '+reviewer},json={'note':'retry'}).status_code==403
    assert c.post('/api/v1/delivery/'+event['id']+'/retry',headers=AUTH,json={'note':'Provider access restored'}).status_code==200
    retried=c.get('/api/v1/delivery',headers=AUTH).json()['events'][0]
    assert retried['status']=='PENDING' and retried['attempts']==0

def test_hr_authorized_reader_and_region_intersection(tmp_path):
    app,c,own,other,hr,viewer,reviewer=setup(tmp_path)
    hr_token=provision(tmp_path,'hr-reviewer','reviewer',['West'],['S-1'],True)
    assert len(c.get('/api/v1/complaints',headers={'Authorization':'Bearer '+hr_token}).json())==2
    wrong_region=provision(tmp_path,'east','viewer',['East'],['S-1'])
    assert c.get('/api/v1/analytics',headers={'Authorization':'Bearer '+wrong_region}).json()['total']==0
    hr_incident=c.post('/api/v1/incidents',headers={'Authorization':'Bearer '+hr_token},json={'complaint_id':hr,'title':'HR follow-up','department':'HR','note':'Authorized reviewer'}).json()['id']
    assert c.get('/api/v1/incidents/'+hr_incident,headers={'Authorization':'Bearer '+hr_token}).status_code==200

def test_backup_contains_no_plaintext_scoped_tokens(tmp_path):
    app,c,own,other,hr,viewer,reviewer=setup(tmp_path)
    with sqlite3.connect(tmp_path/'trugvox.db') as db:
        stored=str(db.execute('SELECT * FROM local_users').fetchall())
    assert viewer['Authorization'][7:] not in stored
    assert reviewer['Authorization'][7:] not in stored
