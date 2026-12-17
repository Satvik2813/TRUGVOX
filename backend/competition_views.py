"""Model benchmarks, official submission package checks and the evidence centre."""
import csv
import io
import json
import os
import zipfile
from pathlib import Path

from fastapi import Depends, HTTPException, Query

from backend.access import principal

REQUIRED = ('README.md', '.gitignore', 'submission/R5_predictions.csv', 'submission/R5_emerging_flags.csv',
            'submission/detector_cmd.txt', 'FULL_CODE/detect.py')
FORBIDDEN_PARTS = ('node_modules', '.venv', '__pycache__', '.env', 'feedback.csv', 'feedback_labels_train.csv')
FORBIDDEN_SUFFIXES = ('.safetensors', '.pkl', '.joblib', '.db', '.wav', '.mp3', '.pt', '.bin')
PREDICTION_HEADER = ['feedback_id', 'issue_type_id', 'severity', 'actionable']
FLAG_HEADER = ['as_of_week_start', 'store_id', 'issue_type_id', 'confidence', 'evidence_feedback_ids']
METRICS = ('issue_type_macro_f1', 'severity_weighted_f1', 'actionable_f1', 'classification_score', 'lead_score',
           'avg_flags_per_week', 'flood_factor', 'flag_precision', 'n_flags_valid', 'n_flags_rejected', 'primary_score')


def competition_dir():
    directory = os.environ.get('TRUGVOX_COMPETITION_DIR')
    return Path(directory) if directory else None


def inspect_package(path):
    checks, names = [], []
    with zipfile.ZipFile(path) as archive:
        entries = archive.namelist()
        root = os.path.commonprefix([n.split('/')[0] + '/' for n in entries]) if entries else ''
        names = [n[len(root):] if root and all(e.startswith(root) for e in entries) and not any(r == root for r in REQUIRED) else n
                 for n in entries]
        mapping = dict(zip(names, entries))
        for required in REQUIRED:
            checks.append({'check': 'Contains ' + required, 'ok': required in mapping})
        bad = [n for n in names if any(part in n.split('/') for part in FORBIDDEN_PARTS) or n.lower().endswith(FORBIDDEN_SUFFIXES)]
        checks.append({'check': 'No organizer data, secrets, models, media or environments', 'ok': not bad, 'detail': bad[:10]})
        if 'submission/R5_predictions.csv' in mapping:
            reader = csv.reader(io.TextIOWrapper(archive.open(mapping['submission/R5_predictions.csv']), encoding='utf-8-sig'))
            header = next(reader, [])
            rows = sum(1 for _ in reader)
            checks.append({'check': 'Predictions header matches official schema', 'ok': header == PREDICTION_HEADER, 'detail': rows})
        if 'submission/R5_emerging_flags.csv' in mapping:
            reader = csv.DictReader(io.TextIOWrapper(archive.open(mapping['submission/R5_emerging_flags.csv']), encoding='utf-8-sig'))
            flags = list(reader)
            weekly = {}
            for flag in flags:
                weekly[flag['as_of_week_start']] = weekly.get(flag['as_of_week_start'], 0) + 1
            evidence_ok = all(len(set(f['evidence_feedback_ids'].replace(';', ' ').replace('|', ' ').split())) >= 2 for f in flags)
            checks.append({'check': 'Flags header matches official schema', 'ok': reader.fieldnames == FLAG_HEADER, 'detail': len(flags)})
            checks.append({'check': 'Every flag cites at least two feedback IDs', 'ok': evidence_ok})
            checks.append({'check': 'At most three flags in any week', 'ok': max(weekly.values(), default=0) <= 3,
                           'detail': round(len(flags) / max(1, len(weekly)), 2)})
        if 'submission/detector_cmd.txt' in mapping:
            command = archive.read(mapping['submission/detector_cmd.txt']).decode('utf-8').strip()
            checks.append({'check': 'Detector command uses the official placeholders',
                           'ok': all(p in command for p in ('{feedback}', '{asof}', '{out}')), 'detail': command})
    return {'file': path.name, 'bytes': path.stat().st_size, 'entries': len(names), 'checks': checks,
            'ready': all(c['ok'] for c in checks), 'tree': sorted(names)[:200]}


