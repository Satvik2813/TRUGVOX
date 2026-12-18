from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.model1_demo import register_model1_demo


def client(mode='offline'):
    app = FastAPI()
    register_model1_demo(app, lambda: None, mode, {'ST-A': {'name': 'Saffron Market Alpha', 'region': 'South'}})
    return TestClient(app)


def setup_model1(monkeypatch, tmp_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'issue_taxonomy.csv').write_text('issue_type_id\n', encoding='utf-8')
    (data / 'week_calendar.csv').write_text('week_index,week_start,week_end,labelled_period\n1,2026-03-30,2026-04-05,train\n',
                                            encoding='utf-8')
    (tmp_path / 'models' / 'model1' / 'FULL_CODE').mkdir(parents=True)
    monkeypatch.setenv('TRUGVOX_OFFLINE_MODEL', 'model1')
    monkeypatch.setenv('TRUGVOX_MODELS_DIR', str(tmp_path / 'models'))
    monkeypatch.setenv('TRUGVOX_ISSUE_TAXONOMY', str(data / 'issue_taxonomy.csv'))
    monkeypatch.delenv('TRUGVOX_MODEL1_CODE_SHA256', raising=False)


def test_demo_runs_only_in_offline_model1(monkeypatch, tmp_path):
    setup_model1(monkeypatch, tmp_path)
    assert client('online').get('/api/v1/model1/weeks').status_code == 409
    monkeypatch.setenv('TRUGVOX_OFFLINE_MODEL', 'model2')
    assert client().post('/api/v1/model1/detect', json={'as_of': '2026-03-30'}).status_code == 409


def test_demo_weeks_come_from_the_official_calendar(monkeypatch, tmp_path):
    setup_model1(monkeypatch, tmp_path)
    c = client()
    assert c.get('/api/v1/model1/weeks').json() == {'weeks': ['2026-03-30']}
    assert c.post('/api/v1/model1/detect', json={'as_of': '2026-03-31'}).status_code == 422
    assert c.post('/api/v1/model1/brief', json={'as_of': '../etc'}).status_code == 422


def test_demo_refuses_model1_code_that_does_not_match_its_pin(monkeypatch, tmp_path):
    setup_model1(monkeypatch, tmp_path)
    monkeypatch.setenv('TRUGVOX_MODEL1_CODE_SHA256', '0' * 64)
    assert client().get('/api/v1/model1/weeks').status_code == 503
