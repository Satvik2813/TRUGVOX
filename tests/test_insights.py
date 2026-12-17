from fastapi.testclient import TestClient

from backend.app import create_app


def test_metadata_and_insights_derive_from_original_records(tmp_path, monkeypatch):
    monkeypatch.setenv('TRUGVOX_MODE', 'offline')
    caller = TestClient(create_app(tmp_path, 'operator'))
    body = {'text': 'बिलिंग कतार बहुत लंबी थी', 'rating': 2, 'store': 'online-only'}
    created = caller.post('/api/v1/customer/in_app', json=body, headers={'Idempotency-Key': 'meta-1'})
    assert created.status_code == 201
    admin = {'Authorization': 'Bearer operator'}
    detail = caller.get('/api/v1/complaints/' + created.json()['feedback_id'], headers=admin).json()
    meta = detail['metadata']
    assert meta['channel_id'] == 'in_app' and meta['execution_mode'] == 'offline'
    assert meta['created_at_ist'] == created.json()['created_at']
    assert meta['store']['store_id'] is None and meta['store']['selection'] == 'online-only'
    assert meta['text']['words'] == 5 and meta['text']['scripts'][0]['script'] == 'Devanagari'
    assert meta['rating'] == 2 and meta['evidence'] == []
    # Original record unchanged, replay still idempotent.
    assert detail['payload']['text'] == body['text'] and 'metadata' not in detail['payload']
    again = caller.post('/api/v1/customer/in_app', json=body, headers={'Idempotency-Key': 'meta-1'})
    assert again.json() == created.json()

    summary = caller.get('/api/v1/insights', headers=admin).json()
    assert summary['total'] == 1 and summary['classified'] == 0
    assert summary['channels']['in_app'] == {'count': 1, 'avg_rating': 2.0, 'rated': 1}
    assert summary['languages']['scripts'] == {'Devanagari': 1} and sum(summary['languages']['estimated'].values()) == 1
    assert [row['actionable'] for row in summary['escalation']] == [0, 0, 0, 0]
    assert summary['regional_top_five'] == {}  # no fabricated issue counts without predictions

    log = caller.get('/api/v1/audit-log', headers=admin).json()
    assert log['entries'] and log['entries'][0]['complaint_id'] == created.json()['feedback_id']
    users = caller.get('/api/v1/users', headers=admin).json()
    assert all('token_hash' not in user for user in users)
    assert caller.get('/api/v1/insights').status_code == 401


def test_dashboard_routes_serve_react_build_with_legacy_fallback(tmp_path):
    from pathlib import Path
    caller = TestClient(create_app(tmp_path, 'operator'))
    built = (Path(__file__).resolve().parents[1] / 'web' / 'dist' / 'admin.js').is_file()
    page = caller.get('/').text
    assert ('admin-bundle.js' in page) == built
    assert caller.get('/intake/internal').status_code == 200
    assert 'operations.js' in caller.get('/legacy').text


def test_language_estimate_covers_the_four_rt05_varieties():
    from backend.language import estimate
    assert estimate('Freezer not working, ice cream melted.')[0] == 'English'
    assert estimate('Bahut der lagi billing mein, sirf ek counter khula tha.')[0] == 'Hinglish'
    assert estimate('Indha kadai la queue romba neram aachu, counter onnu dhaan open.')[0] == 'Tamil'
    assert estimate('Counter var khup gardi hoti, ekach counter chalu hota.')[0] == 'Marathi'
    assert estimate('')[0] == 'Unknown'
