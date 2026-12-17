"""Transactional outbox delivery with immutable snapshots, leases and conflict isolation."""
import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from backend.transports import CloudVersionConflict, ConflictError

class DeliveryWorker:
    def __init__(self, path, handler=None, *, enabled=False):
        self.path, self.handler, self.enabled = path, handler, enabled
        with self.db() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS staff_images(
                complaint_id TEXT PRIMARY KEY REFERENCES complaints(id),
                content BLOB NOT NULL, mime TEXT NOT NULL, sha256 TEXT NOT NULL)""")
            columns = {r[1] for r in c.execute('PRAGMA table_info(outbox)')}
            for name, sql_type in [('snapshot', 'TEXT'), ('lease_token', 'TEXT'), ('lease_until', 'REAL NOT NULL DEFAULT 0'),
                                   ('receipt', 'TEXT')]:
                if name not in columns:
                    c.execute(f'ALTER TABLE outbox ADD COLUMN {name} {sql_type}')
            c.execute('''CREATE TABLE IF NOT EXISTS cloud_receipts(
              complaint_id TEXT PRIMARY KEY, remote_version INTEGER NOT NULL, event_id TEXT NOT NULL)''')
            c.execute('''CREATE TABLE IF NOT EXISTS transcripts(complaint_id TEXT PRIMARY KEY REFERENCES complaints(id),
              checksum TEXT NOT NULL,result TEXT NOT NULL,created REAL NOT NULL)''')
            # Historical events predate snapshots. Never fabricate their historical contents.
            c.execute("UPDATE outbox SET status='SUPERSEDED',error='Legacy event has no historical snapshot' WHERE snapshot IS NULL AND version<>(SELECT version FROM complaints WHERE id=complaint_id)")
            c.execute('''UPDATE outbox SET snapshot=(SELECT json_object(
              'id',c.id,'version',c.version,'payload',json(c.payload),'review',json(c.review),
              'status',c.status,'media',c.media,'checksum',c.checksum) FROM complaints c WHERE c.id=complaint_id)
              WHERE snapshot IS NULL AND version=(SELECT version FROM complaints WHERE id=complaint_id)''')
            c.executescript('''
            BEGIN IMMEDIATE;
            DROP TRIGGER IF EXISTS snapshot_outbox;
            CREATE TRIGGER snapshot_outbox AFTER INSERT ON outbox BEGIN
              UPDATE outbox SET snapshot=(SELECT json_object('id',c.id,'version',c.version,
                'payload',json(c.payload),'review',json(c.review),'status',c.status,
                'media',c.media,'checksum',c.checksum,
                'image',json((SELECT json_object('mime',mime,'sha256',sha256) FROM staff_images WHERE complaint_id=c.id)),
                'transcript',json((SELECT result FROM transcripts WHERE complaint_id=c.id))) FROM complaints c WHERE c.id=NEW.complaint_id)
              WHERE id=NEW.id;
            END;
            CREATE TRIGGER IF NOT EXISTS immutable_snapshot BEFORE UPDATE OF snapshot ON outbox
              WHEN OLD.snapshot IS NOT NULL AND NEW.snapshot IS NOT OLD.snapshot BEGIN
              SELECT RAISE(ABORT,'Outbox snapshot is immutable');
            END;
            COMMIT;
            ''')

    @contextmanager
    def db(self):
        c = sqlite3.connect(self.path, timeout=20)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def claim(self, now):
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            # One in-flight writer per database serializes non-atomic Google transports too.
            if c.execute("SELECT 1 FROM outbox WHERE status='RUNNING' AND lease_until>?", (now,)).fetchone():
                return None
            row = c.execute('''SELECT o.* FROM outbox o WHERE
              ((o.status='PENDING' AND o.next_attempt<=?) OR (o.status='RUNNING' AND o.lease_until<=?))
              AND o.snapshot IS NOT NULL AND NOT EXISTS(SELECT 1 FROM outbox older
                WHERE older.complaint_id=o.complaint_id AND older.version<o.version
                AND older.status NOT IN ('DONE','SUPERSEDED'))
              ORDER BY o.rowid LIMIT 1''', (now, now)).fetchone()
            if not row:
                return None
            lease = uuid.uuid4().hex
            c.execute("UPDATE outbox SET status='RUNNING',attempts=attempts+1,lease_token=?,lease_until=? WHERE id=?",
                      (lease, now + 120, row['id']))
            job = dict(c.execute('SELECT * FROM outbox WHERE id=?', (row['id'],)).fetchone())
            receipt = c.execute('SELECT remote_version FROM cloud_receipts WHERE complaint_id=?', (row['complaint_id'],)).fetchone()
            job['expected_remote_version'] = receipt[0] if receipt else 0
            return job

    def complete(self, job, state, receipt=None, now=None):
        now = time.time() if now is None else now
        delay = min(3600, 5 * 2 ** min(job['attempts'], 10))
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            r = c.execute("UPDATE outbox SET status=?,receipt=?,error=?,next_attempt=?,lease_until=0 WHERE id=? AND status='RUNNING' AND lease_token=? AND lease_until>?",
                          (state, json.dumps(receipt) if receipt else None,
                           None if state == 'DONE' else 'Delivery conflict; review required' if state == 'CONFLICT' else 'Delivery failed; retry scheduled' if state == 'PENDING' else 'Delivery retry limit reached',
                           now + delay, job['id'], job['lease_token'], now))
            if not r.rowcount:
                raise ValueError('Delivery lease expired or was reclaimed')
            if state == 'DONE' and receipt.get('provider')!='google':
                c.execute('INSERT INTO cloud_receipts VALUES(?,?,?) ON CONFLICT(complaint_id) DO UPDATE SET remote_version=excluded.remote_version,event_id=excluded.event_id',
                          (job['complaint_id'], receipt['version'], job['id']))
            c.execute('INSERT INTO audit(complaint_id,event,detail,created) VALUES(?,?,?,?)',
                      (job['complaint_id'], 'DELIVERY_' + state, json.dumps({'event_id': job['id'], 'actor': 'delivery-worker'}), now))

    def run_once(self, now=None):
        if not self.enabled or self.handler is None:
            return 'DISABLED'
        explicit_clock = now
        now = time.time() if now is None else now
        job = self.claim(now)
        if not job:
            return 'IDLE'
        try:
            receipt = self.handler(job['id'], json.loads(job['snapshot']), job['expected_remote_version'])
            if not isinstance(receipt, dict) or not isinstance(receipt.get('version'), int) or receipt['version'] <= job['expected_remote_version']:
                raise ValueError('Invalid delivery receipt')
        except ConflictError as exc:
            state = 'CONFLICT'
            receipt = {'kind': 'supabase_version' if isinstance(exc, CloudVersionConflict) else 'provider',
                       'decision_id': uuid.uuid4().hex}
        except Exception:
            # No provider body, credential or complaint content enters error diagnostics.
            state, receipt = ('FAILED' if job['attempts'] >= 8 else 'PENDING'), None
        else:
            state = 'DONE'
        self.complete(job, state, receipt, now=now if explicit_clock is not None else time.time())
        return state

def configured_worker(path):
    import os
    import httpx
    from backend.transports import SupabaseAdapter
    from backend.provider_session import ProviderSession
    from pathlib import Path
    if os.environ.get('TRUGVOX_SYNC_ENABLED') != '1':
        return DeliveryWorker(path)
    names = ['SUPABASE_URL', 'SUPABASE_ANON_KEY', 'TRUGVOX_ORGANIZATION_ID']
    session_file = Path(path).with_name('provider-sessions.db')
    supabase_refresh = os.environ.get('SUPABASE_REFRESH_TOKEN')
    supabase_access = os.environ.get('SUPABASE_USER_TOKEN', '')
    client = httpx.Client(timeout=30, follow_redirects=False)
    handler=None
    if all(os.environ.get(name) for name in names) and (supabase_access or supabase_refresh):
        try:
            uuid.UUID(os.environ['TRUGVOX_ORGANIZATION_ID'])
            adapter=SupabaseAdapter(client,os.environ['SUPABASE_URL'],os.environ['SUPABASE_ANON_KEY'],supabase_access,enabled=True)
            if supabase_refresh:
                adapter.session = ProviderSession(session_file, client, adapter.url+'/auth/v1/token',
                                                  supabase_refresh, supabase_access,
                                                  headers={'apikey': os.environ['SUPABASE_ANON_KEY']})
            handler=SupabaseDelivery(adapter,os.environ['TRUGVOX_ORGANIZATION_ID'])
        except ValueError:pass
    if os.environ.get('TRUGVOX_GOOGLE_DELIVERY_ENABLED')=='1':
        required=['GOOGLE_DRIVE_FOLDER_ID','GOOGLE_SPREADSHEET_ID']
        google_access = os.environ.get('GOOGLE_ACCESS_TOKEN', '')
        google_refresh = os.environ.get('GOOGLE_REFRESH_TOKEN')
        google_form = {k: os.environ.get('GOOGLE_'+k.upper()) for k in ('client_id','client_secret')}
        can_refresh = google_refresh and all(google_form.values())
        if not all(os.environ.get(name) for name in required) or not (google_access or can_refresh):
            client.close();return DeliveryWorker(path)
        from backend.google_delivery import GoogleDelivery,GooglePipeline
        from backend.transports import GoogleAdapter
        google_adapter = GoogleAdapter(client, google_access, enabled=True)
        if can_refresh:
            google_adapter.session = ProviderSession(session_file, client, 'https://oauth2.googleapis.com/token',
                                                     google_refresh, google_access, form=google_form)
        google=GoogleDelivery(path,google_adapter,os.environ['GOOGLE_SPREADSHEET_ID'],os.environ['GOOGLE_DRIVE_FOLDER_ID'])
        handler=GooglePipeline(google,handler)
    worker = DeliveryWorker(path,handler,enabled=handler is not None)
    worker.client = client
    return worker

class SupabaseDelivery:
    def __init__(self, adapter, organization_id):
        self.adapter, self.organization_id = adapter, organization_id

    def __call__(self, event_id, snapshot, expected_version):
        p = snapshot['payload']
        document = {'organization_id': self.organization_id, 'store_id': p['store_id'], 'region': p['region'],
                    'original_text': p['text'], 'sensitive_hr': p.get('sensitive_hr', False),
                    'event_id': event_id, 'local_version': snapshot['version'], 'source_payload': p,
                    'local_review': snapshot['review'], 'status': snapshot['status'], 'audio_checksum': snapshot['checksum']}
        document['transcript']=snapshot.get('transcript')
        if snapshot.get('image'):
            document['image'] = snapshot['image']
        try:
            result = self.adapter.compare_and_swap(snapshot['id'], expected_version, document)
        except ConflictError:
            # Recover a response lost after a successful RPC without overwriting another edit.
            remote = self.adapter.get_complaint(snapshot['id'])
            if not remote or remote.get('payload') != document:
                raise CloudVersionConflict('Cloud record differs from the queued event') from None
            result = remote
        return {'version': result['version'], 'event_id': event_id}
