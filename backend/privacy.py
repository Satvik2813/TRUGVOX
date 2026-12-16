"""Conservative pattern redaction. Originals are never modified."""
import re

PATTERNS = [
    ('EMAIL', re.compile(r'\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b', re.I)),
    ('PHONE', re.compile(r'(?<!\w)(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\w)')),
    ('AADHAAR', re.compile(r'(?<!\d)[2-9]\d{3}[ -]\d{4}[ -]\d{4}(?!\d)')),
]

def redact(text):
    counts = {}
    for kind, pattern in PATTERNS:
        text, count = pattern.subn('[' + kind + ' REDACTED]', text)
        if count:
            counts[kind] = count
    return {'text': text, 'matches': counts,
            'limitation': 'Pattern-based assistance only; names, addresses and contextual PII require human review.'}
