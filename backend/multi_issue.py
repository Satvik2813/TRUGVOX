"""One feedback can describe several problems ("potatoes rotten, AC not working, security rude").

The main prediction stays the single official answer for the record. Other distinct problems become additional
issues: each has an official category, a verbatim evidence span and its own owner department, so every department
that owns one of the problems receives the complaint in its own queue with its own follow-up.
"""
import re

SEVERITIES = ('low', 'medium', 'high', 'critical')
MAX_EXTRA = 5
_SPLIT = re.compile(r'[,;.!?\n।]+|\s+(?:and|but|also|plus)\s+', re.I)


def clauses(text):
    """Verbatim (start, end) spans of the clauses of a feedback text, each with at least two words."""
    spans, start = [], 0
    for match in [*_SPLIT.finditer(text), None]:
        end = match.start() if match else len(text)
        piece = text[start:end]
        stripped = piece.strip()
        if len(stripped.split()) >= 2:
            offset = start + piece.index(stripped)
            spans.append((offset, offset + len(stripped)))
        if match:
            start = match.end()
    return spans


def keep_extras(primary_issue, candidates):
    """Distinct, routable additional issues: not the main issue, an operational category, actionable; worst first."""
    best = {}
    for item in candidates:
        issue = item['issue_type_id']
        if issue == primary_issue or not item.get('owner_department') or not item.get('actionable'):
            continue
        if issue not in best or SEVERITIES.index(item['severity']) > SEVERITIES.index(best[issue]['severity']):
            best[issue] = item
    ranked = sorted(best.values(), key=lambda item: (-SEVERITIES.index(item['severity']), item['evidence']['start']))
    return ranked[:MAX_EXTRA]
