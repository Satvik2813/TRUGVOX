import json

import httpx
import pytest

from backend.inference_worker import InferenceWorker
from backend.intelligence import ModelUnavailable, Prediction
from backend.nvidia_analysis import DEFAULT_MODEL, ENDPOINT, KimiAdapter, KimiEngine, configured_online_engine

TAXONOMY = {
    'IT01': {'name': 'Checkout queues', 'policy_floor': 'low', 'department': 'Store Ops', 'description': 'Long queues'},
    'IT27': {'name': 'Payment failure', 'policy_floor': 'medium', 'department': 'Digital', 'description': 'Failed payments'},
    'NI01': {'name': 'Praise', 'policy_floor': 'low', 'department': None, 'description': 'Positive'},
}


def engine(reply, status=200, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        assert str(request.url) == ENDPOINT and request.headers['Authorization'] == 'Bearer fixture-key'
        return httpx.Response(status, json={'choices': [{'message': {'content': reply}}]})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return KimiEngine(KimiAdapter(client, 'fixture-key', enabled=True), TAXONOMY)


def test_kimi_output_is_bound_to_official_rules_and_verbatim_evidence():
    text = 'UPI payment failed twice, money deducted. Very bad.'
    seen = []
    reply = '<think>scratch</think>{"issue_type_id":"it27","impact_severity":"low","actionable":1,"confidence":0.9,' \
            '"evidence_quote":"UPI payment failed twice","detected_language":"English","normalized_english":"x","recommended_action":"Refund"}'
    result = engine(reply, seen=seen).analyze_feedback(text, {'channel': 'in_app', 'store_id': 'ST-1'})
    assert result['severity'] == 'medium'  # max(policy floor, impact)
    assert result['owner_department'] == 'Digital' and result['actionable'] is True
    assert result['model_version'] == 'nvidia:' + DEFAULT_MODEL
    Prediction.model_validate({**result, 'provider': 'nvidia', 'execution_mode': 'online'}).validate_against(text, set(TAXONOMY))
    sent = json.dumps(seen[0])
    assert 'ST-1' not in sent and seen[0]['model'] == DEFAULT_MODEL and seen[0]['temperature'] == 0


def test_invented_category_paraphrased_quote_and_non_actionable_category():
    with pytest.raises(ValueError):
        engine('{"issue_type_id":"IT99","impact_severity":"low","evidence_quote":"a"}').analyze('a queue')
    paraphrase = engine('{"issue_type_id":"IT01","impact_severity":"low","actionable":1,"evidence_quote":"queue too long"}').analyze('The line was long')
    with pytest.raises(ValueError):
        Prediction.model_validate({**paraphrase, 'provider': 'nvidia'})
    praise = engine('{"issue_type_id":"NI01","impact_severity":"low","actionable":1,"evidence_quote":"Great"}').analyze('Great staff')
    assert praise['actionable'] is False and praise['owner_department'] is None


def test_provider_outage_blocks_instead_of_inventing():
    with pytest.raises(ModelUnavailable):
        engine('{}', status=429).analyze('queue')


def test_cloud_engine_is_never_built_or_run_offline(monkeypatch):
    monkeypatch.setenv('TRUGVOX_ONLINE_ANALYSIS', 'nvidia')
    monkeypatch.setenv('NVIDIA_API_KEY', 'fixture-key')
    monkeypatch.setenv('NVIDIA_FREE_QUOTA_CONFIRMED', '1')
    assert configured_online_engine('offline', TAXONOMY) is None
    assert configured_online_engine('online', {}) is None
    monkeypatch.setenv('NVIDIA_FREE_QUOTA_CONFIRMED', '0')
    assert configured_online_engine('online', TAXONOMY) is None
    with pytest.raises(ValueError):
        InferenceWorker(None, None, engine('{}'), TAXONOMY, mode='offline')


def test_online_app_stores_kimi_prediction_end_to_end(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app import create_app
    monkeypatch.setenv('TRUGVOX_MODE', 'online')
    reply = '{"issue_type_id":"IT01","impact_severity":"medium","actionable":1,"confidence":0.8,"evidence_quote":"25 minutes"}'
    app = create_app(tmp_path, 'operator', intelligence_engine=engine(reply), taxonomy=TAXONOMY)
    caller = TestClient(app)
    created = caller.post('/api/v1/customer/online', json={'text': 'Queue took 25 minutes', 'rating': 2, 'store': 'unknown'},
                          headers={'Idempotency-Key': 'kimi-e2e'}).json()
    assert caller.get('/api/v1/health').json()['analysis_provider'] == 'nvidia'
    assert app.state.inference_worker.run_once() == 'DONE'
    detail = caller.get('/api/v1/complaints/' + created['feedback_id'], headers={'Authorization': 'Bearer operator'}).json()
    p = detail['prediction']
    assert p['provider'] == 'nvidia' and p['execution_mode'] == 'online' and p['severity'] == 'medium'
    assert p['evidence'] == [{'start': 11, 'end': 21, 'quote': '25 minutes'}]


def test_online_analysis_runs_bounded_parallel_leases(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app import create_app
    monkeypatch.setenv('TRUGVOX_MODE', 'online')
    monkeypatch.setenv('TRUGVOX_ANALYSIS_CONCURRENCY', '2')
    app = create_app(tmp_path, 'operator', intelligence_engine=engine('{}'), taxonomy=TAXONOMY)
    caller = TestClient(app)
    for i in range(3):
        caller.post('/api/v1/customer/online', json={'text': f'Queue took {i} hours', 'rating': 2, 'store': 'unknown'},
                    headers={'Idempotency-Key': f'par-{i}'})
    worker = app.state.inference_worker
    first, second, third = worker.claim(), worker.claim(), worker.claim()
    assert first and second and third is None and first['id'] != second['id']


def test_openrouter_accepts_only_free_models(monkeypatch):
    from backend.nvidia_analysis import OpenRouterAdapter, OPENROUTER_ENDPOINT
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(ValueError):
        OpenRouterAdapter(client, 'k', 'openai/gpt-5', enabled=True)
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={'choices': [{'message': {'content':
            '{"issue_type_id":"IT01","impact_severity":"low","actionable":1,"evidence_quote":"queue"}'}}]})
    adapter = OpenRouterAdapter(httpx.Client(transport=httpx.MockTransport(handler)), 'k', 'z-ai/glm-5.3:free', enabled=True)
    result = KimiEngine(adapter, TAXONOMY).analyze('long queue today')
    request = json.loads(seen[0].content)
    assert str(seen[0].url) == OPENROUTER_ENDPOINT and request['model'] == 'z-ai/glm-5.3:free'
    assert request['provider']['max_price'] == {'prompt': 0, 'completion': 0, 'request': 0}
    assert result['model_version'] == 'openrouter:z-ai/glm-5.3:free'
    monkeypatch.setenv('TRUGVOX_ONLINE_ANALYSIS', 'openrouter')
    monkeypatch.setenv('OPENROUTER_API_KEY', 'k')
    monkeypatch.setenv('OPENROUTER_MODEL', 'anthropic/claude-paid')
    with pytest.raises(ValueError):
        configured_online_engine('online', TAXONOMY)
    assert configured_online_engine('offline', TAXONOMY) is None


def test_cloud_keys_alone_do_not_enable_analysis_and_nvidia_model_is_pinned(monkeypatch):
    monkeypatch.delenv('TRUGVOX_ONLINE_ANALYSIS', raising=False)
    monkeypatch.setenv('NVIDIA_API_KEY', 'fixture-key')
    monkeypatch.setenv('NVIDIA_FREE_QUOTA_CONFIRMED', '1')
    monkeypatch.setenv('OPENROUTER_API_KEY', 'fixture-key')
    assert configured_online_engine('online', TAXONOMY) is None
    monkeypatch.setenv('TRUGVOX_ONLINE_ANALYSIS', 'nvidia')
    monkeypatch.setenv('NVIDIA_MODEL', 'unsupported-model')
    with pytest.raises(ValueError, match='Only NVIDIA Kimi'):
        configured_online_engine('online', TAXONOMY)


def test_routing_rules_follow_the_rt05_guideline():
    hazard = '{"issue_type_id":"IT01","impact_severity":"high","actionable":0,"evidence_quote":"Freezer warm"}'
    routed = engine(hazard).analyze_feedback('Freezer warm, a customer slipped', {'channel': 'staff', 'store_id': 'ST-1'})
    assert routed['actionable'] is True  # serious issue at a known store is always routed
    unknown = engine(hazard).analyze_feedback('Freezer warm, a customer slipped', {'channel': 'online'})
    assert unknown['actionable'] is False  # no store, not an online issue: cannot be routed
    payment = '{"issue_type_id":"IT27","impact_severity":"medium","actionable":1,"evidence_quote":"UPI failed"}'
    assert engine(payment).analyze_feedback('UPI failed, money debited', {'channel': 'in_app'})['actionable'] is True


def test_payment_failure_is_routed_even_when_the_model_says_not_actionable():
    reply = '{"issue_type_id":"IT27","impact_severity":"low","actionable":0,"evidence_quote":"UPI failed"}'
    result = engine(reply).analyze_feedback('UPI failed, paisa kat gaya', {'channel': 'in_app'})
    assert result['severity'] == 'medium' and result['actionable'] is True  # IT27 floor is medium: money is held


def test_model_is_told_whether_the_store_is_known_without_the_store_id():
    seen = []
    reply = '{"issue_type_id":"IT01","impact_severity":"low","actionable":1,"confidence":0.9,"evidence_quote":"queue",' \
            '"detected_language":"English","normalized_english":"x","recommended_action":"x"}'
    engine(reply, seen=seen).analyze_feedback('Long queue', {'channel': 'online', 'store_id': 'ST-BLYKN'})
    engine(reply, seen=seen).analyze_feedback('Long queue', {'channel': 'online'})
    known, unknown = seen[0]['messages'][1]['content'], seen[1]['messages'][1]['content']
    assert 'Store: known\n' in known and 'ST-BLYKN' not in json.dumps(seen[0])
    assert 'Store: not given\n' in unknown


def test_other_problems_in_the_same_feedback_become_verified_additional_issues():
    taxonomy = {**TAXONOMY,
                'IT11': {'name': 'Equipment breakdown', 'policy_floor': 'low', 'department': 'Store Ops', 'description': 'AC'},
                'IT15': {'name': 'Poor fresh produce', 'policy_floor': 'low', 'department': 'Supply Chain', 'description': 'Rotten'},
                'IT03': {'name': 'Unhelpful staff', 'policy_floor': 'low', 'department': 'HR', 'description': 'Rude'}}
    text = 'POTATOES KULLIPOINAI, AC WORK CHESTHALE, SECURITY RASH GAH UNNADU'
    reply = json.dumps({'issue_type_id': 'IT15', 'impact_severity': 'medium', 'actionable': 1, 'confidence': 0.8,
                        'evidence_quote': 'POTATOES KULLIPOINAI', 'detected_language': 'Telugu', 'normalized_english': 'x',
                        'recommended_action': 'x', 'additional_issues': [
                            {'issue_type_id': 'IT11', 'impact_severity': 'medium', 'evidence_quote': 'AC WORK CHESTHALE'},
                            {'issue_type_id': 'IT03', 'impact_severity': 'low', 'evidence_quote': 'SECURITY RASH GAH UNNADU'},
                            {'issue_type_id': 'IT03', 'impact_severity': 'low', 'evidence_quote': 'the guard was rude'},  # paraphrase
                            {'issue_type_id': 'IT99', 'impact_severity': 'low', 'evidence_quote': 'AC WORK'},  # invented
                            {'issue_type_id': 'IT15', 'impact_severity': 'low', 'evidence_quote': 'POTATOES'}]})  # main issue again
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={'choices': [{'message': {'content': reply}}]})))
    result = KimiEngine(KimiAdapter(client, 'k', enabled=True), taxonomy).analyze_feedback(text, {'channel': 'online', 'store_id': 'S1'})
    extras = result['additional_issues']
    assert [(e['issue_type_id'], e['owner_department'], e['severity'], e['actionable']) for e in extras] == [
        ('IT11', 'Store Ops', 'medium', True), ('IT03', 'HR', 'low', True)]
    Prediction.model_validate({**result, 'provider': 'nvidia', 'execution_mode': 'online'}).validate_against(text, set(taxonomy))
    unknown_store = KimiEngine(KimiAdapter(client, 'k', enabled=True), taxonomy).analyze_feedback(text, {'channel': 'online'})
    assert 'additional_issues' not in unknown_store  # nothing can be routed without a store
