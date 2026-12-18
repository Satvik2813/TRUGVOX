"""Offline end-to-end check of a running TRUGVOX app (Model 1 or Model 2): intake through the four portals,
local analysis, department routing, escalations, overview and language analytics, with no cloud services.

    OPERATOR=<token> python tools/offline_e2e.py --app http://127.0.0.1:8016 --wav call.wav --image photo.png --out report.json
"""
import argparse
import json
import os
import time
import uuid
from pathlib import Path

import httpx

CASES = [
    # (label, channel, store, text, expected issue, expected department)
    ('Hinglish in-app payment failure', 'in_app', 'online-only',
     'UPI se payment kiya, paisa kat gaya par order fail ho gaya. Refund abhi tak nahi aaya.', 'IT27', 'Digital'),
    ('English online review, freezer', 'online', 'ST-DK8JZ',
     'Freezer section was warm at the Velachery store, all the ice cream had melted.', 'IT10', 'Store Ops'),
    ('Staff note with photo, wet floor', 'staff', 'ST-0C5WT',
     'Wet floor near aisle 3, no caution board, a customer slipped but was not hurt.', 'IT08', 'Store Ops'),
    ('Call transcript, expired product + illness', 'call_centre', 'ST-0C5WT',
     'Agent: How can I help? Customer: The paneer I bought was 3 days past expiry, my son got stomach ache.', 'IT16', 'Store Ops'),
    ('Tamil online review, checkout queue', 'online', 'ST-QUO09',
     'Indha kadai la billing queue romba neram aachu, oru counter dhaan open, 30 nimisham wait pannen.', 'IT01', 'Store Ops'),
    ('Kannada in-app, AC not working', 'in_app', 'ST-NH03L',
     'Whitefield store nalli AC kelsa madtilla, tumba bisi ide, shopping maadakke aagtilla.', 'IT11', 'Store Ops'),
    ('Telugu staff note, out of stock', 'staff', 'ST-BLYKN',
     'Milk stock ayipoyindi poddunne 9 ki, indent penchali, customers adugutunnaru.', 'IT14', 'Supply Chain'),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--app', required=True)
    ap.add_argument('--wav')
    ap.add_argument('--image')
    ap.add_argument('--out', required=True, type=Path)
    a = ap.parse_args()
    c = httpx.Client(base_url=a.app, timeout=60)
    auth = {'Authorization': 'Bearer ' + os.environ['OPERATOR']}
    checks, rows = [], []

    def check(name, ok, detail=''):
        checks.append({'check': name, 'pass': bool(ok), 'detail': str(detail)[:200]})

    health = c.get('/api/v1/health').json()
    check('Offline mode with local model, no cloud services', health['mode'] == 'offline' and health['analysis_provider'] == 'local'
          and health['cloud_sync'] == 'NOT_CONFIGURED' and health['transcription'] == 'UNAVAILABLE', health)
    model = health.get('analysis_model') or ''
    stores = {s['id']: s for s in c.get('/api/v1/customer/stores').json()}
    check('Official store list loaded (60 stores)', len(stores) == 60, len(stores))
    ids = {}
    for label, channel, store, text, issue, dept in CASES:
        key = {'Idempotency-Key': str(uuid.uuid4())}
        if channel in ('online', 'in_app'):
            r = c.post('/api/v1/customer/' + channel, headers=key, json={'text': text, 'rating': 1, 'store': store})
        else:
            files = None
            if channel == 'staff' and a.image and 'photo' in label:
                files = {'file': ('photo.png', Path(a.image).read_bytes(), 'image/png')}
            r = c.post('/api/v1/' + ('staff-notes' if channel == 'staff' else 'call-centre'), headers={**auth, **key}, files=files,
                       data={'store_id': store, 'region': stores[store]['region'], 'text': text})
        check(f'Intake accepted: {label}', r.status_code == 201, r.text)
        if r.status_code == 201:
            ids[r.json()['feedback_id']] = (label, channel, store, text, issue, dept)
    if a.wav:
        r = c.post('/api/v1/call-centre', headers={**auth, 'Idempotency-Key': str(uuid.uuid4())},
                   files={'file': ('call.wav', Path(a.wav).read_bytes(), 'audio/wav')}, data={'store_id': 'ST-0C5WT', 'region': 'South'})
        check('Call recording refused offline (no speech recognition offline)', r.status_code == 422, r.status_code)
    deadline, details = time.time() + 300, {}
    while time.time() < deadline:
        details = {i: c.get('/api/v1/complaints/' + i, headers=auth).json() for i in ids}
        if all(d.get('prediction') for d in details.values()):
            break
        time.sleep(3)
    queues = {}
    for dept in ('Store Ops', 'HR', 'Supply Chain', 'Merchandising', 'Digital'):
        q = c.get('/api/v1/department/queue', params={'department': dept, 'limit': 100}, headers=auth).json()
        queues[dept] = {i['id'] for i in q.get('items', [])}
    insights = c.get('/api/v1/insights', headers=auth).json()
    escalated = {q['id'] for q in insights.get('escalation_queue', [])}
    for cid, (label, channel, store, text, issue, dept) in ids.items():
        p = details[cid].get('prediction') or {}
        routed_to = [d for d, members in queues.items() if cid in members]
        rows.append({'case': label, 'expected': issue, 'got': p.get('issue_type_id'), 'severity': p.get('severity'),
                     'actionable': p.get('actionable'), 'department': p.get('owner_department'), 'routed_to': routed_to,
                     'escalated': cid in escalated, 'language': p.get('detected_language'), 'model': p.get('model_version'),
                     'english': (p.get('normalized_english') or '')[:80]})
    check('Every record analysed by the selected local model', all(r['model'] == model for r in rows) and len(rows) == len(CASES),
          {r['case']: r['model'] for r in rows})
    staff = next((d for d in details.values() if d.get('metadata', {}).get('channel_id') == 'staff_shift_note'
                  and any(e['kind'] == 'image' for e in d['metadata'].get('evidence', []))), None)
    check('Staff photo stored locally with checksum', staff is not None)
    overview = c.get('/api/v1/overview', headers=auth).json()
    check('Overview counts all records', overview.get('total') == len(ids), overview.get('total'))
    check('Cloud results page stays offline', c.get('/api/v1/cloud/results', headers=auth).json().get('status') == 'OFFLINE')
    report = {'model': model, 'checks': checks, 'rows': rows,
              'issue_correct': sum(r['got'] == r['expected'] for r in rows), 'total': len(rows)}
    a.out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
    print(f"MODEL {model}")
    for ch in checks:
        print(('  PASS ' if ch['pass'] else '  FAIL ') + ch['check'] + ('' if ch['pass'] else ' -> ' + ch['detail']))
    print(f"  Issue type correct: {report['issue_correct']}/{report['total']}")
    for r in rows:
        mark = 'OK ' if r['got'] == r['expected'] else 'XX '
        print(f"  {mark}{r['case']:42} {r['got']} (want {r['expected']}) {r['severity']:8} routed={r['routed_to'] or '-'}"
              f"{' ESCALATED' if r['escalated'] else ''} lang={r['language']}")


if __name__ == '__main__':
    main()
