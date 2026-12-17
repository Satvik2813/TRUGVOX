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
import wave
import asyncio
from collections import defaultdict, deque
from contextlib import contextmanager, asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile, Request
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, Response, JSONResponse
from pydantic import BaseModel, Field
from backend.access import Principal, principal, scope_connection, require_intake, require_record, require_hr

ROOT = Path(__file__).resolve().parents[1]

class Intake(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    store_id: str = Field(min_length=1, max_length=100)
    region: str = Field(min_length=1, max_length=100)
    channel: Literal['online', 'in_app', 'staff', 'call_centre']
    language: str | None = Field(default=None, max_length=100)
    sensitive_hr: bool = False

class Review(BaseModel):
    version: int = Field(ge=1)
    note: str = Field(min_length=1, max_length=5000)
    severity: Literal['low', 'medium', 'high', 'critical']
    actionable: bool
    department: Literal['Store Ops', 'HR', 'Supply Chain', 'Merchandising', 'Digital']

def create_app(data_dir=None, token=None, *, intelligence_engine=None, taxonomy=None):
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
        scope_connection(conn)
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
        CREATE TABLE IF NOT EXISTS local_users(
          id TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, role TEXT NOT NULL CHECK(role IN ('admin','reviewer','viewer')),
          regions TEXT NOT NULL, stores TEXT NOT NULL, hr_access INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1);
        ''')

    app = FastAPI(title='TRUGVOX', version='0.1.0')
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', 'testserver'])
    attempts = defaultdict(deque)

    @app.middleware('http')
    async def security_headers(request: Request, call_next):
        origin = request.headers.get('origin')
        if origin and origin not in ('http://127.0.0.1:8000', 'http://localhost:8000', 'http://testserver'):
            return Response('Cross-origin request denied', status_code=403)
        context = None
        if request.url.path.startswith('/api/v1/') and request.url.path != '/api/v1/health':
            authorization = request.headers.get('authorization', '')
            if hmac.compare_digest(authorization, 'Bearer ' + token):
                user = Principal('local-admin', 'admin', hr_access=True)
            else:
                digest = hashlib.sha256(authorization.removeprefix('Bearer ').encode()).hexdigest()
                with db() as c:
                    row = c.execute('SELECT * FROM local_users WHERE token_hash=? AND active=1', (digest,)).fetchone()
                user = Principal(row['id'], row['role'], tuple(json.loads(row['regions'])), tuple(json.loads(row['stores'])), bool(row['hr_access'])) if row and authorization.startswith('Bearer ') else None
            context = principal.set(user)
            if user and request.method not in ('GET', 'HEAD', 'OPTIONS') and user.role == 'viewer':
                principal.reset(context)
                return JSONResponse({'detail': 'Read-only role cannot change records'}, status_code=403)
        try:
            response = await call_next(request)
        finally:
            if context is not None:
                principal.reset(context)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; media-src 'self' blob:; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'"
        return response

    def auth(authorization: str = Header(default='')):
        if principal.get() is None:
            bucket = attempts['unauthorized']
            now = time.monotonic()
            while bucket and bucket[0] < now - 60:
                bucket.popleft()
            if len(bucket) >= 30:
                raise HTTPException(429, 'Too many failed authentication attempts; retry in one minute', headers={'Retry-After': '60'})
            bucket.append(now)
            raise HTTPException(401, 'Local operator token required')

    @app.get('/api/v1/me', dependencies=[Depends(auth)])
    def me():
        p = principal.get()
        return {'id': p.id, 'role': p.role, 'regions': p.regions, 'stores': p.stores, 'hr_access': p.hr_access}

    def event(c, cid, name, detail):
        detail = {**detail, 'actor': principal.get().id if principal.get() else 'maintenance'}
        c.execute('INSERT INTO audit(complaint_id,event,detail,created) VALUES(?,?,?,?)',
                  (cid, name, json.dumps(detail), time.time()))

    def public(row):
        result = dict(row)
        result['payload'] = json.loads(result['payload'])
        result['review'] = json.loads(result['review']) if result['review'] else None
        result.pop('idempotency')
        return result

    @app.get('/')
    @app.get('/intake')
    @app.get('/intake/online')
    @app.get('/intake/in-app')
    @app.get('/intake/staff')
    @app.get('/intake/call-centre')
    def index():
        return FileResponse(ROOT / 'web' / 'index.html')

    @app.get('/operations.js')
    def operations_script():
        return FileResponse(ROOT / 'web' / 'operations.js', media_type='text/javascript')

    @app.get('/shell.css')
    def shell_style():
        return FileResponse(ROOT / 'web' / 'shell.css', media_type='text/css')

    @app.get('/shell.js')
    def shell_script():
        return FileResponse(ROOT / 'web' / 'shell.js', media_type='text/javascript')

    @app.get('/channels.js')
    def channels_script():
        return FileResponse(ROOT/'web'/'channels.js',media_type='text/javascript')

    @app.get('/channels.css')
    def channels_style():
        return FileResponse(ROOT/'web'/'channels.css',media_type='text/css')

    @app.get('/api/v1/health')
    def health():
        return {'status': 'ok', 'mode': 'offline',
                'inference': 'CONFIGURED' if inference.enabled else 'UNAVAILABLE',
                'reason': 'Local analysis worker configured' if inference.enabled else MODEL_GATE,
                'cloud_sync': 'ENABLED' if worker.enabled else 'NOT_CONFIGURED'}

    @app.post('/api/v1/complaints', dependencies=[Depends(auth)], status_code=201)
    def submit(body: Intake, idempotency_key: str = Header(min_length=1, max_length=200)):
        require_intake(body)
        if not body.text.strip():
            raise HTTPException(422, 'Text must contain non-whitespace characters')
        payload = body.model_dump_json()
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            old = c.execute('SELECT * FROM visible_complaints WHERE idempotency=?', (idempotency_key,)).fetchone()
            if old:
                if old['payload'] != payload:
                    raise HTTPException(409, 'Idempotency key used for different input')
                return public(old)
            if c.execute('SELECT 1 FROM main.complaints WHERE idempotency=?', (idempotency_key,)).fetchone():
                raise HTTPException(409, 'Idempotency key unavailable; use a new key')
            cid = str(uuid.uuid4())
            c.execute('INSERT INTO complaints(id,idempotency,payload,status,created) VALUES(?,?,?,?,?)',
                      (cid, idempotency_key, payload, 'ANALYSIS_PENDING', time.time()))
            event(c, cid, 'STORED', {'inference': 'CONFIGURED' if inference.enabled else 'UNAVAILABLE'})
            c.execute('INSERT INTO outbox(id,complaint_id,version) VALUES(?,?,1)', (str(uuid.uuid4()), cid))
            return public(c.execute('SELECT * FROM visible_complaints WHERE id=?', (cid,)).fetchone())

    @app.get('/api/v1/complaints', dependencies=[Depends(auth)])
    def complaints():
        with db() as c:
            return [public(r) for r in c.execute('SELECT * FROM visible_complaints ORDER BY created DESC LIMIT 500')]

    @app.get('/api/v1/complaints/{cid}', dependencies=[Depends(auth)])
    def detail(cid: str):
        with db() as c:
            r = c.execute('SELECT * FROM visible_complaints WHERE id=?', (cid,)).fetchone()
            if not r:
                raise HTTPException(404, 'Complaint not found')
            transcript=c.execute('SELECT result FROM transcripts WHERE complaint_id=?',(cid,)).fetchone()
            prediction = c.execute('SELECT id,result FROM local_predictions WHERE complaint_id=? ORDER BY created DESC LIMIT 1',
                                   (cid,)).fetchone()
            return {**public(r), 'transcript':json.loads(transcript[0]) if transcript else None,
                    'prediction':{'id':prediction['id'], **json.loads(prediction['result'])} if prediction else None,
                    'history': [dict(x) for x in c.execute('SELECT * FROM audit WHERE complaint_id=? ORDER BY id', (cid,))]}

    @app.post('/api/v1/complaints/{cid}/review', dependencies=[Depends(auth)])
    def review(cid: str, body: Review):
        require_hr(body.department)
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            require_record(c, cid)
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
            row = c.execute('SELECT * FROM visible_complaints WHERE id=?', (cid,)).fetchone()
            if not row:
                raise HTTPException(404, 'Complaint not found')
            if row['media']:
                raise HTTPException(409, 'Original audio already preserved')
        blob = await file.read(25 * 1024 * 1024 + 1)
        if len(blob) > 25 * 1024 * 1024:
            raise HTTPException(413, 'Audio limit is 25 MiB')
        try:
            with wave.open(io.BytesIO(blob)) as recording:
                if not 1 <= recording.getnchannels() <= 8 or not 8000 <= recording.getframerate() <= 192000:
                    raise ValueError('Unsupported WAV parameters')
                expected = recording.getnframes() * recording.getnchannels() * recording.getsampwidth()
                frames = recording.readframes(recording.getnframes())
                if not expected or len(frames) != expected:
                    raise ValueError('Truncated or empty WAV')
        except (wave.Error, EOFError, ValueError):
            raise HTTPException(415, 'Upload a complete uncompressed PCM WAV recording') from None
        path = data / 'media' / (str(uuid.uuid4()) + '.wav')
        checksum = hashlib.sha256(blob).hexdigest()
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            require_record(c, cid)
            path.write_bytes(blob)
            changed = c.execute("UPDATE complaints SET media=?, checksum=?,status='TRANSCRIPTION_PENDING',version=version+1 WHERE id=? AND media IS NULL", (path.name, checksum, cid))
            if not changed.rowcount:
                path.unlink()
                raise HTTPException(409, 'Original audio already preserved')
            event(c, cid, 'TRANSCRIPTION_PENDING', {'sha256': checksum})
            version = c.execute('SELECT version FROM visible_complaints WHERE id=?', (cid,)).fetchone()[0]
            c.execute('INSERT INTO outbox(id,complaint_id,version) VALUES(?,?,?)', (str(uuid.uuid4()), cid, version))
        return {'status': 'TRANSCRIPTION_PENDING', 'sha256': checksum}

    @app.get('/api/v1/analytics', dependencies=[Depends(auth)])
    def analytics():
        with db() as c:
            total = c.execute('SELECT count(*) FROM visible_complaints').fetchone()[0]
            reviewed = c.execute('SELECT count(*) FROM visible_complaints WHERE review IS NOT NULL').fetchone()[0]
            classified = c.execute('''SELECT count(DISTINCT p.complaint_id) FROM local_predictions p
                JOIN visible_complaints c ON c.id=p.complaint_id''').fetchone()[0]
            return {'total': total, 'reviewed': reviewed, 'classified': classified, 'inference': 'CONFIGURED' if inference.enabled else 'UNAVAILABLE',
                    'pending_sync': c.execute("SELECT count(*) FROM visible_outbox WHERE status='PENDING'").fetchone()[0]}

    @app.get('/api/v1/sync', dependencies=[Depends(auth)])
    def sync():
        with db() as c:
            return {'enabled': worker.enabled, 'reason': 'Supabase delivery enabled' if worker.enabled else 'Cloud project and runtime credentials not configured; delivery worker offline',
                    'outbox': [dict(r) for r in c.execute('SELECT * FROM visible_outbox ORDER BY rowid DESC LIMIT 500')]}

    @app.get('/api/v1/reports/complaints.csv', dependencies=[Depends(auth)])
    def report():
        stream = io.StringIO(newline='')
        writer = csv.writer(stream)
        writer.writerow(['id', 'store', 'region', 'channel', 'original_text', 'status'])
        with db() as c:
            for row in c.execute('SELECT * FROM visible_complaints ORDER BY created'):
                p = json.loads(row['payload'])
                values = [row['id'], p['store_id'], p['region'], p['channel'], p['text'], row['status']]
                writer.writerow(["'" + v if v.lstrip().startswith(('=', '+', '-', '@')) else v for v in values])
        return Response(stream.getvalue(), media_type='text/csv', headers={'Content-Disposition': 'attachment; filename=trugvox-complaints.csv'})

    from backend.delivery import SupabaseDelivery, configured_worker
    worker = configured_worker(data / 'trugvox.db')
    from backend.workspace_sync import WorkspaceSync, register_publication
    handler = worker.handler
    cloud = handler if isinstance(handler, SupabaseDelivery) else getattr(handler, 'cloud', None)
    workspace_sync = WorkspaceSync(data / 'trugvox.db', cloud if worker.enabled else None)
    from backend.operations import register
    register(app, db, auth, event, public, data, Intake, submit, workspace_sync)
    register_publication(app, db, auth, workspace_sync)
    from backend.exports import register_exports
    register_exports(app, db, auth)
    from backend.overview import register_overview
    register_overview(app, db, auth)
    from backend.emerging import register_emerging
    register_emerging(app, db, auth)
    from backend.transcription import configured_transcription
    transcription=configured_transcription(data / 'trugvox.db')
    from backend.inference_worker import InferenceWorker, MODEL_GATE, register_inference
    inference = InferenceWorker(db, workspace_sync.queue, intelligence_engine, taxonomy)
    register_inference(app, db, auth, inference)
    app.state.inference_worker = inference
    app.state.delivery_worker = worker
    app.state.transcription_worker=transcription
    app.state.workspace_sync = workspace_sync
    from backend.realtime import register_realtime
    realtime = register_realtime(app, worker, auth)

    @asynccontextmanager
    async def delivery_lifespan(app):
        stop = asyncio.Event()
        async def loop(engines):
            while not stop.is_set():
                for engine in engines:
                    try:
                        await asyncio.to_thread(engine.run_once)
                    except Exception:
                        # Worker recovery is independent; never block the other engine or local UI.
                        pass
                try:
                    await asyncio.wait_for(stop.wait(), timeout=2)
                except TimeoutError:
                    pass
        tasks = []
        if worker.enabled or transcription.enabled:
            tasks.append(asyncio.create_task(loop((worker, transcription, workspace_sync))))
        if inference.enabled:
            tasks.append(asyncio.create_task(loop((inference,))))
        realtime_task = asyncio.create_task(realtime.run()) if realtime.cloud else None
        try:
            yield
        finally:
            stop.set()
            if realtime_task:
                realtime_task.cancel()
                await asyncio.gather(realtime_task, return_exceptions=True)
            await asyncio.gather(*tasks)
            if hasattr(worker, 'client'):
                worker.client.close()
            if hasattr(transcription,'client'):transcription.client.close()
    app.router.lifespan_context = delivery_lifespan
    from backend.reconciliation import register_reconciliation
    register_reconciliation(app, db, auth, event)
    from backend.incident_reconciliation import register_incident_reconciliation
    register_incident_reconciliation(app, db, auth, event, workspace_sync)

    @app.get('/api/v1/delivery', dependencies=[Depends(auth)])
    def delivery_status():
        with db() as c:
            rows = [dict(r) for r in c.execute('SELECT id,complaint_id,version,status,attempts,next_attempt,error,lease_until FROM visible_outbox ORDER BY rowid DESC LIMIT 500')]
        return {'enabled': worker.enabled, 'provider': type(worker.handler).__name__ if worker.enabled else None,
                'transcription_enabled':transcription.enabled,
                'reason': 'Configured delivery worker' if worker.enabled else 'Offline: explicit sync enablement and all runtime credentials required', 'events': rows}

    class TranscriptionRetry(BaseModel):
        note:str=Field(min_length=1,max_length=500)
        provider_checked:bool=False

    @app.post('/api/v1/transcription/{jid}/retry',dependencies=[Depends(auth)])
    def retry_transcription(jid:str,body:TranscriptionRetry):
        if principal.get().role!='admin':raise HTTPException(403,'Administrator role required')
        if not body.note.strip() or not body.provider_checked:raise HTTPException(422,'Confirm provider outcome was checked and provide a justification')
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute("SELECT * FROM visible_jobs WHERE id=? AND kind='TRANSCRIPTION'",(jid,)).fetchone()
            if not row:raise HTTPException(404,'Transcription job not found')
            changed=c.execute("UPDATE jobs SET status='PENDING',attempts=0,next_attempt=0,error=NULL WHERE id=? AND status IN ('FAILED','REVIEW_REQUIRED')",(jid,))
            if not changed.rowcount:raise HTTPException(409,'Only failed or uncertain transcription jobs can be retried')
            event(c,row['complaint_id'],'TRANSCRIPTION_RETRY_AUTHORIZED',{'job_id':jid,'note':body.note,'provider_checked':True})
        return {'status':'PENDING','enabled':transcription.enabled}

    class Retry(BaseModel):
        note: str = Field(min_length=1, max_length=500)

    @app.post('/api/v1/delivery/{eid}/retry', dependencies=[Depends(auth)])
    def retry_delivery(eid: str, body: Retry):
        if principal.get().role != 'admin':
            raise HTTPException(403, 'Administrator role required')
        if not body.note.strip():
            raise HTTPException(422, 'Retry justification required')
        with db() as c:
            row = c.execute('SELECT * FROM visible_outbox WHERE id=?', (eid,)).fetchone()
            if not row:
                raise HTTPException(404, 'Delivery event not found')
            changed = c.execute("UPDATE outbox SET status='PENDING',attempts=0,next_attempt=0,error=NULL WHERE id=? AND status='FAILED'", (eid,))
            if not changed.rowcount:
                raise HTTPException(409, 'Only exhausted failures can be retried; conflicts require reconciliation')
            event(c, row['complaint_id'], 'DELIVERY_MANUAL_RETRY', {'event_id': eid, 'note': body.note})
        return {'status': 'PENDING', 'enabled': worker.enabled}
    return app

app = create_app()
