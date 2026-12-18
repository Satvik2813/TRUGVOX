"""Online-only analysis through NVIDIA Kimi K3.1 Pro or a free OpenRouter model.

The model proposes a category, impact and a verbatim evidence quote. Everything that the official
rules define is applied deterministically here: the issue ID must exist in the organizer taxonomy,
severity = max(policy floor, impact), owner and actionability come from the taxonomy, and the
evidence quote must be found verbatim in the original text. Offline mode never constructs this engine.
"""
import json
import os
import re

from backend.intelligence import ModelUnavailable
from backend.multi_issue import keep_extras
from backend.taxonomy import SEVERITIES
from backend.transports import OfflineError, OnlineAdapter, ProviderError

ENDPOINT = 'https://integrate.api.nvidia.com/v1/chat/completions'
DEFAULT_MODEL = 'moonshotai/kimi-k3.1-pro'
MAX_TEXT = 20000
ONLINE_ISSUES = frozenset(f'IT{number}' for number in range(23, 30))

OPENROUTER_ENDPOINT = 'https://openrouter.ai/api/v1/chat/completions'
OPENROUTER_DEFAULT_MODEL = 'nvidia/nemotron-3-ultra-550b-a55b:free'
# RT-05 annotation guideline, quoted to the model so its impact judgement follows the official labels.
SEVERITY_GUIDE = (
    'Impact is judged from the text. critical = actual harm or imminent danger: injury, illness or hospital visit, '
    'an allergic reaction or an allergen present but not declared on the label, assault or harassment. '
    'Otherwise: a minor one-off note -> low; repeated (again, every time, for weeks), widespread, costly '
    '(money lost, wasted trip, spoilt goods) or clearly serious -> medium or high. Failed payments are at least medium. '
    'Do not under-rate: complaints that mention repetition, money, health, safety or many customers are usually medium or high.'
)
ACTIONABLE_GUIDE = (
    'Actionable = 1 only when all hold: it is a real issue (IT01-IT30, not praise, chatter or spam); it is specific '
    '(what/where/when details, not a generic rant like "worst store ever"); and it can be routed (the store is known or '
    'named, or it is an order/app/payment/refund/loyalty issue IT23-IT29). Second-hand chatter, routine staff notes, '
    'questions and suggestions are NI02; adverts and gibberish are NI03.'
)


class KimiAdapter(OnlineAdapter):
    provider, endpoint = 'nvidia', ENDPOINT

    def __init__(self, client, key, model=DEFAULT_MODEL, *, enabled=False):
        if self.provider == 'nvidia' and model != DEFAULT_MODEL:
            raise ValueError('Only NVIDIA Kimi K3.1 Pro is allowed')
        super().__init__(client, enabled=enabled)
        self.headers = {'Authorization': 'Bearer ' + key, 'Accept': 'application/json'}
        self.model = model

    def request_body(self, messages):
        return {'model': self.model, 'messages': messages, 'temperature': 0, 'max_tokens': 8000, 'stream': False}

    def complete(self, messages):
        r = self.request('POST', self.endpoint, headers=self.headers, json=self.request_body(messages))
        try:
            content = r.json()['choices'][0]['message']['content']
        except (ValueError, KeyError, IndexError, TypeError):
            raise ProviderError('Analysis response has no message content') from None
        if not isinstance(content, str):
            raise ProviderError('Analysis response has no message content')
        return content


class OpenRouterAdapter(KimiAdapter):
    """OpenRouter chat completions, restricted to free models (IDs ending in ':free')."""
    provider, endpoint = 'openrouter', OPENROUTER_ENDPOINT

    def __init__(self, client, key, model=OPENROUTER_DEFAULT_MODEL, *, enabled=False):
        if not re.fullmatch(r'[a-z0-9_.-]+/[a-z0-9_.-]+:free', model):
            raise ValueError('Only free OpenRouter models (ending in :free) are allowed')
        super().__init__(client, key, model, enabled=enabled)
        self.headers.update({'HTTP-Referer': 'http://127.0.0.1:8000', 'X-Title': 'TRUGVOX'})

    def request_body(self, messages):
        return {**super().request_body(messages),
                'provider': {'max_price': {'prompt': 0, 'completion': 0, 'request': 0}}}


