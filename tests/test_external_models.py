import os
from pathlib import Path

import pytest

from backend import external_models
from backend.external_models import Model1Engine, Model2Engine, configured_offline_engine, tree_sha256

MODELS = Path(os.environ.get('TRUGVOX_MODELS_DIR') or Path.home() / '.trugvox' / 'models')
DATA = Path.home() / '.trugvox/organizer/rt05-39bdaa32c5b3/pack/R5_Voice_of_Store_Engine/data'


def test_tampered_model_code_is_refused(tmp_path):
    code = tmp_path / 'model1' / 'FULL_CODE'
    code.mkdir(parents=True)
    (code / 'r5lib.py').write_text('x = 1\n')
    good = tree_sha256(code)
    (code / 'r5lib.py').write_text('x = 2\n')
    with pytest.raises(ValueError):
        Model1Engine(tmp_path / 'model1', tmp_path, {}, code_sha256=good)


def test_model2_refuses_an_unpinned_pickle(tmp_path):
    root = tmp_path / 'model2'
    (root / 'FULL_CODE').mkdir(parents=True)
    (root / 'models').mkdir()
    (root / 'models' / 'model2.pkl').write_bytes(b'not trusted')
    with pytest.raises(ValueError):
        Model2Engine(root, {}, model_sha256=None)


def test_no_offline_model_selected_keeps_builtin(monkeypatch):
    monkeypatch.delenv('TRUGVOX_OFFLINE_MODEL', raising=False)
    assert configured_offline_engine({}) is None


@pytest.mark.skipif(not (MODELS / 'model1' / 'FULL_CODE').is_dir() or not (DATA / 'feedback.csv').is_file(),
                    reason='Model 1 or the organizer pack is not installed on this machine')
def test_model1_labels_a_complaint_with_official_rules(monkeypatch):
    from backend.taxonomy import read_taxonomy
    monkeypatch.setenv('TRUGVOX_ISSUE_TAXONOMY', str(DATA / 'issue_taxonomy.csv'))
    taxonomy = read_taxonomy()
    engine = Model1Engine(MODELS / 'model1', DATA, taxonomy)
    result = engine.analyze_feedback('Freezer not working, ice cream melted at Velachery.', {'channel': 'online'})
    assert result['issue_type_id'] == 'IT10' and result['severity'] in ('high', 'critical')
    assert result['evidence'][0]['quote'] in 'Freezer not working, ice cream melted at Velachery.'
    for name in external_models.SHARED_MODULES:
        __import__('sys').modules.pop(name, None)


def test_offline_adapter_routes_medium_order_and_payment_issues():
    from backend.external_models import _Base
    taxonomy = {'IT27': {'name': 'Payment failure', 'policy_floor': 'medium', 'department': 'Digital'},
                'IT23': {'name': 'Delivery delay', 'policy_floor': 'low', 'department': 'Supply Chain'},
                'IT01': {'name': 'Queue', 'policy_floor': 'low', 'department': 'Store Ops'}}
    base = _Base(taxonomy)
    base.version = 'test'
    row = lambda issue, severity: {'issue_type_id': issue, 'severity': severity, 'actionable': 0}
    assert base._result('UPI failed', row('IT27', 'medium'), 0.9, routable=False)['actionable'] is True
    assert base._result('late', row('IT23', 'low'), 0.9, routable=False)['actionable'] is False  # minor: model decides
    assert base._result('queue', row('IT01', 'medium'), 0.9, routable=False)['actionable'] is False  # no store known
