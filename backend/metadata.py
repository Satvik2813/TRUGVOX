"""Derived, read-only intake metadata for a stored feedback record.

Metadata is computed from the immutable original payload, receipt time, stored evidence
checksums and the organizer store master. It is never written back into the original record,
so idempotent replays and evidence integrity are unaffected.
"""
import json
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone

from backend.language import estimate
from backend.portals import CHANNELS, IST

SCHEMA_VERSION = 1
_STORE_FIELDS = ('name', 'city', 'state', 'region', 'format', 'size_sqft', 'avg_weekly_footfall', 'opened_date')


def _scripts(text):
    """Unicode script of letters in the text. This is not a language detection."""
    counts = Counter()
    for char in text:
        if char.isalpha():
            try:
                counts[unicodedata.name(char).split(' ')[0].title()] += 1
            except ValueError:
                counts['Unknown'] += 1
    total = sum(counts.values())
    return [{'script': name, 'share': round(n / total, 3)} for name, n in counts.most_common(3)] if total else []


def describe(row, stores, mode, image=None, transcript=None, analyzed=False):
    payload = row['payload'] if isinstance(row['payload'], dict) else json.loads(row['payload'])
    created_ist = datetime.fromtimestamp(row['created'], IST)
    week_start = (created_ist - timedelta(days=created_ist.weekday())).date()
    text = payload.get('text') or ''
    store_id = payload.get('store_id')
    store = stores.get(store_id) if store_id else None
    selection = payload.get('store_selection') or ('identified' if store_id else 'unrecorded')
    evidence = []
    if row['checksum']:
        evidence.append({'kind': 'audio', 'format': 'wav', 'sha256': row['checksum']})
    if image is not None:
        evidence.append({'kind': 'image', 'mime': image['mime'], 'sha256': image['sha256']})
    return {
        'schema_version': SCHEMA_VERSION,
        'feedback_id': row['id'],
        'channel_id': CHANNELS.get(payload.get('channel'), payload.get('channel')),
        'created_at_ist': created_ist.isoformat(),
        'created_at_utc': datetime.fromtimestamp(row['created'], timezone.utc).isoformat(),
        'week_start_ist': week_start.isoformat(),
        'day_of_week': created_ist.strftime('%A'),
        'hour_ist': created_ist.hour,
        'execution_mode': mode,
        'intake_source': payload.get('intake_source', 'operator'),
        'record_version': row['version'],
        'processing_status': 'HUMAN_REVIEWED' if row['review'] else 'ANALYZED' if analyzed else row['status'],
        'store': {'store_id': store_id, 'selection': selection,
                  **({k: store[k] for k in _STORE_FIELDS if k in store} if store else {}),
                  'in_store_master': bool(store)},
        'reporting_region': payload.get('region') or None,
        'rating': payload.get('rating'),
        'declared_language': payload.get('language'),
        'estimated_language': dict(zip(('variety', 'confidence'), estimate(text))),
        'text': {'characters': len(text), 'words': len(text.split()), 'scripts': _scripts(text),
                 'source': 'transcript' if payload.get('analysis_source') == 'transcript' else 'original'},
        'transcript_available': transcript is not None,
        'restricted_hr': bool(payload.get('sensitive_hr')),
        'evidence': evidence,
        'note': 'Derived from the original record; customer feedback is unverified.',
    }
