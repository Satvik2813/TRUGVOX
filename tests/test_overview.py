from fastapi.testclient import TestClient
from backend.app import create_app
from scripts.users import provision
from tests.test_offline import AUTH, PAYLOAD

def test_overview_filters_counts_and_scope(tmp_path):
    c=TestClient(create_app(tmp_path,'test-token'))
    ids=[]
    for key,body in [('a',PAYLOAD),('b',{**PAYLOAD,'region':'East','store_id':'S-2','channel':'online'}),
                     ('h',{**PAYLOAD,'sensitive_hr':True})]:
        ids.append(c.post('/api/v1/complaints',headers={**AUTH,'Idempotency-Key':key},json=body).json()['id'])
    c.post('/api/v1/incidents',headers=AUTH,json={'complaint_id':ids[0],'title':'Till failure','department':'Digital','note':'Staff evidence'})
    c.post('/api/v1/complaints/'+ids[0]+'/review',headers=AUTH,json={'version':1,'note':'Confirmed','department':'Digital','severity':'high','actionable':True})
    r=c.get('/api/v1/overview?region=East',headers=AUTH).json()
    assert r['total']==1 and r['channels']=={'online':1} and r['open_incidents']==0
    token=provision(tmp_path,'west','viewer',['West'],['S-1'])
    headers={'Authorization':'Bearer '+token}
    r=c.get('/api/v1/overview',headers=headers).json()
    assert r['total']==1 and r['open_incidents']==1 and r['reviewed_high_critical']==1
    assert r['filters']=={'regions':['West'],'stores':['S-1']}
    assert sum(d['count'] for d in r['activity'])==1
    assert c.get('/api/v1/overview?store=S-2',headers=headers).json()['total']==0
    assert c.get('/api/v1/overview').status_code==401

def test_empty_overview_and_assets(tmp_path):
    c=TestClient(create_app(tmp_path,'test-token'))
    r=c.get('/api/v1/overview',headers=AUTH).json()
    assert r['total']==r['open_incidents']==r['stores']==0
    assert r['activity']==[] and r['incidents']==[]
    assert c.get('/shell.css').status_code==200
    assert c.get('/shell.js').status_code==200
