import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.delivery import SupabaseDelivery
from backend.provider_session import ProviderSession
from backend.transports import GoogleAdapter, OfflineError, ProviderError, SupabaseAdapter
from backend.transports import ConflictError
from scripts.users import provision
from tests.test_offline import AUTH, PAYLOAD, submit


def cloud_case(tmp_path):
    app = create_app(tmp_path, 'test-token')
    browser = TestClient(app)
    cid = submit(browser).json()['id']
    remote = dict(id=cid, version=3, payload={'event_id': 'cloud edit'},
                  human_review={'note': 'Cloud correction'}, region='West', store_id='S-1',
                  original_text=PAYLOAD['text'], sensitive_hr=False, organization_id='org')
    writes = []

    def provider(request):
        if request.method == 'GET':
            return httpx.Response(200, json=[remote])
        body = json.loads(request.content)
        writes.append(body['p_expected_version'])
        if writes[-1] != remote['version']:
            return httpx.Response(409)
        remote.update(version=remote['version'] + 1, payload=body['p_document'])
        return httpx.Response(200, json=remote)

    client = httpx.Client(transport=httpx.MockTransport(provider))
    worker = app.state.delivery_worker
    worker.handler = SupabaseDelivery(SupabaseAdapter(client, 'https://example.test', 'key', 'user', enabled=True), 'org')
    worker.enabled = True
    assert worker.run_once() == 'CONFLICT'
    eid = browser.get('/api/v1/delivery', headers=AUTH).json()['events'][0]['id']
    return browser, cid, worker, remote, writes, f'/api/v1/delivery/{eid}/conflict'


def test_conflict_requires_current_review_and_retries_with_compare_and_swap(tmp_path):
    c, cid, worker, remote, writes, path = cloud_case(tmp_path)
    reviewer = provision(tmp_path, 'reviewer', 'reviewer')
    assert c.get(path, headers={'Authorization': 'Bearer ' + reviewer}).status_code == 403
    decision = c.get(path, headers=AUTH).json()
    assert decision['remote']['human_review']['note'] == 'Cloud correction'
    body = {'action': 'retry_local', 'decision_id': decision['decision_id'], 'remote_version': 3, 'note': 'Reviewed evidence'}
    remote['version'] = 4
    assert c.post(path, headers=AUTH, json=body).status_code == 409
    body['remote_version'] = 4
    assert c.post(path, headers=AUTH, json=body).status_code == 200
    remote['version'] = 5
    assert worker.run_once() == 'CONFLICT'
    assert c.post(path, headers=AUTH, json=body).status_code == 409
    decision = c.get(path, headers=AUTH).json()
    body.update(decision_id=decision['decision_id'], remote_version=5)
    assert c.post(path, headers=AUTH, json=body).status_code == 200
    assert worker.run_once() == 'DONE'
    assert writes == [0, 4, 5] and remote['human_review']['note'] == 'Cloud correction'


def test_keep_cloud_checks_local_head_and_retires_blocked_versions(tmp_path):
    c, cid, worker, remote, writes, path = cloud_case(tmp_path)
    decision = c.get(path, headers=AUTH).json()
    body = dict(action='keep_cloud', decision_id=decision['decision_id'],
                remote_version=3, local_head=1, note='Reviewed cloud correction')
    c.post(f'/api/v1/complaints/{cid}/review', headers=AUTH, json={
        'version': 1, 'note': 'New local review', 'severity': 'medium', 'department': 'Digital', 'actionable': True})
    assert c.post(path, headers=AUTH, json=body).status_code == 409
    body['local_head'] = 2
    assert c.post(path, headers=AUTH, json=body).json() == {'status': 'SUPERSEDED', 'affected_events': 2}
    assert worker.run_once() == 'IDLE' and writes == [0]
    assert c.get(f'/api/v1/complaints/{cid}', headers=AUTH).json()['review']['note'] == 'New local review'


def test_scoped_admin_cannot_inspect_cloud_hr_and_provider_repair_requeues(tmp_path):
    c, _, worker, remote, _, path = cloud_case(tmp_path)
    token = provision(tmp_path, 'manager', 'admin', ['West'], ['S-1'])
    headers = {'Authorization': 'Bearer ' + token}
    remote['sensitive_hr'] = True
    assert c.get(path, headers=headers).status_code == 404
    assert not c.get(path, headers=AUTH).json()['can_retry_local']

    def collision(*args):
        raise ConflictError('Google reservation conflict')

    submit(c, 'other-event')
    worker.handler = collision
    assert worker.run_once() == 'CONFLICT'
    other = c.get('/api/v1/delivery', headers=AUTH).json()['events'][0]['id']
    provider_path = f'/api/v1/delivery/{other}/conflict'
    view = c.get(provider_path, headers=headers).json()
    assert view['kind'] == 'provider'
    assert c.post(provider_path, headers=headers, json={
        'action': 'retry_provider', 'decision_id': view['decision_id'], 'note': 'Corrected destination'
    }).json()['status'] == 'PENDING'


def test_google_refresh_on_401_replays_once_and_refreshes_before_expiry(tmp_path):
    now = [10]
    refreshes = []
    requests = []

    def provider(request):
        if request.url.host == 'oauth2.googleapis.com':
            assert b'grant_type=refresh_token' in request.content
            refreshes.append(request.content)
            return httpx.Response(200, json={'access_token': f'access-{len(refreshes)}', 'expires_in': 100})
        requests.append(request.headers['Authorization'])
        return httpx.Response(401 if requests[-1] == 'Bearer expired' else 200, json={})

    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        adapter = GoogleAdapter(client, 'expired', enabled=True)
        adapter.session = ProviderSession(tmp_path/'sessions.db', client, 'https://oauth2.googleapis.com/token',
                                          'seed', 'expired', form={'client_id': 'google'}, clock=lambda: now[0])
        adapter.metadata('sheet')
        now[0] = 85
        adapter.metadata('sheet')
        assert requests == ['Bearer expired', 'Bearer access-1', 'Bearer access-2']
        assert all(b'refresh_token=seed' in payload for payload in refreshes)
        adapter.enabled = False
        with pytest.raises(OfflineError):
            adapter.metadata('sheet')
        assert len(requests) == 3


def test_supabase_rotating_refresh_survives_restart_and_failure_is_sanitized(tmp_path):
    now = [10]
    tokens = []

    def provider(request):
        assert request.url.params['grant_type'] == 'refresh_token'
        assert request.headers['apikey'] == 'key'
        tokens.append(json.loads(request.content)['refresh_token'])
        if len(tokens) == 2:
            return httpx.Response(400, text='private provider message')
        return httpx.Response(200, json={'access_token': 'fresh', 'refresh_token': 'rotated', 'expires_in': 100})

    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        def session():
            return ProviderSession(tmp_path/'sessions.db', client, 'https://cloud.test/auth/v1/token',
                                   'seed', headers={'apikey': 'key'}, clock=lambda: now[0])
        assert session().token() == session().token() == 'fresh'
        now[0] = 200
        with pytest.raises(ProviderError, match=r'^Provider session refresh failed \(HTTP 400\)$'):
            session().token()
        assert tokens == ['seed', 'rotated']
