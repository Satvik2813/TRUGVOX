"""RT-05 CPU-only detector and reproducible submission generator."""
from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.emerging import BASELINE_WEEKS, detect
from backend.intelligence import Evidence, Prediction

PREDICTION_FIELDS = ('feedback_id', 'issue_type_id', 'severity', 'actionable')
FLAG_FIELDS = ('as_of_week_start', 'store_id', 'issue_type_id', 'confidence', 'evidence_feedback_ids')
SEVERITIES = ('low', 'medium', 'high', 'critical')
WEEK = timedelta(days=7)
REGIONS = {'North', 'South', 'East', 'West', 'Central'}
ONLINE_ISSUES = {f'IT{number}' for number in range(23, 30)}
WORD = re.compile(r"[^\W_]+", re.UNICODE)


def read_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as source:
        return list(csv.DictReader(source))


def save_rows(path, columns, rows):
    with path.open('w', encoding='utf-8', newline='') as output:
        writer = csv.DictWriter(output, columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)


def features(row):
    words = WORD.findall(row['text'].casefold())
    channel = '@channel:' + row['channel']
    return set(words) | {left + '~' + right for left, right in zip(words, words[1:])} | {channel}


class Classifier:
    """Fit three sparse multinomial classifiers from available public labels."""

    def __init__(self, labeled_items, target):
        examples = Counter()
        by_feature = defaultdict(Counter)
        totals = Counter()
        for tokens, labels in labeled_items:
            category = labels[target]
            examples[category] += 1
            totals[category] += len(tokens)
            for token in tokens:
                by_feature[token][category] += 1
        if not examples:
            raise ValueError('No public training labels available at this cutoff')
        width = max(1, len(by_feature))
        self.classes = sorted(examples)
        self.priors = {label: math.log(examples[label]) for label in self.classes}
        self.denominators = {label: math.log(totals[label] + width) for label in self.classes}
        self.weights = {token: [(label, math.log1p(count)) for label, count in counts.items()]
                        for token, counts in by_feature.items()}

    def predict(self, tokens):
        weights = [self.weights[token] for token in sorted(tokens) if token in self.weights]
        scores = {label: self.priors[label] - len(weights) * self.denominators[label] for label in self.classes}
        for entries in weights:
            for label, weight in entries:
                scores[label] += weight
        return max(self.classes, key=scores.__getitem__)


def monday(day):
    return day - timedelta(days=day.weekday())


