import json

from fastapi.testclient import TestClient

from backend.app import create_app


def test_customer_submission_keeps_explicit_unknown_store_and_original_text(tmp_path, monkeypatch):
    monkeypatch.setenv('TRUGVOX_MODE', 'offline')
    caller = TestClient(create_app(tmp_path, 'operator'))
    headers = {'Idempotency-Key': 'fixture-request'}
    body = {'text': '  The checkout was slow.  ', 'rating': 2, 'store': 'unknown'}
    url = '/api/v1/customer/online'
    created = caller.post(url, json=body, headers=headers)
    assert created.status_code == 201
    assert created.json()['channel'] == 'online_review'
    assert created.json()['created_at'].endswith('+05:30')
    assert caller.post(url, json=body, headers=headers).json() == created.json()
    assert caller.post(url, json={**body, 'rating': 3}, headers=headers).status_code == 409
    assert caller.post(url, json={**body, 'rating': 0}, headers=headers).status_code == 422
    assert caller.post(url, json={**body, 'store': 'fake-store'}, headers=headers).status_code == 422
    assert caller.get('/api/v1/complaints').status_code == 401
    admin = {'Authorization': 'Bearer operator'}
    stored = caller.get('/api/v1/complaints', headers=admin).json()[0]['payload']
    assert stored['text'] == body['text'] and stored['store_id'] is None and stored['rating'] == 2
    assert caller.get('/api/v1/overview', headers=admin).status_code == 200
    assert caller.get('/feedback/online').status_code == 200
    assert caller.get('/feedback/in-app').status_code == 200


def test_offline_suppresses_providers_and_both_modes_allow_local_analysis(tmp_path, monkeypatch):
    monkeypatch.setenv('TRUGVOX_MODE', 'offline')
    monkeypatch.setenv('GROQ_API_KEY', 'placeholder')
    monkeypatch.setenv('GROQ_FREE_QUOTA_CONFIRMED', '1')
    monkeypatch.setenv('TRUGVOX_TRANSCRIPTION_ENABLED', '1')
    app = create_app(tmp_path / 'offline', 'operator')
    assert not app.state.transcription_worker.enabled
    assert not app.state.delivery_worker.enabled

    monkeypatch.setenv('TRUGVOX_MODE', 'online')
    monkeypatch.setenv('TRUGVOX_TRANSCRIPTION_ENABLED', '0')
    monkeypatch.setenv('NVIDIA_API_KEY', 'legacy-placeholder')
    monkeypatch.setenv('NVIDIA_FREE_QUOTA_CONFIRMED', '1')
    monkeypatch.delenv('TRUGVOX_LOCAL_CHECKPOINT', raising=False)
    online = create_app(tmp_path / 'online', 'operator')
    assert not online.state.inference_worker.enabled
    assert TestClient(online).get('/api/v1/health').json()['analysis_provider'] == 'local'


def test_staff_image_is_immutable_and_requires_scoped_access(tmp_path):
    from io import BytesIO
    from PIL import Image

    def png(color):
        buffer = BytesIO()
        Image.new('RGB', (4, 4), color).save(buffer, 'PNG')
        return buffer.getvalue()

    caller = TestClient(create_app(tmp_path, 'operator'))
    admin = {'Authorization': 'Bearer operator', 'Idempotency-Key': 'staff-fixture'}
    feedback = caller.post('/api/v1/complaints', headers=admin, json={
        'text': 'Fixture shift note', 'store_id': 'S1', 'region': 'West', 'channel': 'staff',
    }).json()
    url = '/api/v1/complaints/' + feedback['id'] + '/image'
    original = png('blue')
    attachment = {'file': ('evidence.png', original, 'image/png')}
    assert caller.post(url, headers=admin, files=attachment).status_code == 200
    assert caller.post(url, headers=admin, files=attachment).status_code == 200
    assert caller.post(url, headers=admin, files={'file': ('change.png', png('red'))}).status_code == 409
    assert caller.get(url, headers=admin).content == original
    assert caller.get(url).status_code == 401