def register_competition_views(app, db, auth):
    def admin_only():
        if principal.get().role != 'admin':
            raise HTTPException(403, 'Administrator access required')

    @app.get('/api/v1/benchmarks', dependencies=[Depends(auth), Depends(admin_only)])
    def benchmarks():
        directory = competition_dir()
        source = directory.parent / 'benchmarks' if directory else None
        if not source or not source.is_dir():
            return {'status': 'unavailable', 'runs': []}
        runs = []
        for path in sorted(source.glob('*.json')):
            data = json.loads(path.read_text(encoding='utf-8'))
            score = data.get('score', {})
            runs.append({'id': path.stem, 'title': data.get('title'), 'source': data.get('source'), 'note': data.get('note'),
                         'primary_comparable': data.get('primary_comparable', True), 'measured_on': data.get('measured_on'),
                         'metrics': {k: score.get(k) for k in METRICS}, 'n_scored': score.get('n_scored'),
                         'precision': score.get('precision_statement')})
        return {'status': 'measured', 'runs': runs,
                'note': 'All runs use the public training labels with the official evaluator. The hidden split is unmeasured.'}

    @app.get('/api/v1/submission/manifest', dependencies=[Depends(auth), Depends(admin_only)])
    def submission_manifest():
        directory = competition_dir()
        package = directory / 'TRUGVOX_R5.zip' if directory else None
        if not package or not package.is_file():
            return {'status': 'unavailable'}
        try:
            return {'status': 'available', **inspect_package(package)}
        except zipfile.BadZipFile:
            raise HTTPException(422, 'Submission package is not a valid ZIP') from None

    @app.get('/api/v1/evidence-centre', dependencies=[Depends(auth)])
    def evidence_centre(kind: str = Query(default='', pattern='^(|image|audio|transcript|quote)$'), limit: int = Query(default=200, ge=1, le=500)):
        with db() as c:
            rows = c.execute("""
                SELECT v.id, v.payload, v.created, v.status, v.checksum,
                       i.mime AS image_mime, i.sha256 AS image_sha256,
                       t.result AS transcript,
                       (SELECT result FROM local_predictions p WHERE p.complaint_id=v.id ORDER BY created DESC LIMIT 1) AS prediction
                FROM visible_complaints v
                LEFT JOIN staff_images i ON i.complaint_id=v.id
                LEFT JOIN transcripts t ON t.complaint_id=v.id
                WHERE v.checksum IS NOT NULL OR i.complaint_id IS NOT NULL OR t.complaint_id IS NOT NULL
                   OR EXISTS(SELECT 1 FROM local_predictions p WHERE p.complaint_id=v.id)
                ORDER BY v.created DESC LIMIT ?""", (limit * 4,)).fetchall()
        items = []
        for r in rows:
            payload = json.loads(r['payload'])
            prediction = json.loads(r['prediction']) if r['prediction'] else None
            transcript = json.loads(r['transcript']) if r['transcript'] else None
            item = {'id': r['id'], 'created': r['created'], 'status': r['status'], 'channel': payload.get('channel'),
                    'store_id': payload.get('store_id'), 'region': payload.get('region'),
                    'image': {'mime': r['image_mime'], 'sha256': r['image_sha256']} if r['image_mime'] else None,
                    'audio_sha256': r['checksum'],
                    'transcript': transcript.get('text', '')[:300] if transcript else None,
                    'quote': prediction['evidence'][0]['quote'] if prediction and prediction.get('evidence') else None,
                    'issue_type_id': prediction.get('issue_type_id') if prediction else None,
                    'severity': prediction.get('severity') if prediction else None}
            if kind == 'image' and not item['image'] or kind == 'audio' and not item['audio_sha256'] \
                    or kind == 'transcript' and not item['transcript'] or kind == 'quote' and not item['quote']:
                continue
            items.append(item)
        return {'items': items[:limit]}