class Competition:
    def __init__(self, feedback):
        directory = feedback.parent
        self.rows = read_rows(feedback)
        self.labels = {row['feedback_id']: row for row in read_rows(directory / 'feedback_labels_train.csv')}
        self.taxonomy = {row['issue_type_id']: row for row in read_rows(directory / 'issue_taxonomy.csv')}
        self.stores = {row['store_id']: row for row in read_rows(directory / 'store_master.csv')}
        if any(row['region'] not in REGIONS for row in self.stores.values()):
            raise ValueError('Invalid region in the RT-05 store directory')
        self.weeks = {date.fromisoformat(row['week_start']) for row in read_rows(directory / 'week_calendar.csv')}
        patterns = defaultdict(set)
        for store in self.stores.values():
            locality = re.sub(r'^Saffron (Hyper|Market|Express)\s+', '', store['store_name'], flags=re.I)
            patterns[locality.casefold()].add(store['store_id'])
        self.localities = [(re.compile(r'(?<!\w)' + re.escape(locality) + r'(?!\w)'), ids)
                           for locality, ids in patterns.items() if locality]
        self.by_week = defaultdict(list)
        seen = set()
        for row in self.rows:
            feedback_id = row['feedback_id']
            received = datetime.fromisoformat(row['created_at'])
            if received.tzinfo is not None or feedback_id in seen or not row['text'].strip():
                raise ValueError('Expected unique original feedback with nonempty text and naive IST timestamps')
            seen.add(feedback_id)
            self.by_week[monday(received.date())].append(row)

    def resolve_store(self, row):
        if row['store_id']:
            return row['store_id'] if row['store_id'] in self.stores else None
        mentions = set()
        text = row['text'].casefold()
        for pattern, ids in self.localities:
            if pattern.search(text):
                mentions.update(ids)
        return next(iter(mentions)) if len(mentions) == 1 else None

    def classify_week(self, week):
        if week not in self.weeks:
            raise ValueError('Requested week is outside the organizer calendar')
        training = [(features(row), self.labels[row['feedback_id']]) for period, rows in self.by_week.items()
                    if period <= week for row in rows if row['feedback_id'] in self.labels]
        models = {target: Classifier(training, target) for target in PREDICTION_FIELDS[1:]}
        output = []
        for row in self.by_week[week]:
            tokens = features(row)
            issue, severity, actionable = (models[target].predict(tokens) for target in PREDICTION_FIELDS[1:])
            taxonomy = self.taxonomy[issue]
            store = self.resolve_store(row)
            floor = taxonomy['policy_severity_floor']
            severity = max(severity, floor, key=SEVERITIES.index)
            online_issue = issue in ONLINE_ISSUES
            actionable = int(actionable == '1' and taxonomy['is_actionable_category'] == '1' and bool(store or online_issue))
            output.append({**row, 'issue_type_id':issue, 'severity':severity, 'actionable':actionable,
                           'resolved_store_id':store, 'owner_department':taxonomy['owner_function']})
        return output

    def flags(self, week, classified):
        records = []
        footfall = {}
        for period in sorted(self.weeks):
            if not week - BASELINE_WEEKS * WEEK <= period <= week:
                continue
            for row in classified[period]:
                store = self.stores.get(row['resolved_store_id'])
                if store is None:
                    continue
                # The organizer supplies naive IST. Map its wall clock to the detector's UTC calendar.
                timestamp = datetime.fromisoformat(row['created_at']).replace(tzinfo=timezone.utc).timestamp()
                location = (store['region'], store['store_id'])
                if store.get('avg_weekly_footfall'):
                    footfall[location, period] = int(store['avg_weekly_footfall'])
                quote = row['text'][:160]
                prediction = Prediction(issue_type_id=row['issue_type_id'], severity=row['severity'],
                                        actionable=bool(row['actionable']), confidence=0.5,
                                        model_version='rt05-public-text-baseline',
                                        evidence=[Evidence(start=0, end=len(quote), quote=quote)])
                prediction.validate_against(row['text'], self.taxonomy)
                records.append(dict(id=row['feedback_id'], created=timestamp, region=location[0], store_id=location[1],
                                    prediction=prediction))
        return [dict(as_of_week_start=week.isoformat(), store_id=flag['store_id'], issue_type_id=flag['issue_type_id'],
                     confidence=round(1 - flag['p_value'], 6),
                     evidence_feedback_ids=';'.join(row['complaint_id'] for row in flag['evidence']))
                for flag in detect(week, records, footfall, actionable_only=True)['flags']]

    def briefs(self, classified, directory):
        directory.mkdir(exist_ok=True)
        regions = sorted({store['region'] for store in self.stores.values()})
        previous = defaultdict(Counter)
        for week, feedback in sorted(classified.items()):
            grouped = defaultdict(list)
            for item in feedback:
                store = self.stores.get(item['resolved_store_id'])
                if store and item['actionable']:
                    grouped[store['region']].append(item)
            for region in regions:
                items = grouped[region]
                counts = Counter(row['issue_type_id'] for row in items)
                lines = []
                for issue, count in counts.most_common(5):
                    supporting = [row for row in items if row['issue_type_id'] == issue]
                    stores = ', '.join(sorted({self.stores[row['resolved_store_id']]['store_name'] for row in supporting}))
                    delta = count - previous[region][issue]
                    direction = ('↑' if delta > 0 else '↓' if delta < 0 else '→')
                    lines.append(f"<li><strong>{escape(self.taxonomy[issue]['issue_type'])}</strong> · {count} · {direction} · "
                                 f"{escape(supporting[0]['owner_department'])}<br>{escape(stores)}"
                                 f"<blockquote>{escape(supporting[0]['text'][:200])}</blockquote></li>")
                previous[region] = counts
                body = ''.join(lines) or '<li>No actionable classified feedback with a resolved store.</li>'
                (directory / f'{week}-{region}.html').write_text(
                    '<!doctype html><meta charset="utf-8"><title>RT-05 regional brief</title>'
                    '<style>body{font:11pt system-ui;max-width:47rem;margin:2rem auto}li{margin-bottom:1em}'
                    'blockquote{margin:.4em 0;color:#34435a} @media print{body{margin:0}li{break-inside:avoid}}</style>'
                    f'<h1>{escape(region)} weekly brief</h1><p>Week of {week} (IST) · {len(items)} actionable classifications</p>'
                    '<p>Public-label baseline · feedback is unverified · trends compare with the previous week.</p>'
                    f'<ol>{body}</ol>', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--feedback', required=True, type=Path)
    parser.add_argument('--as-of', type=date.fromisoformat)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    run = Competition(args.feedback)
    if args.as_of:
        week = monday(args.as_of)
        available = {period: run.classify_week(period) for period in sorted(run.weeks)
                     if week - BASELINE_WEEKS * WEEK <= period <= week}
        save_rows(args.out, FLAG_FIELDS, run.flags(week, available))
        return
    args.out.mkdir(parents=True, exist_ok=True)
    classified = {week: run.classify_week(week) for week in sorted(run.weeks)}
    records = [row for rows in classified.values() for row in rows]
    if len(records) != len(run.rows):
        raise ValueError('Organizer calendar does not cover all feedback rows')
    save_rows(args.out / 'R5_predictions.csv', PREDICTION_FIELDS, records)
    flags = [flag for week in sorted(run.weeks) for flag in run.flags(week, classified)]
    save_rows(args.out / 'R5_emerging_flags.csv', FLAG_FIELDS, flags)
    (args.out / 'detector_cmd.txt').write_text(
        'python FULL_CODE/detect.py --feedback {feedback} --as-of {asof} --out {out}\n', encoding='utf-8')
    run.briefs(classified, args.out / 'briefs')


if __name__ == '__main__':
    main()
