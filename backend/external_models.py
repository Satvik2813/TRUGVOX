"""Offline Model 1 (ZENITH v2 rules engine) and Model 2 (all-Indian-language engine) behind one contract.

Both model folders live outside Git (default ~/.trugvox/models/model1 and model2) and are used unchanged.
Each is pinned: the SHA-256 of its code tree (and, for Model 2, of the classifier file trained locally from that
code) must match the configured value, or the engine refuses to load. Both run on CPU with no network; Model 2's
optional translator would only talk to a llama-server on 127.0.0.1, and it is not configured here.

Only one external model is loaded per process: both folders ship modules named r5lib/detector.
"""
import hashlib
import hmac
import importlib
import math
import os
import sys
from pathlib import Path

from backend.language import estimate
from backend.multi_issue import clauses, keep_extras
from backend.portals import CHANNELS

ONLINE_ISSUES = frozenset(f'IT{number}' for number in range(23, 30))
SHARED_MODULES = ('r5lib', 'detector', 'model2_lib', 'model2_config', 'translate_lib', 'translit', 'segment',
                  'concepts', 'free_lib', 'predict')


def tree_sha256(code_dir):
    """Deterministic digest of every .py file under FULL_CODE (path + bytes)."""
    digest = hashlib.sha256()
    for path in sorted(Path(code_dir).rglob('*.py')):
        if '__pycache__' in path.parts:
            continue
        digest.update(path.relative_to(code_dir).as_posix().encode() + b'\0' + path.read_bytes() + b'\0')
    return digest.hexdigest()


def _verify(actual, expected, what):
    if expected and not hmac.compare_digest(actual, expected.lower()):
        raise ValueError(f'{what} does not match its pinned SHA-256')


def _activate(code_dir):
    for name in SHARED_MODULES:
        sys.modules.pop(name, None)
    sys.path.insert(0, str(code_dir))


class _Base:
    provider = 'local'

    def __init__(self, taxonomy):
        self.taxonomy = taxonomy

    def _frame(self, text, payload):
        import pandas as pd
        rating = payload.get('rating')
        return pd.DataFrame([{'feedback_id': 'TRUGVOX-1', 'channel': CHANNELS.get(payload.get('channel'), payload.get('channel') or 'in_app'),
                              'store_id': payload.get('store_id') or None, 'rating': float(rating) if rating else float('nan'),
                              'text': text, 'created_at': None}])

    def _result(self, text, row, confidence, extra=None, routable=True):
        issue = str(row['issue_type_id'])
        entry = self.taxonomy[issue]
        severity = str(row['severity'])
        # Same RT-05 routing rule as online mode: an operational issue is routed when its store is known or it is an
        # order/app/payment/refund/loyalty issue (IT23-IT29); serious (high/critical) routable issues always are, and so
        # are IT23-IT29 issues at medium or above, where the customer's money or order is affected.
        routable = bool(routable) or issue in ONLINE_ISSUES
        actionable = bool(entry['department']) and routable and (
            bool(int(row['actionable'])) or severity in ('high', 'critical')
            or (issue in ONLINE_ISSUES and severity == 'medium'))  # money or an order affected (e.g. IT27 payment failure)
        quote = text[:160] or text
        result = {'issue_type_id': issue, 'issue_name': entry['name'], 'severity': severity,
                  'policy_floor': entry['policy_floor'], 'owner_department': entry['department'],
                  'actionable': actionable, 'confidence': round(float(confidence), 4),
                  'model_version': self.version, 'evidence': [{'start': 0, 'end': len(quote), 'quote': quote}],
                  'detected_language': estimate(text)[0]}
        reason = str(row.get('review_reason') or '').strip()
        if reason:
            result['routing'] = ('review: ' + reason)[:40]
        result.update(extra or {})
        return result

    def analyze(self, text):
        return self.analyze_feedback(text, {})

    def analyze_feedback(self, text, payload):
        # The whole text gives the main (official) prediction; each clause is classified by the same model to find
        # other distinct problems, which are routed to their own departments with the clause as verbatim evidence.
        spans = clauses(text)
        parts = [text] + ([text[start:end] for start, end in spans] if len(spans) >= 2 else [])
        batch = getattr(self, '_classify_batch', None)
        outputs = batch(parts, payload) if batch else [self._classify(part, payload) for part in parts]
        result = self._result(text, *outputs[0])
        if len(spans) >= 2:
            candidates = []
            for (start, end), output in zip(spans, outputs[1:]):
                part = self._result(text[start:end], *output)
                # A short clause is rarely "specific" on its own; when the whole complaint is specific and routable,
                # its other operational problems are routed too (as in online mode).
                part['actionable'] = part['actionable'] or bool(result['actionable'] and part['owner_department'])
                candidates.append({key: part[key] for key in ('issue_type_id', 'issue_name', 'severity', 'owner_department', 'actionable')}
                                  | {'evidence': {'start': start, 'end': end, 'quote': text[start:end]}})
            extras = keep_extras(result['issue_type_id'], candidates)
            if extras:
                result['additional_issues'] = extras
        return result


