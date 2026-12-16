"""Offline local operator service. Cloud and model availability are explicit."""
import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]

class Intake(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    store_id: str = Field(min_length=1, max_length=100)
    region: str = Field(min_length=1, max_length=100)
    channel: Literal['online', 'in_app', 'staff', 'call_centre']
    language: str | None = Field(default=None, max_length=100)

class Review(BaseModel):
    version: int = Field(ge=1)
    note: str = Field(min_length=1, max_length=5000)
    severity: Literal['low', 'medium', 'high', 'critical']
    actionable: bool
    department: Literal['Store Ops', 'HR', 'Supply Chain', 'Merchandising', 'Digital']

def create_app(data_dir=None, token=None):
    data = Path(data_dir or os.environ.get('TRUGVOX_DATA') or Path.home() / '.trugvox')
    data.mkdir(parents=True, exist_ok=True)
    (data / 'media').mkdir(exist_ok=True)
    secret_path = data / 'operator.token'
    if token is None:
        token = os.environ.get('TRUGVOX_TOKEN')
        if not token:
            if not secret_path.exists():
                secret_path.write_text(secrets.token_urlsafe(32), encoding='utf-8')
            token = secret_path.read_text(encoding='utf-8').strip()

    @contextmanager
    def db():
        conn = sqlite3.connect(data / 'trugvox.db', timeout=20)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    with db() as c:
        c.executescript('''
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS complaints(
          id TEXT PRIMARY KEY, idempotency TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
          status TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL,
          media TEXT, checksum TEXT, review TEXT);
        CREATE TABLE IF NOT EXISTS audit(
          id INTEGER PRIMARY KEY, complaint_id TEXT NOT NULL REFERENCES complaints(id),
          event TEXT NOT NULL, detail TEXT NOT NULL, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS outbox(
          id TEXT PRIMARY KEY, complaint_id TEXT NOT NULL REFERENCES complaints(id),
          version INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING',
          attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
          error TEXT, UNIQUE(complaint_id,version));
        ''')

    app = FastAPI(title='TRUGVOX', version='0.1.0')

    def auth(authorization: str = Header(default='')):
        if not hmac.compare_digest(authorization, 'Bearer ' + token):
            raise HTTPException(401, 'Local operator token required')

    def event(c, cid, name, detail):
        c.execute('INSERT INTO audit(complaint_id,event,detail,created) VALUES(?,?,?,?)',
                  (cid, name, json.dumps(detail), time.time()))

    def public(row):
        result = dict(row)
        result['payload'] = json.loads(result['payload'])
        result['review'] = json.loads(result['review']) if result['review'] else None
        result.pop('idempotency')
        return result

    @app.get('/')
    def index():
        return FileResponse(ROOT / 'web' / 'index.html')

    @app.get('/api/v1/health')
    def health():
        return {'status': 'ok', 'mode': 'offline', 'inference': 'UNAVAILABLE',
                'reason': 'No verified local model installed', 'cloud_sync': 'NOT_CONFIGURED'}

    @app.post('/api/v1/complaints', dependencies=[Depends(auth)], status_code=201)
    def submit(body: Intake, idempotency_key: str = Header(min_length=1, max_length=200)):
        if not body.text.strip():
            raise HTTPException(422, 'Text must contain non-whitespace characters')
        payload = body.model_dump_json()
        with db() as c:
            old = c.execute('SELECT * FROM complaints WHERE idempotency=?', (idempotency_key,)).fetchone()
            if old:
                if old['payload'] != payload:
                    raise HTTPException(409, 'Idempotency key used for different input')
                return public(old)
            cid = str(uuid.uuid4())
            c.execute('INSERT INTO complaints(id,idempotency,payload,status,created) VALUES(?,?,?,?,?)',
                      (cid, idempotency_key, payload, 'ANALYSIS_PENDING', time.time()))
            event(c, cid, 'STORED', {'inference': 'UNAVAILABLE'})
            c.execute('INSERT INTO outbox(id,complaint_id,version) VALUES(?,?,1)', (str(uuid.uuid4()), cid))
            return public(c.execute('SELECT * FROM complaints WHERE id=?', (cid,)).fetchone())

    @app.get('/api/v1/complaints', dependencies=[Depends(auth)])
    def complaints():
        with db() as c:
            return [public(r) for r in c.execute('SELECT * FROM complaints ORDER BY created DESC LIMIT 500')]

    @app.get('/api/v1/complaints/{cid}', dependencies=[Depends(auth)])
    def detail(cid: str):
        with db() as c:
            r = c.execute('SELECT * FROM complaints WHERE id=?', (cid,)).fetchone()
            if not r:
                raise HTTPException(404, 'Complaint not found')
            return {**public(r), 'history': [dict(x) for x in c.execute('SELECT * FROM audit WHERE complaint_id=? ORDER BY id', (cid,))]}

    @app.post('/api/v1/complaints/{cid}/review', dependencies=[Depends(auth)])
    def review(cid: str, body: Review):
        with db() as c:
            updated = c.execute("UPDATE complaints SET review=?, version=version+1,status='REVIEWED' WHERE id=? AND version=?",
                                (body.model_dump_json(), cid, body.version))
            if not updated.rowcount:
                raise HTTPException(409, 'Missing complaint or stale version; reload before editing')
            event(c, cid, 'HUMAN_REVIEW', body.model_dump())
            c.execute('INSERT INTO outbox(id,complaint_id,version) VALUES(?,?,?)', (str(uuid.uuid4()), cid, body.version + 1))
        return detail(cid)

    @app.post('/api/v1/complaints/{cid}/audio', dependencies=[Depends(auth)])
    async def audio(cid: str, file: UploadFile = File(...)):
        with db() as c:
            row = c.execute('SELECT * FROM complaints WHERE id=?', (cid,)).fetchone()
            if not row:
                raise HTTPException(404, 'Complaint not found')
            if row['media']:
                raise HTTPException(409, 'Original audio already preserved')
        blob = await file.read(25 * 1024 * 1024 + 1)
        if len(blob) > 25 * 1024 * 1024:
            raise HTTPException(413, 'Audio limit is 25 MiB')
        # Validate bytes rather than trusting filenames or client MIME types.
        wav = blob[:4] == b'RIFF' and blob[8:12] == b'WAVE'
        if not wav:
            raise HTTPException(415, 'Initial intake supports WAV audio only')
        path = data / 'media' / (str(uuid.uuid4()) + '.wav')
        path.write_bytes(blob)
        checksum = hashlib.sha256(blob).hexdigest()
        with db() as c:
            changed = c.execute("UPDATE complaints SET media=?, checksum=?,status='TRANSCRIPTION_PENDING',version=version+1 WHERE id=? AND media IS NULL", (path.name, checksum, cid))
            if not changed.rowcount:
                path.unlink()
                raise HTTPException(409, 'Original audio already preserved')
            event(c, cid, 'TRANSCRIPTION_PENDING', {'sha256': checksum})
            version = c.execute('SELECT version FROM complaints WHERE id=?', (cid,)).fetchone()[0]
            c.execute('INSERT INTO outbox(id,complaint_id,version) VALUES(?,?,?)', (str(uuid.uuid4()), cid, version))
        return {'status': 'TRANSCRIPTION_PENDING', 'sha256': checksum}

    @app.get('/api/v1/analytics', dependencies=[Depends(auth)])
    def analytics():
        with db() as c:
            total = c.execute('SELECT count(*) FROM complaints').fetchone()[0]
            reviewed = c.execute('SELECT count(*) FROM complaints WHERE review IS NOT NULL').fetchone()[0]
            return {'total': total, 'reviewed': reviewed, 'classified': 0, 'inference': 'UNAVAILABLE',
                    'pending_sync': c.execute("SELECT count(*) FROM outbox WHERE status='PENDING'").fetchone()[0]}

    @app.get('/api/v1/sync', dependencies=[Depends(auth)])
    def sync():
        with db() as c:
            return {'enabled': False, 'reason': 'Cloud project and runtime credentials not configured',
                    'outbox': [dict(r) for r in c.execute('SELECT * FROM outbox ORDER BY rowid DESC LIMIT 500')]}

    @app.get('/api/v1/reports/complaints.csv', dependencies=[Depends(auth)])
    def report():
        stream = io.StringIO(newline='')
        writer = csv.writer(stream)
        writer.writerow(['id', 'store', 'region', 'channel', 'original_text', 'status'])
        with db() as c:
            for row in c.execute('SELECT * FROM complaints ORDER BY created'):
                p = json.loads(row['payload'])
                values = [row['id'], p['store_id'], p['region'], p['channel'], p['text'], row['status']]
                writer.writerow(["'" + v if v.lstrip().startswith(('=', '+', '-', '@')) else v for v in values])
        return Response(stream.getvalue(), media_type='text/csv', headers={'Content-Disposition': 'attachment; filename=trugvox-complaints.csv'})

    return app

app = create_app()
