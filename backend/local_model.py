"""Load a checksum-pinned, data-only local RT-05 classifier."""
import hashlib
import hmac
import json
import math
import os
import re
from pathlib import Path

from backend.intelligence import Evidence, Prediction
from backend.taxonomy import SEVERITIES

WORD = re.compile(r"[^\W_]+")
TARGETS = ('issue_type_id', 'severity', 'actionable')
DIGITAL_ISSUES = frozenset(f'IT{number}' for number in range(23,30))


class LocalTextEngine:
    def __init__(self, data, taxonomy, digest):
        if data.get('schema') != 'rt05-sparse-text-v1':
            raise ValueError('Unsupported local model format')
        self.models = data['models']
        self.version = 'rt05-sparse-text-' + digest[:12]
        self.taxonomy = taxonomy
        allowed = {'issue_type_id':set(taxonomy),'severity':set(SEVERITIES),'actionable':{'0','1'}}
        for target in TARGETS:
            model = self.models[target]
            classes = set(model['priors'])
            if not classes or not classes <= allowed[target] or classes != set(model['denominators']):
                raise ValueError('Checkpoint labels do not match the verified taxonomy')
            for weights in (model['priors'].values(), model['denominators'].values()):
                if not all(isinstance(value,(float,int)) and math.isfinite(value) for value in weights):
                    raise ValueError('Invalid checkpoint weights')
            for entries in model['weights'].values():
                if any(label not in classes or not isinstance(value,(float,int)) or not math.isfinite(value)
                       for label, value in entries):
                    raise ValueError('Invalid checkpoint feature weights')

    def choose(self, target, tokens):
        model = self.models[target]
        weights = [model['weights'][token] for token in sorted(tokens) if token in model['weights']]
        scores = {label: prior-len(weights)*model['denominators'][label] for label,prior in model['priors'].items()}
        for entries in weights:
            for label, value in entries:
                scores[label] += value
        best = max(sorted(scores), key=scores.__getitem__)
        confidence = 1 / sum(math.exp(score-scores[best]) for score in scores.values())
        return best, confidence

    def analyze(self, text):
        return self.analyze_feedback(text, {})

    def analyze_feedback(self, text, payload):
        words = WORD.findall(text.casefold())
        tokens = set(words) | {a+'~'+b for a,b in zip(words,words[1:])}
        if payload.get('channel'):
            from backend.portals import CHANNELS
            tokens.add('@channel:' + CHANNELS[payload['channel']])
        issue, confidence = self.choose('issue_type_id',tokens)
        predicted_severity, _ = self.choose('severity',tokens)
        action, _ = self.choose('actionable',tokens)
        category = self.taxonomy[issue]
        severity = max(predicted_severity,category['policy_floor'],key=SEVERITIES.index)
        actionable = action == '1' and bool(category['department']) and bool(payload.get('store_id') or issue in DIGITAL_ISSUES)
        quote = text[:160]
        return Prediction(issue_type_id=issue, issue_name=category['name'], severity=severity,
                          policy_floor=category['policy_floor'], owner_department=category['department'],
                          actionable=actionable, confidence=confidence, model_version=self.version,
                          evidence=[Evidence(start=0,end=len(quote),quote=quote)])


def load_local_engine(taxonomy):
    source = os.environ.get('TRUGVOX_LOCAL_CHECKPOINT')
    expected = os.environ.get('TRUGVOX_LOCAL_CHECKPOINT_SHA256','').lower()
    if not source or not re.fullmatch(r'[a-f0-9]{64}',expected) or not taxonomy:
        return None
    with Path(source).open('rb') as checkpoint:
        raw = checkpoint.read(40 * 1024 * 1024 + 1)
    computed = hashlib.sha256(raw).hexdigest()
    if len(raw) > 40 * 1024 * 1024 or not hmac.compare_digest(computed,expected):
        raise ValueError('Local checkpoint does not match the configured SHA-256')
    model = json.loads(raw)
    taxonomy_path = Path(os.environ['TRUGVOX_ISSUE_TAXONOMY'])
    taxonomy_hash = hashlib.sha256(taxonomy_path.read_bytes()).hexdigest()
    if not hmac.compare_digest(model.get('taxonomy_sha256',''), taxonomy_hash):
        raise ValueError('Local checkpoint taxonomy does not match the configured organizer file')
    return LocalTextEngine(model,taxonomy,computed)
