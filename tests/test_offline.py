import hashlib
import socket
import io
import wave
from fastapi.testclient import TestClient
from backend.app import create_app

PAYLOAD = {'text': 'The checkout terminal failed twice.', 'store_id': 'S-1', 'region': 'West', 'channel': 'staff'}
AUTH = {'Authorization': 'Bearer test-token'}

def client(tmp_path):
    return TestClient(create_app(tmp_path, 'test-token'))

def submit(c, key='test'):
    return c.post('/api/v1/complaints', json=PAYLOAD, headers={**AUTH, 'Idempotency-Key': key})

def test_offline_restart_idempotency(tmp_path, monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError('External network forbidden')
    monkeypatch.setattr(socket, 'create_connection', blocked)
    c = client(tmp_path)
    r = submit(c)
    assert r.status_code == 201
    assert r.json()['status'] == 'ANALYSIS_PENDING'
    assert submit(c).json()['id'] == r.json()['id']
    assert len(client(tmp_path).get('/api/v1/complaints', headers=AUTH).json()) == 1
    assert c.get('/api/v1/analytics', headers=AUTH).json()['classified'] == 0

def test_auth_and_validation(tmp_path):
    c = client(tmp_path)
    assert c.get('/api/v1/complaints').status_code == 401
    assert c.post('/api/v1/complaints', json={**PAYLOAD, 'text': '  '}, headers={**AUTH, 'Idempotency-Key': 'a'}).status_code == 422
    submit(c)
    assert c.post('/api/v1/complaints', json={**PAYLOAD, 'text': 'different'}, headers={**AUTH, 'Idempotency-Key': 'test'}).status_code == 409

def test_review_conflict_and_audit(tmp_path):
    c = client(tmp_path)
    cid = submit(c).json()['id']
    review = {'version': 1, 'note': 'Verified with shift manager', 'severity': 'medium', 'actionable': True, 'department': 'Digital'}
    r = c.post(f'/api/v1/complaints/{cid}/review', json=review, headers=AUTH)
    assert r.status_code == 200
    assert r.json()['version'] == 2
    assert r.json()['history'][-1]['event'] == 'HUMAN_REVIEW'
    assert c.post(f'/api/v1/complaints/{cid}/review', json=review, headers=AUTH).status_code == 409
    assert len(c.get('/api/v1/sync', headers=AUTH).json()['outbox']) == 2

def test_audio_preserved(tmp_path):
    c = client(tmp_path)
    cid = submit(c).json()['id']
    stream = io.BytesIO()
    with wave.open(stream, 'wb') as w:
        w.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        w.writeframes(b'\x00\x00' * 160)
    blob = stream.getvalue()
    r = c.post(f'/api/v1/complaints/{cid}/audio', files={'file': ('test.wav', blob, 'audio/wav')}, headers=AUTH)
    assert r.status_code == 200
    assert r.json()['sha256'] == hashlib.sha256(blob).hexdigest()
    assert next((tmp_path / 'media').iterdir()).read_bytes() == blob
    assert c.post(f'/api/v1/complaints/{cid}/audio', files={'file': ('test.wav', blob)}, headers=AUTH).status_code == 409
    assert client(tmp_path).get(f'/api/v1/complaints/{cid}', headers=AUTH).json()['status'] == 'TRANSCRIPTION_PENDING'

def test_report_injection(tmp_path):
    c = client(tmp_path)
    c.post('/api/v1/complaints', json={**PAYLOAD, 'text': '=WEBSERVICE("bad")'}, headers={**AUTH, 'Idempotency-Key': 'a'})
    assert "'=WEBSERVICE" in c.get('/api/v1/reports/complaints.csv', headers=AUTH).text
    assert c.get('/').status_code == 200
