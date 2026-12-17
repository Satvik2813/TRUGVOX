import json
import time

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.inference_worker import LEASE_SECONDS
from backend.intelligence import ModelUnavailable
from tests.test_offline import AUTH, PAYLOAD, submit


class LocalFixture:
    def __init__(self, *, issue='fixture', wrong_quote=False, failures=()):
        self.issue, self.wrong_quote = issue, wrong_quote
        self.failures = list(failures)
        self.calls = []

    def analyze(self, text):
        self.calls.append(text)
        if self.failures:
            raise self.failures.pop(0)
        return dict(issue_type_id=self.issue, severity='medium', actionable=True, confidence=.8,
                    model_version='test-only', evidence=[dict(start=0, end=4, quote='oops' if self.wrong_quote else text[:4])])


def job_state(app):
    with app.state.workspace_sync.queue.connect() as db:
        return dict(db.execute("SELECT * FROM jobs WHERE kind='ANALYSIS'").fetchone())


def test_lifespan_analyzes_saved_text_after_restart(tmp_path):
    offline = create_app(tmp_path, 'test-token')
    client = TestClient(offline)
    original = '🛒 Café checkout froze.'
    payload = {**PAYLOAD, 'text': original}
    cid = client.post('/api/v1/complaints',headers={**AUTH, 'Idempotency-Key':'unicode'},json=payload).json()['id']
    review = client.post(f'/api/v1/complaints/{cid}/review', headers=AUTH, json={
        'version':1, 'severity':'low', 'actionable':True, 'department':'Digital', 'note':'Human decision'})
    assert review.status_code == 200
    assert offline.state.inference_worker.run_once() == 'DISABLED'
    assert job_state(offline)['status'] == 'BLOCKED'
    engine = LocalFixture()
    online = create_app(tmp_path, 'test-token', intelligence_engine=engine, taxonomy={'fixture'})
    with TestClient(online) as c:
        deadline = time.monotonic()+5
        while job_state(online)['status'] != 'DONE' and time.monotonic()<deadline:
            time.sleep(.02)
        assert job_state(online)['status'] == 'DONE'
        detail = c.get(f'/api/v1/complaints/{cid}', headers=AUTH).json()
        assert detail['payload']['text'] == original
        assert detail['review']['note'] == 'Human decision'
        assert detail['version'] == 2
        assert detail['prediction']['evidence'][0]['quote'] == original[:4]
        assert c.get('/api/v1/health').json()['inference'] == 'CONFIGURED'
        assert c.post(f'/api/v1/complaints/{cid}/predict',headers=AUTH).json()['id'] == detail['prediction']['id']
    assert engine.calls == [original]
    with online.state.workspace_sync.queue.connect() as db:
        assert db.execute('SELECT count(*) FROM local_predictions').fetchone()[0] == 1
        queued = db.execute("SELECT payload FROM delivery_jobs WHERE key LIKE 'prediction:%'").fetchall()
        assert len(queued) == 1 and json.loads(queued[0][0])['complaint_id'] == cid


def test_missing_taxonomy_keeps_gate_closed(tmp_path):
    engine = LocalFixture()
    app = create_app(tmp_path, 'test-token', intelligence_engine=engine)
    c = TestClient(app)
    cid = submit(c).json()['id']
    assert c.get('/api/v1/health').json()['inference'] == 'UNAVAILABLE'
    assert c.post(f'/api/v1/complaints/{cid}/predict', headers=AUTH).status_code == 503
    assert app.state.inference_worker.run_once() == 'DISABLED'
    assert engine.calls == [] and job_state(app)['attempts'] == 0


@pytest.mark.parametrize('engine', [LocalFixture(issue='unknown'), LocalFixture(wrong_quote=True)])
def test_invalid_prediction_never_publishes(tmp_path, engine):
    app = create_app(tmp_path, 'test-token', intelligence_engine=engine, taxonomy={'fixture'})
    c = TestClient(app)
    cid = submit(c).json()['id']
    assert app.state.inference_worker.run_once() == 'REVIEW_REQUIRED'
    assert c.get(f'/api/v1/complaints/{cid}', headers=AUTH).json()['prediction'] is None
    with app.state.workspace_sync.queue.connect() as db:
        assert db.execute('SELECT count(*) FROM delivery_jobs').fetchone()[0] == 0
    assert app.state.inference_worker.run_once() == 'IDLE'


def test_retry_backoff_and_expired_lease_reclaim(tmp_path):
    engine = LocalFixture(failures=[RuntimeError('private fixture failure'), ModelUnavailable()])
    app = create_app(tmp_path, 'test-token', intelligence_engine=engine, taxonomy={'fixture'})
    c = TestClient(app)
    cid = submit(c).json()['id']
    worker = app.state.inference_worker
    clock = [100]
    worker.clock = lambda: clock[0]
    assert worker.run_once() == 'PENDING'
    assert job_state(app)['error'] == 'Local inference failed'
    assert worker.run_once() == 'IDLE'
    clock[0] += 5
    assert worker.run_once() == 'BLOCKED'
    assert job_state(app)['attempts'] == 1
    clock[0] += 60
    abandoned = worker.claim()
    assert worker.run_once() == 'IDLE'
    clock[0] += LEASE_SECONDS
    recovered = worker.claim()
    assert abandoned['lease_token'] != recovered['lease_token']
    assert worker.finish(abandoned, 'FAILED') == ('LEASE_LOST', None)
    assert worker.process(recovered)[0] == 'DONE'
    assert c.get(f'/api/v1/complaints/{cid}', headers=AUTH).json()['prediction']
