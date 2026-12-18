import pytest

from backend.hybrid_analysis import HybridEngine
from backend.intelligence import ModelUnavailable

TAXONOMY = {'IT01', 'IT10', 'NI01'}


class Local:
    def __init__(self, confidence, severity='low'):
        self.confidence, self.severity = confidence, severity

    def analyze_feedback(self, text, payload):
        return {'issue_type_id': 'IT01', 'severity': self.severity, 'actionable': True, 'confidence': self.confidence,
                'model_version': 'local-v1', 'evidence': [{'start': 0, 'end': len(text), 'quote': text}]}


class Cloud:
    def __init__(self, provider, issue='IT10', quote=None, down=False):
        self.provider, self.issue, self.quote, self.down, self.calls = provider, issue, quote, down, 0

    def analyze_feedback(self, text, payload):
        self.calls += 1
        if self.down:
            raise ModelUnavailable('quota')
        quote = self.quote if self.quote is not None else text
        return {'issue_type_id': self.issue, 'severity': 'high', 'actionable': True, 'confidence': 0.9,
                'model_version': self.provider + ':m', 'evidence': [{'start': 0, 'end': len(quote), 'quote': quote}]}


def test_confident_routine_complaint_stays_local():
    cloud = Cloud('openrouter')
    result = HybridEngine(Local(0.95), [cloud], TAXONOMY).analyze('Queue was long')
    assert result['provider'] == 'local' and result['routing'] == 'local_confident' and cloud.calls == 0


def test_uncertain_and_serious_cases_go_to_cloud():
    text = 'Freezer warm, ice cream melted'
    assert HybridEngine(Local(0.4), [Cloud('openrouter')], TAXONOMY).analyze(text)['routing'] == 'cloud_low_confidence'
    serious = HybridEngine(Local(0.95, 'high'), [Cloud('openrouter')], TAXONOMY).analyze(text)
    assert serious['provider'] == 'openrouter' and serious['routing'] == 'cloud_serious'


def test_falls_back_across_providers_then_to_local():
    text = 'Freezer warm'
    nvidia = Cloud('nvidia')
    result = HybridEngine(Local(0.4), [Cloud('openrouter', down=True), nvidia], TAXONOMY).analyze(text)
    assert result['provider'] == 'nvidia' and nvidia.calls == 1
    kept = HybridEngine(Local(0.4), [Cloud('openrouter', down=True)], TAXONOMY).analyze(text)
    assert kept['provider'] == 'local' and kept['routing'] == 'local_cloud_unavailable'


def test_invalid_cloud_results_are_never_used():
    text = 'Freezer warm'
    invented = HybridEngine(Local(0.4), [Cloud('openrouter', issue='IT99')], TAXONOMY).analyze(text)
    paraphrased = HybridEngine(Local(0.4), [Cloud('openrouter', quote='fridge hot')], TAXONOMY).analyze(text)
    assert invented['provider'] == paraphrased['provider'] == 'local'


def test_cloud_only_when_no_local_model():
    with pytest.raises(ModelUnavailable):
        HybridEngine(None, [Cloud('openrouter', down=True)], TAXONOMY).analyze('x')
    with pytest.raises(ValueError):
        HybridEngine(None, [], TAXONOMY)
