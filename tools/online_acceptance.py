"""Live online-mode acceptance checks for TRUGVOX against the RT-05 brief.

Part A (--app URL): product test cases against a running online-mode app (portals, validation,
  scoped access, idempotency, call audio, worker analysis). Needs OPERATOR, STAFF and AGENT tokens
  in the environment and optionally CALL_WAV / STAFF_IMAGE paths.
Part B (--labels DIR --per-type N): live NVIDIA Kimi analysis of official labelled records
  (synthetic RT-05 data), scored against the public labels with the RT-05 classification formula.
Writes a JSON report; prints a summary. Never prints secrets.
"""
import argparse
import concurrent.futures
import csv
import json
import os
import random
import sys
import time
import uuid
from collections import defaultdict
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def part_a(base):
    results = []
    op = {'Authorization': 'Bearer ' + os.environ['OPERATOR']}
    staff = {'Authorization': 'Bearer ' + os.environ['STAFF']}
    agent = {'Authorization': 'Bearer ' + os.environ['AGENT']}
    c = httpx.Client(base_url=base, timeout=60)

    def check(name, ok, detail=''):
        results.append({'case': name, 'pass': bool(ok), 'detail': str(detail)[:200]})

    def key():
        return {'Idempotency-Key': str(uuid.uuid4())}

    h = c.get('/api/v1/health').json()
    check('Health reports online mode with Kimi and Groq', h['mode'] == 'online' and h['analysis_provider'] == 'nvidia'
          and h['transcription'] == 'GROQ_CONFIGURED', h)
    stores = c.get('/api/v1/customer/stores').json()
    check('Store dropdown lists the 60 official stores', len(stores) == 60, len(stores))
    good = {'text': 'TEST: Billing queue took 30 minutes, only one counter open.', 'rating': 2, 'store': stores[0]['id']}
    for name, body, want in [
        ('Online review without rating is rejected', {k: v for k, v in good.items() if k != 'rating'}, 422),
        ('Online review rating outside 1-5 is rejected', {**good, 'rating': 6}, 422),
        ('Online review without store selection is rejected', {k: v for k, v in good.items() if k != 'store'}, 422),
        ('Online review with an invented store is rejected', {**good, 'store': 'ST-FAKE1'}, 422),
        ('Online review with empty text is rejected', {**good, 'text': ''}, 422),
    ]:
        r = c.post('/api/v1/customer/online', json=body, headers=key())
        check(name, r.status_code == want, r.status_code)
    r = c.post('/api/v1/customer/online', json={**good, 'store': 'unknown'}, headers=key())
    check('Unknown store is accepted and kept as null', r.status_code == 201 and r.json()['channel'] == 'online_review', r.text)
    r = c.post('/api/v1/customer/in_app', json={**good, 'store': 'online-only', 'text': 'TEST: UPI payment failed but money debited.'}, headers=key())
    check('In-app feedback with Online-only store is accepted', r.status_code == 201 and r.json()['channel'] == 'in_app', r.text)
    in_app_id = r.json().get('feedback_id')
    k = key()
    first = c.post('/api/v1/customer/online', json=good, headers=k).json()
    again = c.post('/api/v1/customer/online', json=good, headers=k).json()
    clash = c.post('/api/v1/customer/online', json={**good, 'rating': 3}, headers=k)
    check('Idempotent replay returns the same feedback ID', first == again, first)
    check('Reusing a key with different content is refused (409)', clash.status_code == 409, clash.status_code)
    check('Receipt time is IST', first['created_at'].endswith('+05:30'), first['created_at'])
    south = next(s for s in stores if s['region'] == 'South')
    north = next(s for s in stores if s['region'] == 'North')
    form = {'store_id': south['id'], 'region': 'South', 'text': 'TEST: Freezer 2 at 14C since night shift, dairy softening.'}
    r = c.post('/api/v1/staff-notes', data=form, headers=key())
    check('Staff Notes without login is rejected (401)', r.status_code == 401, r.status_code)
    files = {}
    if os.environ.get('STAFF_IMAGE'):
        files = {'file': ('evidence.png', Path(os.environ['STAFF_IMAGE']).read_bytes(), 'image/png')}
    r = c.post('/api/v1/staff-notes', data=form, files=files or None, headers={**staff, **key()})
    check('Staff note with image evidence is accepted for own region', r.status_code == 201
          and r.json()['channel'] == 'staff_shift_note', r.text)
    staff_id = r.json().get('feedback_id')
    r = c.post('/api/v1/staff-notes', data={**form, 'store_id': north['id'], 'region': 'North'}, headers={**staff, **key()})
    check('Staff account cannot submit for another region (403)', r.status_code == 403, r.status_code)
    r = c.post('/api/v1/call-centre', data=form, headers={**staff, **key()})
    check('Staff token cannot use the Call Centre portal (403)', r.status_code == 403, r.status_code)
    r = c.get('/api/v1/complaints', headers=staff)
    check('Staff token cannot read the dashboard (403)', r.status_code == 403, r.status_code)
    r = c.post('/api/v1/call-centre', data={'store_id': south['id'], 'region': 'South'}, headers={**agent, **key()})
    check('Call without transcript or recording is rejected (422)', r.status_code == 422, r.status_code)
    r = c.post('/api/v1/call-centre', data={'store_id': south['id'], 'region': 'South',
               'text': 'Agent: How can I help? Customer: The paneer I bought was 3 days past expiry, my son got stomach ache.'},
               headers={**agent, **key()})
    check('Call-centre transcript is accepted', r.status_code == 201 and r.json()['channel'] == 'call_centre_ticket', r.text)
    call_text_id = r.json().get('feedback_id')
    call_audio_id = None
    if os.environ.get('CALL_WAV'):
        r = c.post('/api/v1/call-centre', data={'store_id': south['id'], 'region': 'South'},
                   files={'file': ('call.wav', Path(os.environ['CALL_WAV']).read_bytes(), 'audio/wav')}, headers={**agent, **key()})
        check('Call-centre WAV recording is accepted for transcription', r.status_code == 201, r.text)
        call_audio_id = r.json().get('feedback_id')
    wanted = [i for i in (in_app_id, staff_id, call_text_id, call_audio_id) if i]
    deadline = time.time() + 900
    details = {}
    while time.time() < deadline:
        details = {i: c.get('/api/v1/complaints/' + i, headers=op).json() for i in wanted}
        if all(d.get('prediction') for d in details.values()):
            break
        time.sleep(15)
    expected = {in_app_id: 'IT27', staff_id: 'IT10', call_text_id: 'IT16', call_audio_id: 'IT10'}
    for i in wanted:
        p = details.get(i, {}).get('prediction')
        check(f'Kimi analysed {details.get(i, {}).get("metadata", {}).get("channel_id", i)} as {expected[i]}',
              p and p['provider'] == 'nvidia' and p['issue_type_id'] == expected[i],
              p and {k: p.get(k) for k in ('issue_type_id', 'severity', 'owner_department', 'actionable', 'evidence_source')})
    if call_text_id in details and details[call_text_id].get('prediction'):
        p = details[call_text_id]['prediction']
        check('Illness from expired product is escalated to critical', p['severity'] == 'critical', p['severity'])
    if call_audio_id in details:
        t = details[call_audio_id].get('transcript')
        check('Groq transcript stored separately from the original audio', bool(t and t.get('text')), t and t.get('text', '')[:80])
    m = details.get(staff_id, {}).get('metadata', {})
    check('Staff note keeps image evidence checksum in metadata', any(e['kind'] == 'image' for e in m.get('evidence', [])), m.get('evidence'))
    return results


