import httpx
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.portal_auth import PortalAuth
from scripts.users import bind_portal, provision


def test_online_portal_identity_is_bound_scoped_and_revocable(tmp_path, monkeypatch):
    import sqlite3

    host = 'https://example.supabase.co'
    subject = 'ab1f907c-1234-4456-a5ee-4e990f98e701'
    access_token = 'header.payload.signature'
    calls = []

    def reply(request):
        calls.append(request.url.path)
        assert request.url.host == 'example.supabase.co'
        assert request.headers['apikey'] == 'fixture'
        if request.url.path == '/auth/v1/token':
            assert request.url.params['grant_type'] == 'password'
            return httpx.Response(200, json={'access_token': access_token, 'refresh_token': 'private'})
        if request.headers['Authorization'] == 'Bearer ' + access_token:
            return httpx.Response(200, json={'id': subject, 'role': 'authenticated',
                                             'user_metadata': {'role': 'admin', 'hr_access': True}})
        return httpx.Response(401)

    monkeypatch.setenv('TRUGVOX_MODE', 'online')
    monkeypatch.setenv('TRUGVOX_SUPABASE_PORTAL_AUTH', '1')
    monkeypatch.setenv('SUPABASE_URL', host)
    monkeypatch.setenv('SUPABASE_ANON_KEY', 'fixture')
    client = httpx.AsyncClient(transport=httpx.MockTransport(reply))
    monkeypatch.setattr(PortalAuth, '__init__', lambda self, project, key: self.__dict__.update(
        project=project, headers={'apikey': key}, client=client,
    ))
    app = create_app(tmp_path, 'operator')
    local_token = provision(tmp_path, 'digital', 'reviewer', regions=['West'], department='Digital')
    login = {'email': 'portal@example.test', 'password': 'fixture-password', 'portal': 'department'}
    with TestClient(app) as caller:
        assert caller.get('/api/v1/health').json()['portal_auth'] == 'SUPABASE'
        assert caller.post('/api/v1/portal-login', json=login).status_code == 401
        bind_portal(tmp_path, 'digital', host, subject)
        assert caller.post('/api/v1/portal-login', json={**login, 'portal': 'staff'}).status_code == 401
        assert caller.post('/api/v1/portal-login', json=login).json() == {'access_token': access_token}
        bearer = {'Authorization': 'Bearer ' + access_token}
        queue = caller.get('/api/v1/department/queue', headers=bearer)
        assert queue.status_code == 200 and queue.json()['department'] == 'Digital'
        assert not queue.json()['hr_access']
        assert caller.get('/api/v1/complaints', headers=bearer).status_code == 403
        assert caller.get('/api/v1/department/queue', headers={'Authorization': 'Bearer ' + local_token}).status_code == 401
        with sqlite3.connect(tmp_path / 'trugvox.db') as db:
            db.execute("UPDATE local_users SET active=0 WHERE id='digital'")
        assert caller.get('/api/v1/department/queue', headers=bearer).status_code == 401
    prior_calls = len(calls)

    monkeypatch.setenv('TRUGVOX_MODE', 'offline')
    with TestClient(create_app(tmp_path / 'offline', 'operator')) as offline:
        assert offline.get('/api/v1/health').json()['portal_auth'] == 'LOCAL'
        assert offline.post('/api/v1/portal-login', json=login).status_code == 404
        assert offline.get('/api/v1/department/queue', headers=bearer).status_code == 401
    assert len(calls) == prior_calls
