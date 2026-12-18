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
from datetime import date
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile, Request
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, Response, JSONResponse
from pydantic import BaseModel, Field
from backend.portals import CustomerFeedback, read_stores, receipt, store_location
from backend.portal_auth import configured_portal_auth
from backend.access import Principal, principal, scope_connection, require_intake, require_record, require_hr

ROOT = Path(__file__).resolve().parents[1]

class Intake(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    store_id: str = Field(min_length=1, max_length=100)
    region: str = Field(min_length=1, max_length=100)
    channel: Literal['online', 'in_app', 'staff', 'call_centre']
    language: str | None = Field(default=None, max_length=100)
    sensitive_hr: bool = False
    rating: int | None = Field(default=None, ge=1, le=5, strict=True)

class CallIntake(BaseModel):
    text: str = Field(default='', max_length=20000)
    store_id: str | None = Field(min_length=1, max_length=100)
    region: str = Field(min_length=1, max_length=100)
    language: str | None = Field(default=None, max_length=100)
    sensitive_hr: bool = False


class Review(BaseModel):
    version: int = Field(ge=1)
    note: str = Field(min_length=1, max_length=5000)
    severity: Literal['low', 'medium', 'high', 'critical']
    actionable: bool
    department: Literal['Store Ops', 'HR', 'Supply Chain', 'Merchandising', 'Digital']

class PortalLogin(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)
    portal: Literal['staff', 'call_centre', 'department']

def create_app(data_dir=None, token=None, *, intelligence_engine=None, taxonomy=None):
    mode = os.environ.get('TRUGVOX_MODE', 'offline')
    if mode not in ('online', 'offline'):
        raise ValueError('TRUGVOX_MODE must be online or offline')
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
        scope_connection(conn, offline=mode=='offline')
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
        CREATE TABLE IF NOT EXISTS staff_images(
          complaint_id TEXT PRIMARY KEY REFERENCES complaints(id),
          content BLOB NOT NULL, mime TEXT NOT NULL, sha256 TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS prediction_hr_restrictions(
          complaint_id TEXT PRIMARY KEY REFERENCES complaints(id));
        CREATE TABLE IF NOT EXISTS local_users(
          id TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, role TEXT NOT NULL CHECK(role IN ('admin','reviewer','viewer')),
          regions TEXT NOT NULL, stores TEXT NOT NULL, hr_access INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS portal_identities(
          project TEXT NOT NULL, subject TEXT NOT NULL, local_user TEXT NOT NULL UNIQUE REFERENCES local_users(id),
          PRIMARY KEY(project,subject));
        ''')

        user_columns = {row['name'] for row in c.execute('PRAGMA table_info(local_users)')}
        if 'department' not in user_columns:
            c.execute("ALTER TABLE local_users ADD COLUMN department TEXT CHECK(department IN ('Store Ops','HR','Supply Chain','Merchandising','Digital'))")
        if 'intake_portal' not in user_columns:
            c.execute("ALTER TABLE local_users ADD COLUMN intake_portal TEXT CHECK(intake_portal IN ('staff','call_centre'))")

    app = FastAPI(title='TRUGVOX', version='0.1.0')
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', 'testserver'])
    attempts = defaultdict(deque)
    stores = read_stores(os.environ.get('TRUGVOX_STORE_MASTER'))
    portal_auth = configured_portal_auth(mode)

    async def portal_user(access_token):
        subject = await portal_auth.user_id(access_token)
        if subject is None:
            return None
        with db() as c:
            return c.execute("""SELECT u.* FROM local_users u JOIN portal_identities i ON i.local_user=u.id
                WHERE i.project=? AND i.subject=? AND u.active=1""", (portal_auth.project, subject)).fetchone()

    @app.post('/api/v1/portal-login')
    async def portal_login(body: PortalLogin):
        if portal_auth is None:
            raise HTTPException(404, 'Online portal sign-in is unavailable')
        bucket = attempts['portal login']
        now = time.monotonic()
        while bucket and bucket[0] < now - 60:
            bucket.popleft()
        if len(bucket) >= 30:
            raise HTTPException(429, 'Too many sign-in attempts; retry in one minute', headers={'Retry-After': '60'})
        bucket.append(now)
        access_token = await portal_auth.sign_in(body.email, body.password)
        row = await portal_user(access_token) if access_token else None
        authorized = row and (bool(row['department']) if body.portal == 'department' else row['intake_portal'] == body.portal)
        if not authorized:
            raise HTTPException(401, 'Sign-in failed for this portal')
        return {'access_token': access_token}

    @app.get('/api/v1/customer/stores')
    def customer_stores():
        return [{'id': code, 'name': info['name'], 'region': info['region']} for code, info in stores.items()]

    @app.post('/api/v1/customer/{channel}', status_code=201)
    def customer_submit(channel: Literal['online', 'in_app'], body: CustomerFeedback,
                        idempotency_key: str = Header(min_length=1, max_length=200)):
        if not body.text.strip():
            raise HTTPException(422, 'Text must contain non-whitespace characters')
        bucket = attempts['customer submissions']
        now = time.monotonic()
        while bucket and bucket[0] < now - 60:
            bucket.popleft()
        if len(bucket) >= 30:
            raise HTTPException(429, 'Too many submissions. Try again in one minute.')
        bucket.append(now)
        store, region, selection = store_location(stores, body.store)
        payload = {'text': body.text, 'store_id': store, 'region': region, 'channel': channel,
                   'language': None, 'sensitive_hr': False, 'rating': body.rating,
                   'store_selection': selection, 'intake_source': 'customer_portal'}
        key = 'customer:' + hashlib.sha256(idempotency_key.encode()).hexdigest()
        return receipt(preserve(payload, key))


    @app.middleware('http')
    async def security_headers(request: Request, call_next):
        origin = request.headers.get('origin')
        if origin and origin != str(request.base_url).rstrip('/'):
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
                if portal_auth and authorization.startswith('Bearer '):
                    if row is None:
                        row = await portal_user(authorization[7:])
                    elif row['intake_portal'] or row['department']:
                        row = None
                user = Principal(row['id'], row['role'], tuple(json.loads(row['regions'])), tuple(json.loads(row['stores'])), bool(row['hr_access']), row['intake_portal'], row['department']) if row and authorization.startswith('Bearer ') else None
            if user and user.intake_portal:
                portal_routes = {'call_centre': '/api/v1/call-centre', 'staff': '/api/v1/staff-notes'}
                allowed_entry = request.method == 'POST' and request.url.path == portal_routes[user.intake_portal]
                allowed_read = request.method == 'GET' and request.url.path == '/api/v1/customer/stores'
                if not (allowed_entry or allowed_read):
                    return JSONResponse({'detail': 'This token is limited to its submission portal'}, status_code=403)
            if user and user.department and not request.url.path.startswith('/api/v1/department/'):
                return JSONResponse({'detail': 'This token is limited to the Department Portal'}, status_code=403)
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

    def admin_only():
        if principal.get().role != 'admin':
            raise HTTPException(403, 'Administrator access required')

    @app.get('/api/v1/store-directory', dependencies=[Depends(auth)])
    def store_directory():
        user = principal.get()
        return [{'id': code, **info} for code, info in stores.items()
                if (not user.stores or code in user.stores) and (not user.regions or info['region'] in user.regions)]

    @app.get('/api/v1/evaluation', dependencies=[Depends(auth), Depends(admin_only)])
    def evaluation():
        directory = os.environ.get('TRUGVOX_COMPETITION_DIR')
        if not directory:
            return {'status': 'unavailable'}
        source = Path(directory) / 'score.json'
        if not source.is_file():
            return {'status': 'unavailable'}
        metrics = json.loads(source.read_text(encoding='utf-8'))
        weekly = []
        timing = Path(directory) / 'weekly-timing.csv'
        if timing.is_file():
            import csv as _csv
            with timing.open(encoding='utf-8') as source:
                weekly = [{'week': r['week'], 'seconds': float(r['seconds']), 'flags': int(r['flags'])}
                          for r in _csv.DictReader(source) if r['seconds'] != 'FAIL']
        return {'status':'measured', 'split':'Public training labels · in-sample baseline · hidden split unmeasured',
                'metrics':metrics, 'seconds':(Path(directory) / 'timing.txt').read_text().strip()
                if (Path(directory) / 'timing.txt').is_file() else None,
                'weekly_runtime': {'weeks': len(weekly), 'max_seconds': max((w['seconds'] for w in weekly), default=None),
                                   'mean_seconds': round(sum(w['seconds'] for w in weekly) / len(weekly), 2) if weekly else None,
                                   'limit_seconds': 600, 'rows': weekly}}

    @app.get('/api/v1/evaluation/brief', dependencies=[Depends(auth), Depends(admin_only)])
    def competition_brief(week: date, region: Literal['North','South','East','West','Central']):
        directory = os.environ.get('TRUGVOX_COMPETITION_DIR')
        if not directory:
            raise HTTPException(404, 'Regional brief unavailable')
        source = Path(directory) / 'briefs' / f'{week.isoformat()}-{region}.html'
        if not source.is_file():
            raise HTTPException(404, 'Regional brief unavailable for this week')
        return FileResponse(source, filename=source.name)

    @app.get('/api/v1/evaluation/download/{artifact}', dependencies=[Depends(auth), Depends(admin_only)])
    def competition_artifact(artifact: Literal['predictions','flags','command','score','zip']):
        files = {'predictions':'R5_predictions.csv', 'flags':'R5_emerging_flags.csv',
                 'command':'detector_cmd.txt', 'score':'score.json', 'zip':'TRUGVOX_R5.zip'}
        directory = os.environ.get('TRUGVOX_COMPETITION_DIR')
        if not directory or not (source := Path(directory) / files[artifact]).is_file():
            raise HTTPException(404, 'Competition artifact unavailable')
        return FileResponse(source, filename=source.name)

    @app.get('/api/v1/me', dependencies=[Depends(auth)])
    def me():
        p = principal.get()
        return {'id': p.id, 'role': p.role, 'regions': p.regions, 'stores': p.stores, 'hr_access': p.hr_access}

    def event(c, cid, name, detail):
        actor = principal.get()
        detail = {**detail, 'actor': actor.id if actor else 'customer' if detail.get('source') == 'customer_portal' else 'maintenance'}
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
    @app.get('/intake/internal')
    @app.get('/intake/staff')
    @app.get('/intake/call-centre')
    def index():
        # React dashboard when built (web/admin.jsx); the previous dashboard stays available at /legacy.
        react = ROOT / 'web' / 'admin.html'
        built = (ROOT / 'web' / 'dist' / 'admin.js').is_file()
        return FileResponse(react if built else ROOT / 'web' / 'index.html')

    @app.get('/legacy')
    def legacy_dashboard():
        return FileResponse(ROOT / 'web' / 'index.html')

    @app.get('/admin-bundle.js', include_in_schema=False)
    def admin_script():
        bundle = ROOT / 'web' / 'dist' / 'admin.js'
        if not bundle.is_file():
            raise HTTPException(404, 'Dashboard build missing')
        return FileResponse(bundle, media_type='text/javascript')

    @app.get('/feedback/online')
    @app.get('/feedback/in-app')
    def customer_portal():
        return FileResponse(ROOT / 'web' / 'intake.html')

    @app.get('/feedback/staff')
    @app.get('/feedback/call-centre')
    def protected_portal():
        return FileResponse(ROOT / 'web' / 'intake.html')

    @app.get('/intake-bundle.js', include_in_schema=False)
    def intake_script():
        bundle = ROOT / 'web' / 'dist' / 'intake.js'
        if not bundle.is_file():
            return Response(
                "document.querySelector('#intake-root p').textContent = 'The intake frontend needs its local build. See the TRUGVOX setup guide.';",
                media_type='text/javascript',
            )
        return FileResponse(bundle, media_type='text/javascript')

    @app.get('/portal-auth.js')
    def portal_auth_script():
        return FileResponse(ROOT / 'web' / 'portal-auth.js', media_type='text/javascript')

    @app.get('/customer.css')
    def customer_css():
        return FileResponse(ROOT / 'web' / 'customer.css', media_type='text/css')

    @app.get('/brand.css', include_in_schema=False)
    def brand_style():
        return FileResponse(ROOT / 'web' / 'brand.css', media_type='text/css')

    @app.get('/brand/{asset}', include_in_schema=False)
    def brand_asset(asset: Literal['icon.png', 'wordmark.png']):
        return FileResponse(ROOT / 'web' / 'brand' / asset, media_type='image/png')

    @app.get('/departments')
    def department_portal():
        return FileResponse(ROOT / 'web' / 'department.html')

    @app.get('/department.css')
    def department_style():
        return FileResponse(ROOT / 'web' / 'department.css', media_type='text/css')

    @app.get('/department.js')
    def department_script():
        bundle = ROOT / 'web' / 'dist' / 'department.js'
        # React build from web/department.jsx; the legacy script remains as a no-build fallback.
        return FileResponse(bundle if bundle.is_file() else ROOT / 'web' / 'department.js', media_type='text/javascript')

    @app.get('/operations.js')
    def operations_script():
        return FileResponse(ROOT / 'web' / 'operations.js', media_type='text/javascript')

    @app.get('/shell.css')
    def shell_style():
        return FileResponse(ROOT / 'web' / 'shell.css', media_type='text/css')

    @app.get('/shell.js')
    def shell_script():
        return FileResponse(ROOT / 'web' / 'shell.js', media_type='text/javascript')

    @app.get('/insights.js')
    def insights_script():
        return FileResponse(ROOT / 'web' / 'insights.js', media_type='text/javascript')

    @app.get('/channels.js')
    def channels_script():
        return FileResponse(ROOT/'web'/'channels.js',media_type='text/javascript')

    @app.get('/channels.css')
    def channels_style():
        return FileResponse(ROOT/'web'/'channels.css',media_type='text/css')

    launcher = os.environ.get('TRUGVOX_LAUNCHER_URL', '')
    launcher_url = launcher if launcher.startswith(('http://127.0.0.1:', 'http://localhost:')) else None

    @app.get('/api/v1/health')
    def health():
        return {'status': 'ok', 'mode': mode, 'analysis_provider': ('api' if inference.provider == 'hybrid' and os.environ.get('TRUGVOX_ONLINE_ANALYSIS') == 'api' else inference.provider),
                'portal_auth': 'SUPABASE' if portal_auth else 'LOCAL',
                'transcription': 'GROQ_CONFIGURED' if transcription.enabled else 'UNAVAILABLE',
                'inference': 'CONFIGURED' if inference.enabled else 'UNAVAILABLE',
                'reason': 'Analysis worker configured' if inference.enabled else inference.gate,
                'cloud_sync': 'ENABLED' if worker.enabled else 'NOT_CONFIGURED',
                'analysis_model': getattr(inference.engine, 'version', None) or getattr(getattr(inference.engine, 'adapter', None), 'model', None),
                'launcher_url': launcher_url}

    @app.post('/api/v1/complaints', dependencies=[Depends(auth)], status_code=201)
    def submit(body: Intake, idempotency_key: str = Header(min_length=1, max_length=200)):
        require_intake(body)
        if not body.text.strip():
            raise HTTPException(422, 'Text must contain non-whitespace characters')
        if idempotency_key.startswith(('customer:', 'call:', 'staff:', 'organizer:')):
            raise HTTPException(422, 'Reserved idempotency key')
        return preserve(body.model_dump(exclude_none=True), idempotency_key)

    def portal_location(store_id, region):
        if store_id in ('unknown', 'online-only'):
            regions = {info['region'] for info in stores.values()} or {'North','South','East','West','Central'}
            if region not in regions:
                raise HTTPException(422, 'Choose the reporting region')
            return None, store_id
        if stores and (store_id not in stores or stores[store_id]['region'] != region):
            raise HTTPException(422, 'Choose a store and its region from the directory')
        return store_id, 'identified'

    @app.post('/api/v1/call-centre', dependencies=[Depends(auth)], status_code=201)
    async def submit_call(
        store_id: str = Form(min_length=1, max_length=100), region: str = Form(min_length=1, max_length=100),
        text: str = Form(default='', max_length=20000), language: str | None = Form(default=None, max_length=100),
        sensitive_hr: bool = Form(default=False), file: UploadFile | None = File(None),
        idempotency_key: str = Header(min_length=1, max_length=200),
    ):
        resolved, selection = portal_location(store_id, region)
        body = CallIntake(store_id=resolved, region=region, text=text, language=language, sensitive_hr=sensitive_hr)
        require_intake(body)
        if file is not None and mode != 'online':
            raise HTTPException(422, 'Enter a transcript in offline mode')
        if not body.text.strip() and file is None:
            raise HTTPException(422, 'Provide a transcript or an original WAV recording')
        document = {**body.model_dump(exclude_none=True), 'channel': 'call_centre',
                    'intake_source': 'call_centre_portal', 'store_id':resolved, 'store_selection':selection}
        if not document['text'].strip():
            document['text'] = ''
            document['analysis_source'] = 'transcript'
        key = 'call:' + hashlib.sha256(idempotency_key.encode()).hexdigest()
        blob = await read_wav(file) if file is not None else None
        return receipt(preserve(document, key, blob))

    @app.post('/api/v1/staff-notes', dependencies=[Depends(auth)], status_code=201)
    async def submit_staff(
        store_id: str = Form(min_length=1, max_length=100), region: str = Form(min_length=1, max_length=100),
        text: str = Form(min_length=1, max_length=20000), language: str | None = Form(default=None, max_length=100),
        sensitive_hr: bool = Form(default=False), file: UploadFile | None = File(None),
        idempotency_key: str = Header(min_length=1, max_length=200),
    ):
        resolved, selection = portal_location(store_id, region)
        body = CallIntake(store_id=resolved, region=region, text=text, language=language, sensitive_hr=sensitive_hr)
        require_intake(body)
        if not body.text.strip():
            raise HTTPException(422, 'Enter the original staff note')
        document = {**body.model_dump(exclude_none=True), 'intake_source': 'staff_portal',
                    'channel':'staff', 'store_id':resolved, 'store_selection':selection}
        key = 'staff:' + hashlib.sha256(idempotency_key.encode()).hexdigest()
        image = await read_image(file) if file is not None else None
        return receipt(preserve(document, key, image=image))

    def preserve(document, idempotency_key, blob=None, *, image=None):
        payload = json.dumps(document, ensure_ascii=False, separators=(',', ':'))
        checksum = hashlib.sha256(blob).hexdigest() if blob is not None else None
        written = None
        try:
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                old = c.execute('SELECT * FROM visible_complaints WHERE idempotency=?', (idempotency_key,)).fetchone()
                if old:
                    previous = json.loads(old['payload'])
                    if document.get('store_selection') == 'identified' and previous.get('store_id'):
                        previous.setdefault('store_selection', 'identified')
                    if ({k: v for k, v in previous.items() if v is not None}
                        != {k: v for k, v in document.items() if v is not None}
                        or (document.get('intake_source') == 'call_centre_portal' and old['checksum'] != checksum)):
                        raise HTTPException(409, 'Idempotency key used for different input')
                    if document.get('intake_source') == 'staff_portal':
                        saved = c.execute('SELECT sha256 FROM staff_images WHERE complaint_id=?', (old['id'],)).fetchone()
                        if (saved['sha256'] if saved else None) != (image[2] if image else None):
                            raise HTTPException(409, 'Idempotency key used for different image evidence')
                    return public(old)
                if c.execute('SELECT 1 FROM main.complaints WHERE idempotency=?', (idempotency_key,)).fetchone():
                    raise HTTPException(409, 'Idempotency key unavailable; use a new key')
                cid = str(uuid.uuid4())
                status = 'TRANSCRIPTION_PENDING' if blob is not None else 'ANALYSIS_PENDING'
                c.execute('INSERT INTO complaints(id,idempotency,payload,status,created) VALUES(?,?,?,?,?)',
                          (cid, idempotency_key, payload, status, time.time()))
                event(c, cid, 'STORED', {'inference': 'CONFIGURED' if inference.enabled else 'UNAVAILABLE',
                                         'source': document.get('intake_source', 'operator')})
                if blob is not None:
                    written = data / 'media' / (cid + '.wav')
                    written.write_bytes(blob)
                    c.execute('UPDATE complaints SET media=?,checksum=? WHERE id=?', (written.name, checksum, cid))
                    event(c, cid, 'TRANSCRIPTION_PENDING', {'sha256': checksum})
                if image is not None:
                    save_image(c, cid, *image)
                if document.get('analysis_source') == 'transcript':
                    c.execute("UPDATE jobs SET error='Waiting for call transcript' WHERE complaint_id=? AND kind='ANALYSIS'",
                              (cid,))
                c.execute('INSERT INTO outbox(id,complaint_id,version) VALUES(?,?,1)', (str(uuid.uuid4()), cid))
                return public(c.execute('SELECT * FROM visible_complaints WHERE id=?', (cid,)).fetchone())
        except Exception:
            if written is not None:
                written.unlink(missing_ok=True)
            raise

    @app.get('/api/v1/complaints', dependencies=[Depends(auth)])
    def complaints():
        with db() as c:
            return [public(r) for r in c.execute('''SELECT v.*, EXISTS(SELECT 1 FROM local_predictions p WHERE p.complaint_id=v.id) AS analyzed
                FROM visible_complaints v ORDER BY v.created DESC LIMIT 500''')]

    @app.get('/api/v1/complaints/{cid}', dependencies=[Depends(auth)])
    def detail(cid: str):
        with db() as c:
            r = c.execute('SELECT * FROM visible_complaints WHERE id=?', (cid,)).fetchone()
            if not r:
                raise HTTPException(404, 'Complaint not found')
            transcript=c.execute('SELECT result FROM transcripts WHERE complaint_id=?',(cid,)).fetchone()
            image = c.execute('SELECT mime,sha256 FROM staff_images WHERE complaint_id=?', (cid,)).fetchone()
            prediction = c.execute('SELECT id,result FROM local_predictions WHERE complaint_id=? ORDER BY created DESC LIMIT 1',
                                   (cid,)).fetchone()
            from backend.metadata import describe
            return {**public(r), 'staff_image': dict(image) if image else None, 'transcript':json.loads(transcript[0]) if transcript else None,
                    'metadata': describe(r, stores, mode, image, transcript, analyzed=prediction is not None),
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

    async def read_image(file):
        from PIL import Image

        limit = 5 * 1024 * 1024
        content = await file.read(limit + 1)
        if len(content) > limit:
            raise HTTPException(413, 'Image limit is 5 MiB')
        try:
            with Image.open(io.BytesIO(content), formats=['JPEG', 'PNG']) as image:
                if image.width * image.height > 16000000:
                    raise ValueError('Image exceeds pixel limit')
                mime = Image.MIME[image.format]
                image.verify()
        except (OSError, ValueError, Image.DecompressionBombError):
            raise HTTPException(415, 'Upload a valid JPEG or PNG image') from None
        digest = hashlib.sha256(content).hexdigest()
        return content, mime, digest

    def save_image(c, cid, content, mime, digest):
        c.execute('INSERT INTO staff_images VALUES(?,?,?,?)', (cid, content, mime, digest))
        event(c, cid, 'STAFF_IMAGE_PRESERVED', {'sha256': digest, 'mime': mime})

    @app.post('/api/v1/complaints/{cid}/image', dependencies=[Depends(auth)])
    async def staff_image(cid: str, file: UploadFile = File(...)):
        with db() as c:
            require_record(c, cid)
        content, mime, digest = await read_image(file)
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            require_record(c, cid)
            record = c.execute('SELECT payload FROM complaints WHERE id=?', (cid,)).fetchone()
            if json.loads(record['payload'])['channel'] != 'staff':
                raise HTTPException(422, 'Image evidence is available for Staff notes')
            current = c.execute('SELECT sha256 FROM staff_images WHERE complaint_id=?', (cid,)).fetchone()
            if current and current['sha256'] != digest:
                raise HTTPException(409, 'Original image already preserved')
            if not current:
                save_image(c, cid, content, mime, digest)
                c.execute('UPDATE complaints SET version=version+1 WHERE id=?', (cid,))
                version = c.execute('SELECT version FROM complaints WHERE id=?',(cid,)).fetchone()[0]
                c.execute('INSERT INTO outbox(id,complaint_id,version) VALUES(?,?,?)', (str(uuid.uuid4()), cid, version))
        return {'sha256': digest, 'mime': mime}

    @app.get('/api/v1/complaints/{cid}/image', dependencies=[Depends(auth)])
    def staff_image_evidence(cid: str):
        with db() as c:
            require_record(c, cid)
            row = c.execute('SELECT * FROM staff_images WHERE complaint_id=?', (cid,)).fetchone()
        if not row:
            raise HTTPException(404, 'Image evidence not found')
        if hashlib.sha256(row['content']).hexdigest() != row['sha256']:
            raise HTTPException(409, 'Image checksum mismatch')
        return Response(row['content'], media_type=row['mime'],
                        headers={'Content-Disposition': 'attachment; filename="staff-evidence.' +
                                 ('png' if row['mime'] == 'image/png' else 'jpg') + '"'})

    async def read_wav(file):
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
        return blob

    @app.post('/api/v1/complaints/{cid}/audio', dependencies=[Depends(auth)])
    async def audio(cid: str, file: UploadFile = File(...)):
        with db() as c:
            row = c.execute('SELECT * FROM visible_complaints WHERE id=?', (cid,)).fetchone()
            if not row:
                raise HTTPException(404, 'Complaint not found')
            if row['media']:
                raise HTTPException(409, 'Original audio already preserved')
        blob = await read_wav(file)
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
        writer.writerow(['id', 'store', 'region', 'channel', 'original_text', 'status', 'issue_type_id', 'severity',
                         'owner_department', 'additional_issues'])
        with db() as c:
            for row in c.execute('''SELECT v.*, (SELECT p.result FROM local_predictions p WHERE p.complaint_id=v.id
                                      ORDER BY p.created DESC, p.id DESC LIMIT 1) AS prediction_result
                                    FROM visible_complaints v ORDER BY v.created'''):
                p = json.loads(row['payload'])
                result = json.loads(row['prediction_result']) if row['prediction_result'] else {}
                review = json.loads(row['review']) if row['review'] else {}
                # Same processing status as the record metadata: the intake status alone stays ANALYSIS_PENDING.
                status = 'HUMAN_REVIEWED' if review else 'ANALYZED' if result else row['status']
                extras = '; '.join(f"{e['issue_type_id']} {e.get('owner_department') or ''}".strip()
                                   for e in result.get('additional_issues') or [])
                values = [row['id'], p.get('store_id') or '', p.get('region') or '', p['channel'], p['text'], status,
                          review.get('issue_type_id') or result.get('issue_type_id') or '',
                          review.get('severity') or result.get('severity') or '',
                          review.get('department') or result.get('owner_department') or '', extras]
                writer.writerow(["'" + v if v.lstrip().startswith(('=', '+', '-', '@')) else v for v in values])
        return Response(stream.getvalue(), media_type='text/csv', headers={'Content-Disposition': 'attachment; filename=trugvox-complaints.csv'})

    from backend.delivery import DeliveryWorker, SupabaseDelivery, configured_worker
    worker = configured_worker(data / 'trugvox.db') if mode == 'online' else DeliveryWorker(data / 'trugvox.db')
    from backend.workspace_sync import WorkspaceSync, register_publication
    handler = worker.handler
    cloud = handler if isinstance(handler, SupabaseDelivery) else getattr(handler, 'cloud', None)
    google = getattr(handler, 'google', None)
    results_sheet = google.for_results() if google is not None and worker.enabled else None
    workspace_sync = WorkspaceSync(data / 'trugvox.db', cloud if worker.enabled else None, results_sheet=results_sheet)
    from backend.workspace_sync import ResultsSheetWorker
    results_worker = ResultsSheetWorker(data / 'trugvox.db', results_sheet)
    app.state.results_worker = results_worker
    from backend.operations import register
    register(app, db, auth, event, public, data, Intake, submit, workspace_sync)
    register_publication(app, db, auth, workspace_sync)
    from backend.workspace_sync import register_workspace_retry
    register_workspace_retry(app, db, auth)
    from backend.organizer_import import register_organizer_import
    register_organizer_import(app, db, auth, event, stores, mode)
    from backend.duplicates import register_duplicates
    register_duplicates(app, db, auth)
    from backend.exports import register_exports
    register_exports(app, db, auth)
    from backend.overview import register_overview
    register_overview(app, db, auth)
    from backend.emerging import register_emerging
    register_emerging(app, db, auth)
    from backend.insights import register_insights
    register_insights(app, db, auth, stores)
    from backend.organization import register_organization
    from backend.taxonomy import read_taxonomy as _read_taxonomy
    register_organization(app, auth, stores, _read_taxonomy)
    from backend.model1_demo import register_model1_demo
    register_model1_demo(app, auth, mode, stores)
    from backend.cloud_results import register_cloud_results
    register_cloud_results(app, auth, cloud, mode, worker.enabled)
    from backend.competition_views import register_competition_views
    register_competition_views(app, db, auth)
    from backend.transcription import TranscriptionWorker, configured_transcription
    transcription = configured_transcription(data / 'trugvox.db') if mode == 'online' else TranscriptionWorker(data / 'trugvox.db')
    from backend.inference_worker import InferenceWorker, register_inference
    local_checkpoint_failed = False
    online_analysis_failed = False
    cloud_selection = os.environ.get('TRUGVOX_ONLINE_ANALYSIS') if mode == 'online' else None
    if intelligence_engine is None and cloud_selection:
        # Only the explicitly selected cloud provider may run, and only in online mode.
        from backend.nvidia_analysis import configured_online_engine
        from backend.taxonomy import read_taxonomy
        try:
            online_taxonomy = read_taxonomy()
            intelligence_engine = configured_online_engine(mode, online_taxonomy)
            if intelligence_engine is not None:
                taxonomy = online_taxonomy
            else:
                online_analysis_failed = True
        except (OSError, ValueError):
            online_analysis_failed = True
    offline_model_failed = False
    if intelligence_engine is None and not cloud_selection and os.environ.get('TRUGVOX_OFFLINE_MODEL'):
        # Offline Model 1 (ZENITH rules) or Model 2 (all Indian languages), pinned and loaded from outside Git.
        from backend.external_models import configured_offline_engine
        from backend.taxonomy import read_taxonomy
        try:
            offline_taxonomy = read_taxonomy()
            intelligence_engine = configured_offline_engine(offline_taxonomy)
            if intelligence_engine is not None:
                taxonomy = offline_taxonomy
        except (OSError, ValueError, KeyError, ImportError):
            offline_model_failed = True
    if intelligence_engine is None and not cloud_selection and not os.environ.get('TRUGVOX_OFFLINE_MODEL') and os.environ.get('TRUGVOX_LOCAL_CHECKPOINT'):
        from backend.local_model import load_local_engine
        from backend.taxonomy import read_taxonomy

        try:
            taxonomy = read_taxonomy()
            intelligence_engine = load_local_engine(taxonomy)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            local_checkpoint_failed = True
    inference = InferenceWorker(db, workspace_sync.queue, intelligence_engine, taxonomy, mode=mode,
                                concurrency=int(os.environ.get('TRUGVOX_ANALYSIS_CONCURRENCY', '4') or 4))
    if offline_model_failed:
        inference.gate = 'Selected offline model failed its checksum or could not load'
    elif local_checkpoint_failed:
        inference.gate = 'Local checkpoint or organizer taxonomy failed verification'
    elif online_analysis_failed and not inference.enabled:
        inference.gate = 'Check the selected online provider, its free model and key, and the organizer taxonomy'
    register_inference(app, db, auth, inference)
    from backend.departments import register_departments
    register_departments(app, db, auth, event, data)
    app.state.inference_worker = inference
    app.state.delivery_worker = worker
    app.state.transcription_worker=transcription
    app.state.workspace_sync = workspace_sync
    from backend.realtime import register_realtime
    realtime = register_realtime(app, worker, auth)

    @asynccontextmanager
    async def delivery_lifespan(app):
        stop = asyncio.Event()
        async def loop(engines, drain=False):
            while not stop.is_set():
                busy = False
                for engine in engines:
                    try:
                        busy = await asyncio.to_thread(engine.run_once) == 'DONE' or busy
                    except Exception:
                        # Worker recovery is independent; never block the other engine or local UI.
                        pass
                if drain and busy:
                    # Offline analysis is local: keep working through a queue (e.g. an organizer import)
                    # instead of pausing between records. Cloud providers keep the pause.
                    await asyncio.sleep(0)
                    continue
                try:
                    await asyncio.wait_for(stop.wait(), timeout=2)
                except TimeoutError:
                    pass
        tasks = []
        if worker.enabled or transcription.enabled:
            tasks.append(asyncio.create_task(loop((worker, transcription, workspace_sync, results_worker))))
        if inference.enabled:
            tasks.extend(asyncio.create_task(loop((inference,), drain=mode == 'offline')) for _ in range(inference.concurrency))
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
            if portal_auth:
                await portal_auth.client.aclose()
    app.router.lifespan_context = delivery_lifespan
    from backend.reconciliation import register_reconciliation
    register_reconciliation(app, db, auth, event)
    from backend.incident_reconciliation import register_incident_reconciliation
    register_incident_reconciliation(app, db, auth, event, workspace_sync)

    @app.get('/api/v1/system/integrations', dependencies=[Depends(auth)])
    def integrations():
        return {
            'mode':mode, 'analysis_provider':{'nvidia': 'NVIDIA Kimi K3.1 Pro', 'openrouter': 'OpenRouter ' + getattr(getattr(inference.engine, 'adapter', None), 'model', ''), 'hybrid': ('API: NVIDIA Kimi first, then OpenRouter (free)' if os.environ.get('TRUGVOX_ONLINE_ANALYSIS') == 'api' else 'Local model first, free cloud model for uncertain or serious cases')}.get(inference.provider, 'Local checkpoint'),
            'analysis_configured':inference.enabled, 'analysis_reason':inference.gate if not inference.enabled else None,
            'groq_configured':transcription.enabled, 'supabase_delivery_configured':cloud is not None,
            'google_delivery_configured':bool(worker.enabled and getattr(handler,'google',None)),
            'realtime_status':realtime.status,
        }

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
