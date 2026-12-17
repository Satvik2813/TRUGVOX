"""Online-only analysis through NVIDIA Kimi K3.1 Pro.

The model proposes a category, impact and a verbatim evidence quote. Everything that the official
rules define is applied deterministically here: the issue ID must exist in the organizer taxonomy,
severity = max(policy floor, impact), owner and actionability come from the taxonomy, and the
evidence quote must be found verbatim in the original text. Offline mode never constructs this engine.
"""
import json
import os
import re

from backend.intelligence import ModelUnavailable
from backend.taxonomy import SEVERITIES
from backend.transports import OfflineError, OnlineAdapter, ProviderError

ENDPOINT = 'https://integrate.api.nvidia.com/v1/chat/completions'
# The Build page lists the vendor identifier `kimi-k3.1-pro` but publishes no API `model` value.
# Confirm with the live key; override with NVIDIA_MODEL if the endpoint reports a different ID.
DEFAULT_MODEL = 'moonshotai/kimi-k3.1-pro'
MAX_TEXT = 20000

SEVERITY_GUIDE = (
    'critical: actual harm or imminent danger, illness, injury, undeclared allergen, assault or harassment. '
    'high: serious issue. medium: moderate impact, recurring or costly problem. low: minor or low-impact.'
)


class KimiAdapter(OnlineAdapter):
    def __init__(self, client, key, model=DEFAULT_MODEL, *, enabled=False):
        super().__init__(client, enabled=enabled)
        self.headers = {'Authorization': 'Bearer ' + key, 'Accept': 'application/json'}
        self.model = model

    def complete(self, messages):
        r = self.request('POST', ENDPOINT, headers=self.headers, json={
            'model': self.model, 'messages': messages, 'temperature': 0, 'max_tokens': 1200, 'stream': False})
        try:
            content = r.json()['choices'][0]['message']['content']
        except (ValueError, KeyError, IndexError, TypeError):
            raise ProviderError('Analysis response has no message content') from None
        if not isinstance(content, str):
            raise ProviderError('Analysis response has no message content')
        return content


def _parse(content):
    content = re.sub(r'<think>.*?</think>', '', content, flags=re.S)
    match = re.search(r'\{.*\}', content, flags=re.S)
    if not match:
        raise ValueError('Analysis response is not JSON')
    return json.loads(match.group(0))


class KimiEngine:
    provider = 'nvidia'

    def __init__(self, adapter, taxonomy):
        if not taxonomy:
            raise ValueError('Official taxonomy required')
        self.adapter, self.taxonomy = adapter, taxonomy
        catalogue = '\n'.join(f"{k} | {v['name']} | floor={v['policy_floor']} | owner={v['department'] or 'None'} | {v['description']}"
                              for k, v in taxonomy.items())
        self.system = (
            'You classify retail customer and staff feedback for Saffron Retail Group. '
            'Use ONLY these official issue types (ID | name | policy floor | owner | description):\n'
            + catalogue + '\n\nImpact severity guide: ' + SEVERITY_GUIDE +
            '\nActionable means a real operational issue with specific details that a department can act on. '
            'Feedback may be in any Indian language or code-mixed; never translate the evidence quote. '
            'Reply with one JSON object only, no prose: {"issue_type_id": str, "impact_severity": "low|medium|high|critical", '
            '"actionable": 0 or 1, "confidence": 0..1, "evidence_quote": exact substring copied from the feedback, '
            '"detected_language": str, "normalized_english": str, "recommended_action": str}'
        )

    @property
    def model_version(self):
        return 'nvidia:' + self.adapter.model

    def analyze(self, text):
        return self.analyze_feedback(text, {})

    def analyze_feedback(self, text, payload):
        channel = payload.get('channel') or 'unknown'
        try:
            content = self.adapter.complete([
                {'role': 'system', 'content': self.system},
                {'role': 'user', 'content': f'Channel: {channel}\nFeedback:\n{text[:MAX_TEXT]}'}])
        except OfflineError:
            raise ModelUnavailable('Online analysis disabled') from None
        except ProviderError as error:
            status = getattr(error, 'status_code', None)
            if status in (401, 403, 404, 429, 500, 502, 503, 504):
                raise ModelUnavailable(f'NVIDIA analysis unavailable (HTTP {status})') from None
            raise
        data = _parse(content)
        issue = str(data.get('issue_type_id', '')).strip().upper()
        if issue not in self.taxonomy:
            raise ValueError('Issue ID absent from official taxonomy')
        entry = self.taxonomy[issue]
        impact = str(data.get('impact_severity', 'low')).lower()
        impact = impact if impact in SEVERITIES else 'low'
        severity = max(entry['policy_floor'], impact, key=SEVERITIES.index)
        quote = str(data.get('evidence_quote') or '')
        start = text.find(quote) if quote else -1
        # A quote that is not verbatim yields an invalid span, which sends the result to human review.
        evidence = [{'start': start, 'end': start + len(quote), 'quote': quote}] if start >= 0 else [{'start': 0, 'end': 0, 'quote': quote}]
        actionable = bool(entry['department']) and str(data.get('actionable')) in ('1', 'True', 'true')
        try:
            confidence = min(1.0, max(0.0, float(data.get('confidence', 0))))
        except (TypeError, ValueError):
            confidence = 0.0
        return {
            'issue_type_id': issue, 'issue_name': entry['name'], 'severity': severity, 'policy_floor': entry['policy_floor'],
            'actionable': actionable, 'owner_department': entry['department'], 'confidence': confidence,
            'model_version': self.model_version, 'evidence': evidence,
            'detected_language': (str(data['detected_language'])[:100] if data.get('detected_language') else None),
            'normalized_english': (str(data['normalized_english'])[:MAX_TEXT] if data.get('normalized_english') else None),
            'recommended_action': (str(data['recommended_action'])[:1000] if data.get('recommended_action') else None),
        }


def configured_online_engine(mode, taxonomy):
    """Return a Kimi engine only when every explicit online opt-in is present; otherwise None."""
    if mode != 'online' or os.environ.get('TRUGVOX_ONLINE_ANALYSIS') != 'nvidia':
        return None
    if os.environ.get('NVIDIA_FREE_QUOTA_CONFIRMED') != '1' or not os.environ.get('NVIDIA_API_KEY') or not taxonomy:
        return None
    import httpx
    client = httpx.Client(timeout=90, follow_redirects=False)
    adapter = KimiAdapter(client, os.environ['NVIDIA_API_KEY'], os.environ.get('NVIDIA_MODEL') or DEFAULT_MODEL, enabled=True)
    return KimiEngine(adapter, taxonomy)