def part_b(labels_dir, per_type, workers):
    from backend.taxonomy import read_taxonomy
    from backend.nvidia_analysis import configured_online_engine
    from backend.intelligence import Prediction
    os.environ.setdefault('TRUGVOX_ISSUE_TAXONOMY', str(Path(labels_dir) / 'issue_taxonomy.csv'))
    taxonomy = read_taxonomy()
    engine = configured_online_engine('online', taxonomy)
    if engine is None:
        raise SystemExit('Online engine not configured (TRUGVOX_ONLINE_ANALYSIS=nvidia, NVIDIA_API_KEY, NVIDIA_FREE_QUOTA_CONFIRMED=1).')
    feedback = {r['feedback_id']: r for r in csv.DictReader(open(Path(labels_dir) / 'feedback.csv', encoding='utf-8-sig'))}
    by_type = defaultdict(list)
    for row in csv.DictReader(open(Path(labels_dir) / 'feedback_labels_train.csv', encoding='utf-8-sig')):
        by_type[row['issue_type_id']].append(row)
    rng = random.Random(5)
    sample = [lab for t in sorted(by_type) for lab in rng.sample(by_type[t], min(per_type, len(by_type[t])))]

    def run(label):
        record = feedback[label['feedback_id']]
        for attempt in range(4):
            try:
                result = engine.analyze_feedback(record['text'], {'channel': record['channel']})
                try:
                    Prediction.model_validate({**result, 'provider': 'nvidia'}).validate_against(record['text'], set(taxonomy))
                    valid = True
                except ValueError:
                    valid = False
                return {'id': label['feedback_id'], 'truth': label, 'pred': result, 'valid': valid, 'channel': record['channel']}
            except Exception as error:  # provider outage: back off and retry like the worker
                last = type(error).__name__ + ': ' + str(error)[:80]
                time.sleep(20 * (attempt + 1))
        return {'id': label['feedback_id'], 'truth': label, 'error': last, 'channel': record['channel']}

    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(run, sample))
    done = [r for r in rows if 'pred' in r]

    def f1(pairs, positive):
        tp = sum(t == positive and p == positive for t, p in pairs)
        fp = sum(t != positive and p == positive for t, p in pairs)
        fn = sum(t == positive and p != positive for t, p in pairs)
        return 2 * tp / (2 * tp + fp + fn) if tp else 0.0

    issues = [(r['truth']['issue_type_id'], r['pred']['issue_type_id']) for r in done]
    sev = [(r['truth']['severity'], r['pred']['severity']) for r in done]
    act = [(r['truth']['actionable'], '1' if r['pred']['actionable'] else '0') for r in done]
    classes = sorted({t for t, _ in issues})
    macro = sum(f1(issues, c) for c in classes) / len(classes) if classes else 0
    sev_counts = defaultdict(int)
    for t, _ in sev:
        sev_counts[t] += 1
    weighted = sum(f1(sev, s) * n for s, n in sev_counts.items()) / max(1, len(sev))
    actionable = f1(act, '1')
    summary = {'sampled': len(rows), 'answered': len(done), 'errors': len(rows) - len(done),
               'evidence_valid': sum(r['valid'] for r in done),
               'issue_accuracy': round(sum(t == p for t, p in issues) / max(1, len(issues)), 3),
               'severity_accuracy': round(sum(t == p for t, p in sev) / max(1, len(sev)), 3),
               'actionable_accuracy': round(sum(t == p for t, p in act) / max(1, len(act)), 3),
               'issue_macro_f1': round(macro, 3), 'severity_weighted_f1': round(weighted, 3), 'actionable_f1': round(actionable, 3),
               'classification_score': round(0.5 * macro + 0.25 * weighted + 0.25 * actionable, 3),
               'note': 'Stratified sample of public training labels (rare types over-represented); not comparable to the hidden split.'}
    return summary, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app')
    parser.add_argument('--labels')
    parser.add_argument('--per-type', type=int, default=1)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    report = {'started': time.strftime('%Y-%m-%dT%H:%M:%S')}
    if args.app:
        report['product_cases'] = part_a(args.app)
        passed = sum(r['pass'] for r in report['product_cases'])
        print(f'Product test cases: {passed}/{len(report["product_cases"])} passed')
        for r in report['product_cases']:
            print(('  PASS ' if r['pass'] else '  FAIL ') + r['case'] + ('' if r['pass'] else ' -> ' + r['detail']))
    if args.labels:
        summary, rows = part_b(args.labels, args.per_type, args.workers)
        report['kimi_summary'], report['kimi_rows'] = summary, rows
        print('Kimi on labelled sample:', json.dumps(summary))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
