"""Local operational workflows, independent of models and cloud credentials."""
import csv
import hashlib
import io
import json
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import Literal

from fastapi import Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from backend.access import require_intake, require_hr

STATES = ['DETECTED', 'ASSIGNED', 'ACKNOWLEDGED', 'INVESTIGATING', 'ACTION_TAKEN', 'VERIFIED', 'RESOLVED']

class IncidentCreate(BaseModel):
    complaint_id: str
    title: str = Field(min_length=1, max_length=200)
    department: Literal['Store Ops', 'HR', 'Supply Chain', 'Merchandising', 'Digital']
    note: str = Field(min_length=1, max_length=5000)

class IncidentUpdate(BaseModel):
    version: int = Field(ge=1)
    state: Literal['DETECTED', 'ASSIGNED', 'ACKNOWLEDGED', 'INVESTIGATING', 'ACTION_TAKEN', 'VERIFIED', 'RESOLVED', 'DISMISSED']
    department: Literal['Store Ops', 'HR', 'Supply Chain', 'Merchandising', 'Digital']
    note: str = Field(min_length=1, max_length=5000)

def register(app, db, auth, event, public, data, intake_model, submit, workspace_sync):
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS incidents(
          id TEXT PRIMARY KEY, complaint_id TEXT NOT NULL REFERENCES complaints(id),
          title TEXT NOT NULL, department TEXT NOT NULL, state TEXT NOT NULL,
          version INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL, updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS incident_events(
          id INTEGER PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incidents(id),
          state TEXT NOT NULL, department TEXT NOT NULL, note TEXT NOT NULL, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS jobs(
          id TEXT PRIMARY KEY, complaint_id TEXT NOT NULL REFERENCES complaints(id),
          kind TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'BLOCKED',
          attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
          error TEXT, UNIQUE(complaint_id,kind));
        INSERT OR IGNORE INTO jobs(id,complaint_id,kind,status,error)
          SELECT id || '-analysis', id, 'ANALYSIS','BLOCKED','Verified model unavailable' FROM complaints;
        CREATE TRIGGER IF NOT EXISTS queue_analysis AFTER INSERT ON complaints BEGIN
          INSERT OR IGNORE INTO jobs(id,complaint_id,kind,status,error)
            VALUES(NEW.id || '-analysis',NEW.id,'ANALYSIS','BLOCKED','Verified model unavailable');
        END;
        CREATE TRIGGER IF NOT EXISTS queue_transcription AFTER UPDATE OF media ON complaints
          WHEN NEW.media IS NOT NULL BEGIN
          INSERT OR IGNORE INTO jobs(id,complaint_id,kind,status,error)
            VALUES(NEW.id || '-transcription',NEW.id,'TRANSCRIPTION','BLOCKED','Online transcription not configured');
        END;
        ''')
        c.execute('BEGIN IMMEDIATE')
        for row in c.execute('SELECT id FROM incidents'):
            workspace_sync.incident(c, row['id'])

    @app.get('/api/v1/search', dependencies=[Depends(auth)])
    def search(q: str = '', store: str = '', region: str = '', review: str = '', channel: Literal['','online','in_app','staff','call_centre'] = '', offset: int = 0, limit: int = 100):
        if offset < 0 or not 1 <= limit <= 500:
            raise HTTPException(422, 'Invalid pagination')
        clauses, args = [], []
        if q:
            clauses.append("instr(lower(json_extract(payload,'$.text')), lower(?)) > 0")
            args.append(q)
        for field, value in [('store_id', store), ('region', region), ('channel', channel)]:
            if value:
                clauses.append(f"json_extract(payload,'$.{field}')=?")
                args.append(value)
        if review == 'pending':
            clauses.append('review IS NULL')
        if review == 'critical':
            clauses.append("json_extract(review,'$.severity')='critical'")
        where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
        with db() as c:
            total = c.execute('SELECT count(*) FROM visible_complaints' + where, args).fetchone()[0]
            rows = c.execute('SELECT *, EXISTS(SELECT 1 FROM local_predictions p WHERE p.complaint_id=visible_complaints.id) AS analyzed '
                             'FROM visible_complaints' + where + ' ORDER BY created DESC LIMIT ? OFFSET ?', [*args, limit, offset])
            return {'total': total, 'items': [public(r) for r in rows], 'offset': offset}

    @app.get('/api/v1/operations/analytics', dependencies=[Depends(auth)])
    def analytics():
        groups = {k: Counter() for k in ['stores', 'regions', 'channels', 'languages', 'severity', 'departments', 'weeks']}
        actionable, reviewed = 0, 0
        with db() as c:
            for row in c.execute('SELECT * FROM visible_complaints'):
                p = json.loads(row['payload'])
                for key, field in [('stores', 'store_id'), ('regions', 'region'), ('channels', 'channel'), ('languages', 'language')]:
                    groups[key][p.get(field) or 'Unknown'] += 1
                week = datetime.fromtimestamp(row['created'], timezone.utc).strftime('%G-W%V')
                groups['weeks'][week] += 1
                if row['review']:
                    r = json.loads(row['review'])
                    reviewed += 1
                    actionable += int(r['actionable'])
                    groups['severity'][r['severity']] += 1
                    groups['departments'][r['department']] += 1
            states = dict(c.execute('SELECT state,count(*) FROM visible_incidents GROUP BY state').fetchall())
        return {**{k: dict(v) for k, v in groups.items()}, 'incident_states': states,
                'reviewed': reviewed, 'actionable_reviewed': actionable,
                'basis': 'Receipt time in UTC; severity, actionability and departments are human reviewed only'}

    @app.get('/api/v1/reports/regional', dependencies=[Depends(auth)])
    def regional(region: str, from_date: str = '', to_date: str = ''):
        clauses, args = ["json_extract(payload,'$.region')=?"], [region]
        try:
            for value, op, extra in [(from_date, '>=', 0), (to_date, '<', 86400)]:
                if value:
                    stamp = datetime.strptime(value, '%Y-%m-%d').replace(tzinfo=timezone.utc).timestamp() + extra
                    clauses.append('created' + op + '?')
                    args.append(stamp)
            if from_date and to_date and from_date > to_date:
                raise ValueError('Date range reversed')
        except ValueError as exc:
            raise HTTPException(422, 'Use a valid ascending YYYY-MM-DD date range') from exc
        where = ' AND '.join(clauses)
        with db() as c:
            total = c.execute('SELECT count(*) FROM visible_complaints WHERE ' + where, args).fetchone()[0]
            reviewed = c.execute('SELECT count(*) FROM visible_complaints WHERE ' + where + ' AND review IS NOT NULL', args).fetchone()[0]
            incident_count = c.execute('SELECT count(*) FROM visible_incidents WHERE complaint_id IN (SELECT id FROM visible_complaints WHERE '+where+')', args).fetchone()[0]
            evidence = []
            for row in c.execute('SELECT * FROM visible_complaints WHERE ' + where + ' ORDER BY created DESC LIMIT 50', args):
                p = json.loads(row['payload'])
                r = json.loads(row['review']) if row['review'] else {}
                evidence.append({'id': row['id'], 'store': p['store_id'], 'text': p['text'], 'severity': r.get('severity'), 'department': r.get('department')})
        return {'total': total, 'reviewed': reviewed, 'incidents': incident_count, 'evidence': evidence}

    @app.post('/api/v1/incidents', dependencies=[Depends(auth)], status_code=201)
    def create_incident(body: IncidentCreate):
        require_hr(body.department)
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if not c.execute('SELECT 1 FROM visible_complaints WHERE id=?', (body.complaint_id,)).fetchone():
                raise HTTPException(404, 'Evidence complaint not found')
            cid, now = str(uuid.uuid4()), time.time()
            c.execute('INSERT INTO incidents(id,complaint_id,title,department,state,created,updated) VALUES(?,?,?,?,?,?,?)',
                      (cid, body.complaint_id, body.title, body.department, 'DETECTED', now, now))
            c.execute('INSERT INTO incident_events(incident_id,state,department,note,created) VALUES(?,?,?,?,?)',
                      (cid, 'DETECTED', body.department, body.note, now))
            event(c, body.complaint_id, 'INCIDENT_CREATED', {'incident_id': cid, 'note': body.note})
            workspace_sync.incident(c, cid)
        return {'id': cid, 'state': 'DETECTED', 'version': 1}

    @app.get('/api/v1/incidents', dependencies=[Depends(auth)])
    def incidents():
        with db() as c:
            return [dict(r) for r in c.execute('SELECT * FROM visible_incidents ORDER BY updated DESC LIMIT 500')]

    @app.get('/api/v1/incidents/{iid}', dependencies=[Depends(auth)])
    def incident(iid: str):
        with db() as c:
            row = c.execute('SELECT * FROM visible_incidents WHERE id=?', (iid,)).fetchone()
            if not row:
                raise HTTPException(404, 'Incident not found')
            return {**dict(row), 'history': [dict(r) for r in c.execute('SELECT * FROM incident_events WHERE incident_id=? ORDER BY id', (iid,))]}

    @app.patch('/api/v1/incidents/{iid}', dependencies=[Depends(auth)])
    def update_incident(iid: str, body: IncidentUpdate):
        require_hr(body.department)
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT * FROM visible_incidents WHERE id=?', (iid,)).fetchone()
            if not row:
                raise HTTPException(404, 'Incident not found')
            previous = row['state']
            allowed = {previous, 'DISMISSED'}
            if previous in ('RESOLVED', 'DISMISSED'):
                allowed.add('INVESTIGATING')
            elif previous in STATES:
                allowed.add(STATES[min(STATES.index(previous) + 1, len(STATES) - 1)])
            if body.state not in allowed:
                raise HTTPException(422, 'Follow lifecycle in order; reopen closed incidents into INVESTIGATING')
            changed = c.execute('UPDATE incidents SET state=?,department=?,version=version+1,updated=? WHERE id=? AND version=?',
                                (body.state, body.department, time.time(), iid, body.version))
            if not changed.rowcount:
                raise HTTPException(409, 'Stale incident version; reload')
            c.execute('INSERT INTO incident_events(incident_id,state,department,note,created) VALUES(?,?,?,?,?)',
                      (iid, body.state, body.department, body.note, time.time()))
            event(c, row['complaint_id'], 'INCIDENT_UPDATED', {'incident_id': iid, **body.model_dump()})
            workspace_sync.incident(c, iid)
        return incident(iid)

    @app.get('/api/v1/jobs', dependencies=[Depends(auth)])
    def jobs():
        with db() as c:
            return [dict(r) for r in c.execute('SELECT * FROM visible_jobs ORDER BY rowid DESC LIMIT 500')]

    @app.post('/api/v1/import/csv', dependencies=[Depends(auth)])
    async def import_csv(file: UploadFile = File(...)):
        raw = await file.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise HTTPException(413, 'CSV limit is 2 MiB')
        try:
            reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
            fields = ['text', 'store_id', 'region', 'channel']
            if not reader.fieldnames or not set(fields) <= set(reader.fieldnames):
                raise ValueError('Required columns: text,store_id,region,channel; optional language')
            rows = list(reader)
            if not 1 <= len(rows) <= 1000:
                raise ValueError('Import requires 1–1000 rows')
            # Validate entire file before inserting anything.
            validated = [intake_model(**{k: r.get(k) for k in fields}, language=r.get('language') or None) for r in rows]
            if any(not r.text.strip() for r in validated):
                raise ValueError('Blank complaint text')
            for row in validated:
                require_intake(row)
        except (UnicodeError, ValueError, csv.Error) as exc:
            raise HTTPException(422, str(exc)) from exc
        digest = hashlib.sha256(raw).hexdigest()
        ids = [submit(row, f'csv:{digest}:{i}')['id'] for i, row in enumerate(validated)]
        return {'rows': len(ids), 'ids': ids, 'sha256': digest, 'duplicate_policy': 'Identical files replay the same IDs'}

    @app.get('/api/v1/complaints/{cid}/media', dependencies=[Depends(auth)])
    def media(cid: str):
        from fastapi.responses import FileResponse
        with db() as c:
            row = c.execute('SELECT media,checksum FROM visible_complaints WHERE id=?', (cid,)).fetchone()
        if not row or not row['media']:
            raise HTTPException(404, 'No audio attached')
        path = data / 'media' / row['media']
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != row['checksum']:
            raise HTTPException(409, 'Audio missing or checksum mismatch')
        return FileResponse(path, media_type='audio/wav')