def _parse(content):
    content = re.sub(r'<think>.*?</think>', '', content, flags=re.S)
    match = re.search(r'\{.*\}', content, flags=re.S)
    if not match:
        raise ValueError('Analysis response is not JSON')
    return json.loads(match.group(0))


class KimiEngine:
    def __init__(self, adapter, taxonomy):
        if not taxonomy:
            raise ValueError('Official taxonomy required')
        self.adapter, self.taxonomy = adapter, taxonomy
        self.provider = getattr(adapter, 'provider', 'nvidia')
        catalogue = '\n'.join(f"{k} | {v['name']} | floor={v['policy_floor']} | owner={v['department'] or 'None'} | {v['description']}"
                              for k, v in taxonomy.items())
        self.system = (
            'You classify retail customer and staff feedback for Saffron Retail Group. '
            'Use ONLY these official issue types (ID | name | policy floor | owner | description):\n'
            + catalogue + '\n\nChoose the single best-matching category for the main problem. If the feedback also describes other distinct '
            'problems (for example rotten produce, a broken AC and a rude guard in one message), list each of them in '
            'additional_issues with its own category, impact and exact quote; otherwise give an empty list. Impact severity: ' + SEVERITY_GUIDE +
            '\n' + ACTIONABLE_GUIDE + ' '
            'Feedback may be in any Indian language or code-mixed; never translate the evidence quote. '
            'Reply with one JSON object only, no prose: {"issue_type_id": str, "impact_severity": "low|medium|high|critical", '
            '"actionable": 0 or 1, "confidence": 0..1, "evidence_quote": exact substring copied from the feedback, '
            '"detected_language": str, "normalized_english": str, "recommended_action": str, '
            '"additional_issues": [{"issue_type_id": str, "impact_severity": "low|medium|high|critical", '
            '"evidence_quote": exact substring copied from the feedback}]}'
        )

    @property
    def model_version(self):
        return self.provider + ':' + self.adapter.model

    def analyze(self, text):
        return self.analyze_feedback(text, {})

    def analyze_feedback(self, text, payload):
        channel = payload.get('channel') or 'unknown'
        # The model judges "can it be routed" from this line; it gets only whether the store is known, never the store ID.
        store = 'known' if payload.get('store_id') else 'not given'
        try:
            content = self.adapter.complete([
                {'role': 'system', 'content': self.system},
                {'role': 'user', 'content': f'Channel: {channel}\nStore: {store}\nFeedback:\n{text[:MAX_TEXT]}'}])
        except OfflineError:
            raise ModelUnavailable('Online analysis disabled') from None
        except ProviderError as error:
            status = getattr(error, 'status_code', None)
            if status in (401, 403, 404, 429, 500, 502, 503, 504):
                raise ModelUnavailable(f'{self.provider} analysis unavailable (HTTP {status})') from None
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
        # Routing rules from the RT-05 guideline, applied after the model: an operational issue is routable only when
        # the store is known or it is an order/app/payment/refund/loyalty issue (IT23-IT29); a high or critical
        # operational issue that is routable is always sent to its owner, whatever the model's actionable flag.
        routable = bool(payload.get('store_id')) or issue in ONLINE_ISSUES
        model_actionable = str(data.get('actionable')) in ('1', 'True', 'true')
        actionable = bool(entry['department']) and routable and (
            model_actionable or severity in ('high', 'critical')
            or (issue in ONLINE_ISSUES and severity == 'medium'))  # money or an order affected (e.g. IT27 payment failure)
        try:
            confidence = min(1.0, max(0.0, float(data.get('confidence', 0))))
        except (TypeError, ValueError):
            confidence = 0.0
        extras = keep_extras(issue, self._additional(text, data.get('additional_issues'), bool(payload.get('store_id')), model_actionable))
        return {
            **({'additional_issues': extras} if extras else {}),
            'issue_type_id': issue, 'issue_name': entry['name'], 'severity': severity, 'policy_floor': entry['policy_floor'],
            'actionable': actionable, 'owner_department': entry['department'], 'confidence': confidence,
            'model_version': self.model_version, 'evidence': evidence,
            'detected_language': (str(data['detected_language'])[:100] if data.get('detected_language') else None),
            'normalized_english': (str(data['normalized_english'])[:MAX_TEXT] if data.get('normalized_english') else None),
            'recommended_action': (str(data['recommended_action'])[:1000] if data.get('recommended_action') else None),
        }

    def _additional(self, text, items, routable, model_actionable):
        """Other problems the model listed, kept only with an official category and a verbatim quote (never guessed)."""
        found = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            issue = str(item.get('issue_type_id', '')).strip().upper()
            quote = str(item.get('evidence_quote') or '').strip()
            start = text.find(quote) if quote else -1
            if issue not in self.taxonomy or start < 0:
                continue
            entry = self.taxonomy[issue]
            impact = str(item.get('impact_severity', 'low')).lower()
            severity = max(entry['policy_floor'], impact if impact in SEVERITIES else 'low', key=SEVERITIES.index)
            actionable = bool(entry['department']) and (routable or issue in ONLINE_ISSUES) and (
                model_actionable or severity in ('high', 'critical') or (issue in ONLINE_ISSUES and severity == 'medium'))
            found.append({'issue_type_id': issue, 'issue_name': entry['name'], 'severity': severity,
                          'owner_department': entry['department'], 'actionable': actionable,
                          'evidence': {'start': start, 'end': start + len(quote), 'quote': quote}})
        return found