def test_call_recording_waits_for_transcription_and_keeps_original_audio(tmp_path, monkeypatch):
    import sqlite3
    import wave
    from io import BytesIO

    from backend.transcription import TranscriptionWorker
    from scripts.users import provision

    monkeypatch.setenv('TRUGVOX_MODE', 'online')
    app = create_app(tmp_path, 'operator')
    caller = TestClient(app)
    agent = provision(tmp_path, 'call-agent', 'reviewer', stores=['S1'], intake_portal='call_centre')
    headers = {'Authorization': 'Bearer ' + agent, 'Idempotency-Key': 'call-recording'}
    admin = {'Authorization': 'Bearer operator'}
    draft = {'store_id': 'S1', 'region': 'West'}
    buffer = BytesIO()
    with wave.open(buffer, 'wb') as recording:
        recording.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        recording.writeframes(bytes(160))
    audio = buffer.getvalue()
    files = {'file': ('call.wav', audio)}
    assert caller.post('/api/v1/staff-notes', headers=headers, data={**draft, 'text': 'note'}).status_code == 403
    assert caller.get('/api/v1/complaints', headers=headers).status_code == 403
    assert caller.post('/api/v1/call-centre', headers=headers, data={**draft, 'store_id': 'S2'}, files=files).status_code == 403
    assert caller.post('/api/v1/call-centre', headers=headers, data=draft).status_code == 422
    assert caller.post('/api/v1/call-centre', headers=headers, data=draft, files={'file': ('bad.wav', b'bad')}).status_code == 415
    response = caller.post('/api/v1/call-centre', headers=headers, data=draft, files=files)
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt['channel'] == 'call_centre_ticket'
    cid = receipt['feedback_id']
    assert caller.post('/api/v1/call-centre', headers=headers, data=draft, files=files).json() == receipt
    assert caller.post('/api/v1/call-centre', headers=headers, data={**draft, 'text': 'changed'}, files=files).status_code == 409
    assert len(list((tmp_path / 'media').glob('*.wav'))) == 1

    class Speech:
        def transcribe(self, blob):
            assert blob == audio
            return {'text': 'Cold cabinet', 'model': 'speech-fixture'}

    class Engine:
        def analyze(self, text):
            assert text == 'Cold cabinet'
            return {'issue_type_id':'fixture', 'severity':'high', 'actionable':True, 'confidence':0.8,
                    'model_version':'fixture', 'evidence':[{'start':0, 'end':4, 'quote':'Cold'}]}

    worker = app.state.inference_worker
    worker.engine = Engine()
    worker.enabled = True
    worker.taxonomy = {'fixture'}
    assert worker.run_once() == 'IDLE'
    assert TranscriptionWorker(tmp_path / 'trugvox.db', Speech(), enabled=True).run_once() == 'DONE'
    assert worker.run_once() == 'DONE'
    complaint = caller.get('/api/v1/complaints/' + cid, headers=admin).json()
    assert complaint['payload']['text'] == ''
    assert complaint['transcript']['text'] == 'Cold cabinet'
    assert complaint['prediction']['evidence_source'] == 'generated_transcript'
    assert caller.get('/api/v1/complaints/' + cid + '/media', headers=admin).content == audio
    with sqlite3.connect(tmp_path / 'trugvox.db') as db:
        assert db.execute('SELECT count(*) FROM outbox WHERE complaint_id=?', (cid,)).fetchone()[0] == 2
        prediction_job = json.loads(db.execute("SELECT payload FROM delivery_jobs WHERE key LIKE 'prediction:%'").fetchone()[0])
        assert prediction_job['source_complaint_version'] == 2
        initial_event, final_event = [row[0] for row in db.execute(
            'SELECT id FROM outbox WHERE complaint_id=? ORDER BY version', (cid,))]
        db.execute('INSERT INTO cloud_receipts VALUES(?,?,?)', (cid, 1, initial_event))
    assert worker.queue.claim(workspace=True) is None
    with sqlite3.connect(tmp_path / 'trugvox.db') as db:
        db.execute('UPDATE cloud_receipts SET event_id=?,remote_version=2 WHERE complaint_id=?', (final_event,cid))
    assert worker.queue.claim(workspace=True) is not None


def test_protected_portals_submit_scoped_text_offline(tmp_path, monkeypatch):
    from scripts.users import provision

    monkeypatch.setenv('TRUGVOX_MODE', 'offline')
    catalog = tmp_path / 'stores.csv'
    catalog.write_text('store_id,store_name,region\nS1,Fixture shop,West\n', encoding='utf-8')
    monkeypatch.setenv('TRUGVOX_STORE_MASTER', str(catalog))
    caller = TestClient(create_app(tmp_path, 'operator'))
    staff = provision(tmp_path, 'staff', 'reviewer', regions=['West'], intake_portal='staff')
    agent = provision(tmp_path, 'agent', 'reviewer', regions=['West'], intake_portal='call_centre')
    body = {'store_id':'S1', 'region':'West', 'text':' Original fixture evidence '}
    staff_headers = {'Authorization': 'Bearer ' + staff, 'Idempotency-Key': 'staff-note'}
    agent_headers = {'Authorization': 'Bearer ' + agent, 'Idempotency-Key': 'agent-call'}
    assert caller.get('/feedback/staff').status_code == 200
    assert caller.get('/feedback/call-centre').status_code == 200
    assert caller.post('/api/v1/staff-notes', headers={'Idempotency-Key':'staff-note'}, data=body).status_code == 401
    assert caller.post('/api/v1/staff-notes', headers=staff_headers, data={**body, 'region':'East'}).status_code == 422
    saved = caller.post('/api/v1/staff-notes', headers=staff_headers, data=body)
    assert saved.status_code == 201, saved.text
    assert saved.json()['channel'] == 'staff_shift_note'
    assert caller.post('/api/v1/call-centre', headers=agent_headers, data=body, files={'file':('a.wav', b'abc')}).status_code == 422
    saved = caller.post('/api/v1/call-centre', headers=agent_headers, data=body)
    assert saved.status_code == 201, saved.text
    assert saved.json()['channel'] == 'call_centre_ticket'
    rows = caller.get('/api/v1/complaints', headers={'Authorization':'Bearer operator'}).json()
    assert len(rows) == 2 and all(row['payload']['text'] == body['text'] for row in rows)
    unknown_headers = {**agent_headers, 'Idempotency-Key':'agent-unknown-store'}
    unknown = caller.post('/api/v1/call-centre', headers=unknown_headers, data={**body,'store_id':'unknown'})
    assert unknown.status_code == 201, unknown.text
    stored = caller.get('/api/v1/complaints/' + unknown.json()['feedback_id'],
                        headers={'Authorization':'Bearer operator'}).json()['payload']
    assert stored['store_id'] is None and stored['region'] == 'West'
    store_agent = provision(tmp_path, 'store-agent', 'reviewer', stores=['S1'], intake_portal='call_centre')
    refused = caller.post('/api/v1/call-centre', headers={'Authorization':'Bearer ' + store_agent,
                         'Idempotency-Key':'unknown-scope'}, data={**body,'store_id':'unknown'})
    assert refused.status_code == 403

