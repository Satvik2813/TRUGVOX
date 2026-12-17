from fastapi.testclient import TestClient
from backend.app import create_app
from backend.queue import DurableQueue
from scripts.backup import backup, restore
from tests.test_offline import AUTH, PAYLOAD, submit
import pytest

def test_incident_lifecycle_and_stale_update(tmp_path):
    c = TestClient(create_app(tmp_path, 'test-token'))
    cid = submit(c).json()['id']
    r = c.post('/api/v1/incidents', headers=AUTH, json={'complaint_id': cid, 'title': 'Checkout failure', 'department': 'Digital', 'note': 'Staff reported'})
    assert r.status_code == 201
    iid = r.json()['id']
    update = {'version': 1, 'state': 'RESOLVED', 'department': 'Digital', 'note': 'Premature'}
    assert c.patch('/api/v1/incidents/'+iid, headers=AUTH, json=update).status_code == 422
    update['state'] = 'ASSIGNED'
    assert c.patch('/api/v1/incidents/'+iid, headers=AUTH, json=update).status_code == 200
    assert c.patch('/api/v1/incidents/'+iid, headers=AUTH, json=update).status_code == 409
    assert len(c.get('/api/v1/incidents/'+iid, headers=AUTH).json()['history']) == 2

def test_search_import_and_analytics(tmp_path):
    c = TestClient(create_app(tmp_path, 'test-token'))
    raw = b'text,store_id,region,channel\nBroken till,A,West,staff\nLong line,B,East,online\n'
    first = c.post('/api/v1/import/csv', headers=AUTH, files={'file': ('in.csv', raw)})
    assert first.status_code == 200
    assert c.post('/api/v1/import/csv', headers=AUTH, files={'file': ('in.csv', raw)}).json()['ids'] == first.json()['ids']
    assert c.get('/api/v1/search?q=till', headers=AUTH).json()['total'] == 1
    assert c.get('/api/v1/search?store=B&review=pending', headers=AUTH).json()['total'] == 1
    assert c.get('/api/v1/operations/analytics', headers=AUTH).json()['stores'] == {'A': 1, 'B': 1}
    assert len(c.get('/api/v1/jobs', headers=AUTH).json()) == 2

def test_queue_leases_backoff_and_conflicts(tmp_path):
    q = DurableQueue(tmp_path / 'q.db')
    assert q.put('a', {'version': 1}) == q.put('a', {'version': 1})
    with pytest.raises(ValueError):
        q.put('a', {'version': 2})
    one = q.claim(now=10)
    assert q.claim(now=11) is None
    two = q.claim(now=71)
    with pytest.raises(ValueError):
        q.finish(one, now=72)
    assert q.finish(two, error='secret must not persist', now=72) == 'PENDING'
    assert q.claim(now=73) is None
    three = q.claim(now=100)
    assert q.finish(three, conflict=True, now=101) == 'CONFLICT'
    assert q.claim(now=200) is None

def test_backup_restore(tmp_path):
    source = tmp_path / 'live'
    c = TestClient(create_app(source, 'test-token'))
    submit(c)
    archive = tmp_path / 'snapshot.zip'
    backup(source, archive)
    dest = tmp_path / 'restored'
    restore(archive, dest)
    restored = TestClient(create_app(dest, 'test-token'))
    assert restored.get('/api/v1/analytics', headers=AUTH).json()['total'] == 1
    with pytest.raises(ValueError):
        restore(archive, dest)

def test_report_dates_and_origin_security(tmp_path):
    c = TestClient(create_app(tmp_path, 'test-token'))
    submit(c)
    r = c.get('/api/v1/reports/regional?region=West', headers=AUTH)
    assert r.json()['total'] == 1
    assert r.json()['evidence'][0]['text'] == PAYLOAD['text']
    assert c.get('/api/v1/reports/regional?region=West&from_date=bad', headers=AUTH).status_code == 422
    assert c.get('/api/v1/analytics', headers={**AUTH, 'Origin': 'https://evil.example'}).status_code == 403
    preview = TestClient(c.app, base_url='http://127.0.0.1:8011')
    assert preview.get('/api/v1/analytics', headers={**AUTH, 'Origin':'http://127.0.0.1:8011'}).status_code == 200
    assert preview.get('/api/v1/analytics', headers={**AUTH, 'Origin':'http://127.0.0.1:8000'}).status_code == 403
    assert c.get('/', headers={'Host': 'evil.example'}).status_code == 400
    assert c.get('/').headers['X-Frame-Options'] == 'DENY'

def test_auth_rate_limit_does_not_lock_valid_operator(tmp_path):
    c = TestClient(create_app(tmp_path, 'test-token'))
    for _ in range(30):
        assert c.get('/api/v1/analytics').status_code == 401
    assert c.get('/api/v1/analytics').status_code == 429
    assert c.get('/api/v1/analytics', headers=AUTH).status_code == 200
