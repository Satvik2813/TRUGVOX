"""Simulate two weeks of real use of the four feedback channels in online mode.

Replays labelled RT-05 records (synthetic organizer data) from two consecutive weeks through the
real portals of a running online-mode TRUGVOX app, then restores each record's original receipt
time in that throwaway workspace (test harness only, so weekly views reflect two weeks of use),
waits for live Kimi analysis, and reports accuracy against the public labels plus what the
dashboard shows: routing, escalations, department queues and weekly top-five issues per region.

Run only against a throwaway workspace: it rewrites receipt times in its SQLite database.
"""
import argparse
import csv
import json
import os
import random
import sqlite3
import time
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

IST = timezone(timedelta(hours=5, minutes=30))
PORTAL = {'online_review': 'online', 'in_app': 'in_app', 'staff_shift_note': 'staff', 'call_centre_ticket': 'call_centre'}


def pick(data, start, per_channel, seed):
    feedback = {r['feedback_id']: r for r in csv.DictReader(open(data / 'feedback.csv', encoding='utf-8-sig'))}
    stores = {r['store_id']: r for r in csv.DictReader(open(data / 'store_master.csv', encoding='utf-8-sig'))}
    end = start + timedelta(days=14)
    pools = defaultdict(list)
    for label in csv.DictReader(open(data / 'feedback_labels_train.csv', encoding='utf-8-sig')):
        row = feedback[label['feedback_id']]
        when = datetime.fromisoformat(row['created_at']).date()
        if not start <= when < end:
            continue
        customer = row['channel'] in ('online_review', 'in_app')
        if customer and not row['rating']:
            continue  # the customer portals require a rating for new submissions
        if not customer and row['store_id'] not in stores:
            continue  # internal portals require a store and region
        pools[row['channel']].append((row, label))
    rng = random.Random(seed)
    chosen = []
    for channel in PORTAL:
        rows = pools[channel]
        chosen += rng.sample(rows, min(per_channel, len(rows)))
    return chosen, stores


