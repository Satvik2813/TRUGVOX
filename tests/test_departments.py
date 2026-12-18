import json
import sqlite3

from fastapi.testclient import TestClient

from backend.app import create_app
from scripts.users import provision


def auth(token):
    return {'Authorization': 'Bearer ' + token}


def complaint(client, name, *, store='S1', region='West', hr=False):
    response = client.post('/api/v1/complaints', headers={**auth('operator'), 'Idempotency-Key':name},
                           json={'text':name, 'channel':'staff', 'store_id':store, 'region':region, 'sensitive_hr':hr})
    assert response.status_code == 201
    return response.json()['id']


def review(client, cid, department='Digital', version=1, actionable=True):
    response = client.post(f'/api/v1/complaints/{cid}/review', headers=auth('operator'),
                           json={'version':version,'note':'Test routing','severity':'high','actionable':actionable,
                                 'department':department})
    assert response.status_code == 200, response.text


def test_department_queue_filters_permissions_routes_and_audits(tmp_path):
    client = TestClient(create_app(tmp_path, 'operator'))
    digital = auth(provision(tmp_path, 'digital', 'reviewer', ['West'], ['S1'], department='Digital'))
    viewer = auth(provision(tmp_path, 'digital-view', 'viewer', ['West'], department='Digital'))
    hr = auth(provision(tmp_path, 'hr', 'reviewer', ['West'], hr=True, department='HR'))
    ordinary = auth(provision(tmp_path, 'ordinary', 'reviewer'))
    visible = complaint(client, 'Visible original')
    wrong_store = complaint(client, 'Wrong store', store='S2')
    wrong_region = complaint(client, 'Wrong region', region='East')
    other_department = complaint(client, 'Supply Chain case')
    restricted = complaint(client, 'Restricted evidence', hr=True)
    suppressed = complaint(client, 'Human marked non-actionable')
    complaint(client, 'Unassigned complaint')

    for cid in (visible, wrong_store, wrong_region):
        review(client, cid)
    review(client, other_department, 'Supply Chain')
    review(client, restricted, 'HR')
    review(client, suppressed, actionable=False)
    with sqlite3.connect(tmp_path / 'trugvox.db') as connection:
        for cid in (other_department, suppressed):
            payload = json.dumps({'actionable':True, 'owner_department':'Digital','severity':'medium'})
            connection.execute('INSERT INTO local_predictions VALUES(?,?,?,?)', (cid, cid, payload, 1))

    queue = '/api/v1/department/queue'
    root = '/api/v1/department/complaints/'
    assert client.get('/departments').status_code == 200
    assert client.get(queue).status_code == 401
    assert client.get(queue, headers=ordinary).status_code == 403
    assert client.get('/api/v1/complaints', headers=digital).status_code == 403
    assert client.get('/api/v1/export.csv', headers=digital).status_code == 403
    assert client.get(queue + '?department=HR', headers=digital).status_code == 403
    for cid in (wrong_store, wrong_region, other_department, restricted, suppressed):
        assert client.get(root + cid, headers=digital).status_code == 404
        assert client.get(root + cid + '/media/image', headers=digital).status_code == 404
    assert client.get(queue, headers=hr).json()['total'] == 1
    assert client.get(queue, headers=auth('operator')).json()['total'] == 5
    result = client.get(queue, headers=digital).json()
    assert [item['id'] for item in result['items']] == [visible]
    assert 'text' not in result['items'][0]
    assert result['items'][0]['routing_source'] == 'human_review'
    details = client.get(root + visible, headers=digital).json()
    assert details['text'] == 'Visible original'

    path = root + visible + '/followup'
    followup = {'state':'ACKNOWLEDGED','note':'Call the store','route':details['route'],'version':0}
    assert client.post(path, headers=viewer, json=followup).status_code == 403
    assert client.post(path, headers=digital, json={**followup,'state':'RESOLVED'}).status_code == 409
    assert client.post(path, headers=digital, json=followup).status_code == 200
    assert client.post(path, headers=digital, json=followup).status_code == 409
    assert client.get(queue + '?state=ACKNOWLEDGED', headers=digital).json()['total'] == 1
    history = client.get(root + visible, headers=digital).json()['history']
    assert [(item['actor'], item['state'], item['note']) for item in history] == [('digital','ACKNOWLEDGED','Call the store')]

    review(client, visible, 'Supply Chain', version=2)
    assert client.get(root + visible, headers=digital).status_code == 404
    assert client.post(path, headers=auth('operator'), json={**followup,'version':1}).status_code == 409
    with sqlite3.connect(tmp_path / 'trugvox.db') as connection:
        connection.execute("UPDATE local_users SET active=0 WHERE id='digital'")
        assert connection.execute(
            "SELECT count(*) FROM audit WHERE complaint_id=? AND event='DEPARTMENT_FOLLOWUP'", (visible,)
        ).fetchone()[0] == 1
    assert client.get(queue, headers=digital).status_code == 401


