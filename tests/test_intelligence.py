import pytest
from backend.intelligence import Prediction, UnavailableEngine, ModelUnavailable

def test_evidence_and_taxonomy_integrity():
    p = Prediction(issue_type_id='organizer-id', severity='low', actionable=True, confidence=.5,
                   model_version='test-only', evidence=[{'start': 0, 'end': 6, 'quote': 'broken'}])
    assert p.validate_against('broken till', {'organizer-id'}) is p
    with pytest.raises(ValueError):
        p.validate_against('working till', {'organizer-id'})
    with pytest.raises(ValueError):
        p.validate_against('broken till', {'other'})

def test_no_silent_substitution():
    with pytest.raises(ModelUnavailable):
        UnavailableEngine().analyze('feedback')