def submit(client, token, row, stores):
    key = {'Idempotency-Key': 'sim-' + row['feedback_id']}
    auth = {'Authorization': 'Bearer ' + token}
    channel = PORTAL[row['channel']]
    if channel in ('online', 'in_app'):
        store = row['store_id'] if row['store_id'] in stores else 'unknown'
        r = client.post('/api/v1/customer/' + channel, headers=key,
                        json={'text': row['text'], 'rating': int(row['rating']), 'store': store})
    else:
        store = stores[row['store_id']]
        r = client.post('/api/v1/' + ('staff-notes' if channel == 'staff' else 'call-centre'), headers={**auth, **key},
                        data={'store_id': row['store_id'], 'region': store['region'], 'text': row['text']})
    r.raise_for_status()
    return r.json()['feedback_id']


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--app', required=True)
    p.add_argument('--data', required=True, type=Path, help='organizer data folder')
    p.add_argument('--db', required=True, type=Path, help='throwaway workspace trugvox.db')
    p.add_argument('--start', required=True, type=date.fromisoformat, help='Monday of the first week')
    p.add_argument('--per-channel', type=int, default=15)
    p.add_argument('--timeout', type=int, default=5400)
    p.add_argument('--out', required=True, type=Path)
    a = p.parse_args()
    token = os.environ['OPERATOR']
    client = httpx.Client(base_url=a.app, timeout=60)
    chosen, stores = pick(a.data, a.start, a.per_channel, 26)
    ids = {}
    for row, label in chosen:
        ids[submit(client, token, row, stores)] = (row, label)
    with sqlite3.connect(a.db) as c:
        for cid, (row, _) in ids.items():
            original = datetime.fromisoformat(row['created_at']).replace(tzinfo=IST).timestamp()
            c.execute('UPDATE complaints SET created=? WHERE id=?', (original, cid))
    print(f'Submitted {len(ids)} records through the four portals; waiting for Kimi analysis…', flush=True)
    auth = {'Authorization': 'Bearer ' + token}
    deadline, details = time.time() + a.timeout, {}
    while time.time() < deadline:
        for cid in ids:
            if cid not in details or not details[cid].get('prediction'):
                details[cid] = client.get('/api/v1/complaints/' + cid, headers=auth).json()
        done = sum(bool(d.get('prediction')) for d in details.values())
        print(f'  analysed {done}/{len(ids)}', flush=True)
        if done == len(ids):
            break
        time.sleep(30)
    rows = []
    for cid, (row, label) in ids.items():
        pred = details[cid].get('prediction') or {}
        rows.append({'feedback_id': row['feedback_id'], 'channel': row['channel'], 'created_at': row['created_at'],
                     'store_id': row['store_id'] or None, 'text': row['text'][:160],
                     'truth': {k: label[k] for k in ('issue_type_id', 'severity', 'actionable')},
                     'pred': {k: pred.get(k) for k in ('issue_type_id', 'severity', 'actionable', 'owner_department', 'detected_language')}
                     if pred else None})
    scored = [r for r in rows if r['pred']]

    def f1(pairs, positive):
        tp = sum(t == positive and q == positive for t, q in pairs)
        fp = sum(t != positive and q == positive for t, q in pairs)
        fn = sum(t == positive and q != positive for t, q in pairs)
        return 2 * tp / (2 * tp + fp + fn) if tp else 0.0

    issues = [(r['truth']['issue_type_id'], r['pred']['issue_type_id']) for r in scored]
    sev = [(r['truth']['severity'], r['pred']['severity']) for r in scored]
    act = [(r['truth']['actionable'], '1' if r['pred']['actionable'] else '0') for r in scored]
    classes = sorted({t for t, _ in issues})
    macro = sum(f1(issues, k) for k in classes) / max(1, len(classes))
    counts = Counter(t for t, _ in sev)
    weighted = sum(f1(sev, s) * n for s, n in counts.items()) / max(1, len(sev))
    per_channel = {}
    for ch in PORTAL:
        sub = [r for r in scored if r['channel'] == ch]
        per_channel[ch] = {'records': len([r for r in rows if r['channel'] == ch]), 'analysed': len(sub),
                           'issue_correct': sum(r['truth']['issue_type_id'] == r['pred']['issue_type_id'] for r in sub),
                           'severity_correct': sum(r['truth']['severity'] == r['pred']['severity'] for r in sub),
                           'actionable_correct': sum(r['truth']['actionable'] == ('1' if r['pred']['actionable'] else '0') for r in sub)}
    insights = client.get('/api/v1/insights', headers=auth).json()
    overview = client.get('/api/v1/overview', headers=auth).json()
    queues = {}
    for dept in ('Store Ops', 'HR', 'Supply Chain', 'Merchandising', 'Digital'):
        q = client.get('/api/v1/department/queue', params={'department': dept, 'limit': 100}, headers=auth).json()
        queues[dept] = q.get('total')
    report = {
        'weeks': [a.start.isoformat(), (a.start + timedelta(days=7)).isoformat()],
        'records': len(rows), 'analysed': len(scored),
        'accuracy': {'issue': round(sum(t == q for t, q in issues) / max(1, len(issues)), 3),
                     'severity': round(sum(t == q for t, q in sev) / max(1, len(sev)), 3),
                     'actionable': round(sum(t == q for t, q in act) / max(1, len(act)), 3),
                     'issue_macro_f1': round(macro, 3), 'severity_weighted_f1': round(weighted, 3),
                     'actionable_f1': round(f1(act, '1'), 3),
                     'classification_score': round(0.5 * macro + 0.25 * weighted + 0.25 * f1(act, '1'), 3)},
        'per_channel': per_channel,
        'dashboard': {'total': overview.get('total'), 'channels': overview.get('channels'),
                      'classified': insights.get('classified'), 'escalation': insights.get('escalation'),
                      'weekly_volume': insights.get('trend'), 'regional_top_five': insights.get('regional_top_five'),
                      'languages_detected': insights.get('languages', {}).get('detected'),
                      'department_queues': queues},
        'rows': rows,
        'note': 'Synthetic RT-05 records replayed through live portals; receipt times restored in a throwaway workspace.',
    }
    a.out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('weeks', 'records', 'analysed', 'accuracy', 'per_channel')}, indent=1))


if __name__ == '__main__':
    main()