def configured_online_engine(mode, taxonomy):
    """Return an online engine only when every explicit online opt-in is present; otherwise None."""
    choice = os.environ.get('TRUGVOX_ONLINE_ANALYSIS')
    if mode != 'online' or choice not in ('nvidia', 'openrouter', 'hybrid', 'api') or not taxonomy:
        return None
    if choice in ('hybrid', 'api'):
        return configured_hybrid_engine(taxonomy, local=(choice == 'hybrid'))
    if choice == 'openrouter':
        if not os.environ.get('OPENROUTER_API_KEY'):
            return None
        import httpx
        client = httpx.Client(timeout=120, follow_redirects=False)
        try:
            adapter = OpenRouterAdapter(client, os.environ['OPENROUTER_API_KEY'],
                                        os.environ.get('OPENROUTER_MODEL') or OPENROUTER_DEFAULT_MODEL, enabled=True)
        except ValueError:
            client.close()
            raise
        return KimiEngine(adapter, taxonomy)
    if os.environ.get('NVIDIA_FREE_QUOTA_CONFIRMED') != '1' or not os.environ.get('NVIDIA_API_KEY'):
        return None
    model = os.environ.get('NVIDIA_MODEL') or DEFAULT_MODEL
    if model != DEFAULT_MODEL:
        raise ValueError('Only NVIDIA Kimi K3.1 Pro is allowed')
    import httpx
    client = httpx.Client(timeout=90, follow_redirects=False)
    adapter = KimiAdapter(client, os.environ['NVIDIA_API_KEY'], model, enabled=True)
    return KimiEngine(adapter, taxonomy)


def configured_hybrid_engine(taxonomy, local=True):
    """Cloud chain in owner priority order: NVIDIA Kimi first, then a free OpenRouter model.

    local=True (hybrid): the local model answers confident routine cases and the chain handles the rest.
    local=False (api): every record goes to the chain; if no provider answers, the job waits and retries.
    """
    from backend.hybrid_analysis import HybridEngine
    from backend.local_model import load_local_engine
    import httpx
    if local:
        try:
            local = load_local_engine(taxonomy)
        except (OSError, ValueError, KeyError):
            local = None
    else:
        local = None
    clouds = []
    if os.environ.get('NVIDIA_API_KEY') and os.environ.get('NVIDIA_FREE_QUOTA_CONFIRMED') == '1':
        clouds.append(KimiEngine(KimiAdapter(httpx.Client(timeout=120, follow_redirects=False), os.environ['NVIDIA_API_KEY'],
                                             os.environ.get('NVIDIA_MODEL') or DEFAULT_MODEL, enabled=True), taxonomy))
    if os.environ.get('OPENROUTER_API_KEY'):
        clouds.append(KimiEngine(OpenRouterAdapter(httpx.Client(timeout=120, follow_redirects=False), os.environ['OPENROUTER_API_KEY'],
                                                   os.environ.get('OPENROUTER_MODEL') or OPENROUTER_DEFAULT_MODEL, enabled=True), taxonomy))
    if local is None and not clouds:
        return None
    return HybridEngine(local, clouds, taxonomy, float(os.environ.get('TRUGVOX_CLOUD_CONFIDENCE') or 0.7))