class Model1Engine(_Base):
    """ZENITH v2 engine: TF-IDF char/word n-grams + linear models, trained at load time on the public labels."""

    def __init__(self, model_dir, data_dir, taxonomy, code_sha256=None):
        super().__init__(taxonomy)
        code = Path(model_dir) / 'FULL_CODE'
        digest = tree_sha256(code)
        _verify(digest, code_sha256, 'Model 1 code')
        _activate(code)
        self.lib = importlib.import_module('r5lib')
        data = self.lib.load_folder(Path(data_dir) / 'feedback.csv')
        self.stores = data['stores']
        labelled = self.lib.labelled_frame(data)
        routable = self.lib.routable_flags(labelled, self.lib.resolve_store(labelled, self.stores))
        self.clf = self.lib.R5Classifier(data['taxonomy']).fit(labelled, routable)
        self.version = 'model1-zenith-v2-' + digest[:12]

    def _classify(self, text, payload):
        return self._classify_batch([text], payload)[0]

    def _classify_batch(self, texts, payload):
        # One call for the whole message and its clauses: rows are predicted independently, so the labels are the
        # same as classifying each text on its own, only faster.
        import pandas as pd
        df = pd.concat([self._frame(text, payload) for text in texts], ignore_index=True)
        df['feedback_id'] = [f'TRUGVOX-{i + 1}' for i in range(len(texts))]
        routable = self.lib.resolve_store(df, self.stores).notna().to_numpy()
        rows = self.clf.predict(df, routable)
        scores = self.clf.m_type.decision_function(self.clf.feat.transform(self.lib.model_text(df)))
        out = []
        for i in range(len(texts)):
            top = sorted(scores[i], reverse=True)
            confidence = 1 / (1 + math.exp(-2 * (top[0] - top[1]))) if len(top) > 1 else 1.0
            out.append((rows.iloc[i], confidence, None, bool(routable[i])))
        return out


class Model2Engine(_Base):
    """All-Indian-language engine: word map + Model 1 classifier; optional local translator (off by default)."""

    def __init__(self, model_dir, taxonomy, code_sha256=None, model_sha256=None):
        super().__init__(taxonomy)
        root = Path(model_dir)
        code = root / 'FULL_CODE'
        digest = tree_sha256(code)
        _verify(digest, code_sha256, 'Model 2 code')
        weights = root / 'models' / 'model2.pkl'
        raw = weights.read_bytes()
        _verify(hashlib.sha256(raw).hexdigest(), model_sha256, 'Model 2 classifier file')
        if not model_sha256:
            raise ValueError('Model 2 classifier file must be pinned (it is a pickle; load only a file you trained)')
        _activate(code)
        self.predict_mod = importlib.import_module('predict')
        self.model = self.predict_mod.load(weights)
        self.version = 'model2-indic-' + digest[:12]

    def _classify(self, text, payload):
        frame = self._frame(text, payload)
        out = self.predict_mod.predict_df(self.model, frame)
        row = out.iloc[0]
        routable = bool(self.model.stores is not None and self.predict_mod.r5lib.resolve_store(frame, self.model.stores).notna().iloc[0]) \
            if getattr(self.model, 'stores', None) is not None else bool(payload.get('store_id'))
        english = str(row.get('english_text') or '').strip()
        language = str(row.get('language') or '').strip()
        extra = {'detected_language': language.title() if language else estimate(text)[0]}
        if english and english != text:
            extra['normalized_english'] = english[:20000]
        return row, 0.9 if row.get('route') == 'core' else 0.6, extra, routable


def configured_offline_engine(taxonomy):
    """Select the offline engine from TRUGVOX_OFFLINE_MODEL (model1 | model2); None keeps the built-in checkpoint."""
    choice = os.environ.get('TRUGVOX_OFFLINE_MODEL', '').strip().lower()
    if choice not in ('model1', 'model2'):
        return None
    base = Path(os.environ.get('TRUGVOX_MODELS_DIR') or Path.home() / '.trugvox' / 'models')
    if choice == 'model1':
        data_dir = Path(os.environ['TRUGVOX_ISSUE_TAXONOMY']).parent
        return Model1Engine(base / 'model1', data_dir, taxonomy, os.environ.get('TRUGVOX_MODEL1_CODE_SHA256'))
    return Model2Engine(base / 'model2', taxonomy, os.environ.get('TRUGVOX_MODEL2_CODE_SHA256'),
                        os.environ.get('TRUGVOX_MODEL2_SHA256'))
