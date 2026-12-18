from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.access import Principal, principal
from backend.cloud_results import register_cloud_results
from backend.transports import ProviderError

ROWS = [
    {'id': 'p1', 'complaint_id': 'c1', 'issue_type_id': 'IT01', 'severity': 'low', 'actionable': True,
     'complaint': {'region': 'South', 'store_id': 'ST-A', 'sensitive_hr': False, 'original_text': 'queue', 'payload': {'channel': 'online'}}},
    {'id': 'p2', 'complaint_id': 'c2', 'issue_type_id': 'IT04', 'severity': 'high', 'actionable': True,
     'complaint': {'region': 'South', 'store_id': 'ST-A', 'sensitive_hr': True, 'original_text': 'hr', 'payload': {}}},
    {'id': 'p3', 'complaint_id': 'c3', 'issue_type_id': 'IT14', 'severity': 'low', 'actionable': True,
     'complaint': {'region': 'North', 'store_id': 'ST-B', 'sensitive_hr': False, 'original_text': 'stock',
                  'payload': {'source_payload': {'channel': 'staff'}}}},
]


def client(user, adapter, mode='online', enabled=True):
    app = FastAPI()

    @app.middleware('http')
    async def identify(request, call_next):
        token = principal.set(user)
        try:
            return await call_next(request)
        finally:
            principal.reset(token)

    def auth():
        pass
    register_cloud_results(app, auth, SimpleNamespace(adapter=adapter), mode, enabled)
    return TestClient(app)


def test_cloud_results_apply_local_scope_and_mode_gates():
    adapter = SimpleNamespace(cloud_results=lambda limit: ROWS)
    south = Principal('south', 'reviewer', ('South',), (), False)
    body = client(south, adapter).get('/api/v1/cloud/results').json()
    assert body['status'] == 'ONLINE' and [r['id'] for r in body['rows']] == ['p1']
    admin = Principal('admin', 'admin', (), (), True)
    rows = client(admin, adapter).get('/api/v1/cloud/results').json()['rows']
    assert len(rows) == 3
    # Delivered records keep the intake channel under source_payload.
    assert {r['id']: r['channel'] for r in rows} == {'p1': 'online', 'p2': None, 'p3': 'staff'}

    def boom(limit):
        raise AssertionError('offline must not call Supabase')
    assert client(admin, SimpleNamespace(cloud_results=boom), mode='offline').get('/api/v1/cloud/results').json()['status'] == 'OFFLINE'
    assert client(admin, adapter, enabled=False).get('/api/v1/cloud/results').json()['status'] == 'NOT_CONFIGURED'

    def down(limit):
        raise ProviderError('Provider request failed (HTTP 503)')
    assert client(admin, SimpleNamespace(cloud_results=down)).get('/api/v1/cloud/results').json()['status'] == 'UNAVAILABLE'


def test_missing_principal_fails_closed():
    adapter = SimpleNamespace(cloud_results=lambda limit: ROWS)
    assert client(None, adapter).get('/api/v1/cloud/results').status_code == 401
