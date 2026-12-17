"""Leased durable jobs with bounded retries; transports are injected, never implicit."""
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

class DurableQueue:
    def __init__(self, path):
        self.path = path
        with self.connect() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS delivery_jobs(
              id TEXT PRIMARY KEY, key TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
              state TEXT NOT NULL DEFAULT 'PENDING', attempts INTEGER NOT NULL DEFAULT 0,
              due REAL NOT NULL DEFAULT 0, lease_until REAL NOT NULL DEFAULT 0,
              lease_token TEXT, error TEXT)''')

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path, timeout=20)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def put(self, key, payload, connection=None):
        if connection is None:
            with self.connect() as c:
                return self.put(key, payload, c)
        encoded = json.dumps(payload, sort_keys=True)
        connection.execute('INSERT OR IGNORE INTO delivery_jobs(id,key,payload) VALUES(?,?,?)', (str(uuid.uuid4()), key, encoded))
        row = connection.execute('SELECT * FROM delivery_jobs WHERE key=?', (key,)).fetchone()
        if row['payload'] != encoded:
            raise ValueError('Idempotency key payload conflict')
        return row['id']

    def claim(self, now=None, lease_seconds=60, *, workspace=False):
        now = time.time() if now is None else now
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            filters = ""
            if workspace:
                filters = """AND json_extract(j.payload,'$.kind') IN ('incident','prediction','report')
                  AND (json_extract(j.payload,'$.complaint_id') IS NULL OR EXISTS (
                    SELECT 1 FROM cloud_receipts c
                    WHERE c.complaint_id=json_extract(j.payload,'$.complaint_id')
                      AND (json_extract(j.payload,'$.source_complaint_version') IS NULL OR EXISTS (
                        SELECT 1 FROM outbox o WHERE o.id=c.event_id
                          AND o.version>=json_extract(j.payload,'$.source_complaint_version')))))
                  AND NOT EXISTS (SELECT 1 FROM delivery_jobs older
                    WHERE json_extract(older.payload,'$.kind')=json_extract(j.payload,'$.kind')
                      AND json_extract(older.payload,'$.id')=json_extract(j.payload,'$.id')
                      AND older.rowid<j.rowid AND older.state NOT IN ('DONE','SUPERSEDED'))"""
            row = c.execute("""SELECT j.* FROM delivery_jobs j
                WHERE ((j.state='PENDING' AND j.due<=?) OR (j.state='RUNNING' AND j.lease_until<=?))
                """ + filters + " ORDER BY j.due,j.rowid LIMIT 1", (now, now)).fetchone()
            if not row:
                return None
            token = str(uuid.uuid4())
            c.execute("UPDATE delivery_jobs SET state='RUNNING',lease_until=?,lease_token=?,attempts=attempts+1 WHERE id=?", (now + lease_seconds, token, row['id']))
            return dict(c.execute('SELECT * FROM delivery_jobs WHERE id=?', (row['id'],)).fetchone())

    def finish(self, job, error=None, conflict=False, now=None):
        now = time.time() if now is None else now
        state = 'CONFLICT' if conflict else ('FAILED' if error and job['attempts'] >= 8 else 'PENDING' if error else 'DONE')
        delay = min(3600, 5 * 2 ** min(job['attempts'], 10)) if error else 0
        with self.connect() as c:
            changed = c.execute("UPDATE delivery_jobs SET state=?,due=?,error=?,lease_until=0 WHERE id=? AND lease_token=? AND state='RUNNING' AND lease_until>?",
                                (state, now + delay, 'Transport failed; inspect protected worker logs' if error else
                                 'Cloud conflict requires review' if conflict else None, job['id'], job['lease_token'], now))
            if not changed.rowcount:
                raise ValueError('Lease expired or job already reclaimed')
        return state