def test_incident_assignment_overrides_review_and_can_route_to_another_department(tmp_path):
    client = TestClient(create_app(tmp_path, 'operator'))
    cid = complaint(client, 'Routed evidence')
    review(client, cid)
    ops = auth(provision(tmp_path, 'ops', 'reviewer', department='Store Ops'))
    incident = client.post('/api/v1/incidents', headers=auth('operator'),
                           json={'complaint_id':cid,'title':'New incident','department':'Store Ops','note':'Investigate'})
    assert incident.status_code in (200, 201), incident.text
    detail = client.get('/api/v1/department/complaints/' + cid, headers=ops)
    assert detail.json()['routing_source'] == 'incident'
    assert detail.json()['department'] == 'Store Ops'

def test_evaluation_artifacts_are_admin_only(tmp_path, monkeypatch):
    result = tmp_path / 'competition'
    result.mkdir()
    (result / 'score.json').write_text('{"primary_score":0.4}', encoding='utf-8')
    (result / 'R5_predictions.csv').write_text('feedback_id,issue_type_id,severity,actionable\n', encoding='utf-8')
    monkeypatch.setenv('TRUGVOX_COMPETITION_DIR', str(result))
    client = TestClient(create_app(tmp_path / 'app', 'operator'))
    reader = auth(provision(tmp_path / 'app', 'reader', 'viewer'))
    assert client.get('/api/v1/evaluation', headers=reader).status_code == 403
    assert client.get('/api/v1/evaluation/download/predictions', headers=reader).status_code == 403
    measured = client.get('/api/v1/evaluation', headers=auth('operator')).json()
    assert measured['metrics']['primary_score'] == 0.4
    assert 'in-sample' in measured['split']
    assert client.get('/api/v1/evaluation/download/predictions', headers=auth('operator')).status_code == 200
    assert client.get('/api/v1/evaluation/download/zip', headers=auth('operator')).status_code == 404


def test_one_complaint_with_several_problems_reaches_each_owner_department(tmp_path):
    client = TestClient(create_app(tmp_path, 'operator'))
    cid = complaint(client, 'Potatoes rotten, AC not working, security rude')
    supply = auth(provision(tmp_path, 'supply', 'reviewer', ['West'], ['S1'], department='Supply Chain'))
    ops = auth(provision(tmp_path, 'ops', 'reviewer', ['West'], ['S1'], department='Store Ops'))
    hr = auth(provision(tmp_path, 'hr', 'reviewer', ['West'], hr=True, department='HR'))
    extra = lambda issue, dept, severity, quote, start: {'issue_type_id': issue, 'owner_department': dept, 'severity': severity,
        'actionable': True, 'evidence': {'start': start, 'end': start + len(quote), 'quote': quote}}
    result = {'issue_type_id': 'IT15', 'actionable': True, 'owner_department': 'Supply Chain', 'severity': 'low',
              'additional_issues': [extra('IT11', 'Store Ops', 'low', 'AC not working', 17),
                                    extra('IT03', 'HR', 'low', 'security rude', 33),
                                    extra('IT14', 'Supply Chain', 'low', 'Potatoes rotten', 0)]}
    with sqlite3.connect(tmp_path / 'trugvox.db') as connection:
        connection.execute('INSERT INTO local_predictions VALUES(?,?,?,?)', (cid, cid, json.dumps(result), 1))
    queue, root = '/api/v1/department/queue', '/api/v1/department/complaints/'
    everything = client.get(queue, headers=auth('operator')).json()['items']
    assert sorted((item['department'], tuple(item['issues'])) for item in everything) == [
        ('HR', ('IT03',)), ('Store Ops', ('IT11',)), ('Supply Chain', ('IT15',))]  # extra in the main department is not repeated
    for headers, department in ((supply, 'Supply Chain'), (ops, 'Store Ops'), (hr, 'HR')):
        items = client.get(queue, headers=headers).json()['items']
        assert [(item['id'], item['department']) for item in items] == [(cid, department)]
    # Each department follows up on its own route; one department's progress does not change another's.
    ops_case = client.get(root + cid, headers=ops).json()
    saved = client.post(root + cid + '/followup', headers=ops,
                        json={'state': 'ACKNOWLEDGED', 'note': 'AC technician called', 'route': ops_case['route'], 'version': 0})
    assert saved.status_code == 200, saved.text
    assert client.get(root + cid, headers=ops).json()['state'] == 'ACKNOWLEDGED'
    assert client.get(root + cid, headers=supply).json()['state'] == 'OPEN'
    admin_view = client.get(root + cid + '?department=HR', headers=auth('operator')).json()
    assert admin_view['department'] == 'HR' and admin_view['issues'] == ['IT03']
    # A human review replaces the model's routing, including its additional issues.
    review(client, cid, 'Store Ops')
    assert [item['department'] for item in client.get(queue, headers=auth('operator')).json()['items']] == ['Store Ops']
