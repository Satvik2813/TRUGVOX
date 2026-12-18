"""Run Model 1's own official detector and regional brief from the dashboard (offline Model 1 mode only).

Both commands are Model 1's pinned code, run unchanged as a subprocess with no network access. The code
tree is checked against its pinned SHA-256 before every run, as the analysis engine does.
"""
import csv
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from datetime import date
from pathlib import Path

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from backend.external_models import _verify, tree_sha256

WEEK = re.compile(r'\d{4}-\d{2}-\d{2}')
REGIONS = ('North', 'West', 'South', 'East', 'Central')
_lock = threading.Lock()
_texts = {}


class Week(BaseModel):
    as_of: str


def _setup(mode):
    if mode != 'offline' or os.environ.get('TRUGVOX_OFFLINE_MODEL', '').strip().lower() != 'model1':
        raise HTTPException(409, 'Start Offline · Model 1 to use this page')
    base = Path(os.environ.get('TRUGVOX_MODELS_DIR') or Path.home() / '.trugvox' / 'models') / 'model1'
    data = Path(os.environ['TRUGVOX_ISSUE_TAXONOMY']).parent
    try:
        _verify(tree_sha256(base / 'FULL_CODE'), os.environ.get('TRUGVOX_MODEL1_CODE_SHA256'), 'Model 1 code')
    except ValueError as error:
        raise HTTPException(503, str(error))
    return base, data


def _week(data, value):
    if not WEEK.fullmatch(value or ''):
        raise HTTPException(422, 'Week must be YYYY-MM-DD')
    try:
        date.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, 'Week must be a real date')
    if value not in _weeks(data):
        raise HTTPException(422, 'Choose a week start from the official week calendar')
    return value


def _weeks(data):
    with open(data / 'week_calendar.csv', newline='', encoding='utf-8') as f:
        return [row['week_start'] for row in csv.DictReader(f)]


def _run(base, args):
    with _lock:
        start = time.perf_counter()
        done = subprocess.run([sys.executable, '-W', 'ignore', *args], cwd=base, capture_output=True, text=True,
                              timeout=600, env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        seconds = round(time.perf_counter() - start, 1)
    if done.returncode != 0:
        raise HTTPException(500, 'Model 1 command failed: ' + (done.stderr.strip().splitlines() or ['no output'])[-1][:300])
    return seconds


def _feedback_texts(data):
    path = data / 'feedback.csv'
    if path not in _texts:
        with open(path, newline='', encoding='utf-8') as f:
            _texts[path] = {row['feedback_id']: (row['channel'], row['created_at'], row['text']) for row in csv.DictReader(f)}
    return _texts[path]


def register_model1_demo(app, auth, mode, stores):
    names = {code: info.get('name') for code, info in (stores or {}).items()}

    @app.get('/api/v1/model1/weeks', dependencies=[Depends(auth)])
    def weeks():
        base, data = _setup(mode)
        return {'weeks': _weeks(data)}

    @app.post('/api/v1/model1/detect', dependencies=[Depends(auth)])
    def detect(body: Week):
        base, data = _setup(mode)
        as_of = _week(data, body.as_of)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'flags.csv'
            seconds = _run(base, ['FULL_CODE/detect.py', '--feedback', str(data / 'feedback.csv'),
                                  '--as-of', as_of, '--out', str(out)])
            with open(out, newline='', encoding='utf-8') as f:
                rows = list(csv.DictReader(f))
        texts = _feedback_texts(data)
        flags = []
        for row in rows:
            ids = [i for i in row['evidence_feedback_ids'].split(';') if i]
            flags.append({**row, 'store_name': names.get(row['store_id']), 'evidence_count': len(ids),
                          'evidence': [{'feedback_id': i, 'channel': texts[i][0], 'created_at': texts[i][1],
                                        'text': texts[i][2]} for i in ids[:3] if i in texts]})
        return {'as_of': as_of, 'seconds': seconds, 'command': 'python FULL_CODE/detect.py --feedback {feedback} --as-of '
                + as_of + ' --out {out}', 'flags': flags}

    @app.post('/api/v1/model1/brief', dependencies=[Depends(auth)])
    def brief(body: Week):
        base, data = _setup(mode)
        as_of = _week(data, body.as_of)
        with tempfile.TemporaryDirectory() as tmp:
            seconds = _run(base, ['FULL_CODE/brief.py', '--feedback', str(data / 'feedback.csv'),
                                  '--pred', 'submission/R5_predictions.csv', '--flags', 'submission/R5_emerging_flags.csv',
                                  '--as-of', as_of, '--outdir', tmp])
            folder = Path(tmp) / as_of
            regions = {r: (folder / (r + '.md')).read_text(encoding='utf-8') for r in REGIONS if (folder / (r + '.md')).exists()}
        return {'as_of': as_of, 'seconds': seconds, 'regions': regions}
