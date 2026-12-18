"""Durable Supabase writes for local workspace records."""
import json
import sqlite3
import time
import uuid
from datetime import date, datetime, timezone

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from backend.access import principal
from backend.queue import DurableQueue
from backend.transports import ConflictError


class WorkspaceSync:
    def __init__(self, path, cloud=None, *, results_sheet=None):
        self.queue = DurableQueue(path)
        self.cloud = cloud
        self.results_sheet = results_sheet
        with self.queue.connect() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS local_predictions (
                    id TEXT PRIMARY KEY, complaint_id TEXT NOT NULL REFERENCES complaints(id),
                    result TEXT NOT NULL, created REAL NOT NULL, UNIQUE(complaint_id,result));
                CREATE TABLE IF NOT EXISTS local_regional_reports (
                    id TEXT PRIMARY KEY, region TEXT NOT NULL, period_start TEXT NOT NULL,
                    period_end TEXT NOT NULL, sensitive_hr INTEGER NOT NULL, summary TEXT NOT NULL,
                    created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS incident_cloud_bases (
                    incident_id TEXT PRIMARY KEY REFERENCES incidents(id),
                    local_version INTEGER NOT NULL, cloud_version INTEGER NOT NULL);
            """)

    def incident(self, c, incident_id, *, resolution_id=None, resolution_note=None):
        row = dict(c.execute('SELECT * FROM incidents WHERE id=?', (incident_id,)).fetchone())
        source = c.execute("SELECT json_extract(payload,'$.intake_source') FROM complaints WHERE id=?",
                           (row['complaint_id'],)).fetchone()[0]
        if source == 'organizer_csv':
            return
        key = f"incident:{incident_id}:{row['version']}"
        if resolution_id:
            key += ':resolution:' + resolution_id
        if c.execute('SELECT 1 FROM delivery_jobs WHERE key=?', (key,)).fetchone():
            return
        history = [dict(event) for event in c.execute(
            'SELECT * FROM incident_events WHERE incident_id=? ORDER BY id', (incident_id,))]
        for entry in history:
            entry['id'] = str(uuid.uuid5(uuid.UUID(incident_id), str(entry['id'])))
            entry['created_at'] = datetime.fromtimestamp(entry.pop('created'), timezone.utc).isoformat()
        row['sensitive_hr'] = any(e['department'] == 'HR' for e in history) or row['department'] == 'HR'
        document = {**row, 'kind': 'incident', 'history': history}
        base = c.execute('SELECT local_version,cloud_version FROM incident_cloud_bases WHERE incident_id=?',
                         (incident_id,)).fetchone()
        if base:
            change = dict(history[-1])
            document['expected_cloud_version'] = base['cloud_version'] + row['version'] - base['local_version'] - 1
            document['history'] = [change]
            if resolution_id:
                change['id'] = str(uuid.UUID(resolution_id))
                change['note'] = 'Administrator reconciliation: ' + resolution_note
                change['created_at'] = datetime.now(timezone.utc).isoformat()
        return self.queue.put(key, document, c)

    def run_once(self):
        if self.cloud is None:
            return 'DISABLED'
        job = self.queue.claim(lease_seconds=120, workspace=True)
        if job is None:
            return 'IDLE'
        document = json.loads(job['payload'])
        try:
            document['organization_id'] = self.cloud.organization_id
            if document['kind'] == 'prediction' and self.results_sheet is not None:
                sheet = self.results_sheet
                sheet.require_restricted(sheet.spreadsheet)
                snapshot = result_snapshot(document)
                receipt = sheet.step(job['id'], 'prediction_sheet',
                                     lambda: sheet.sheet_event(job['id'], snapshot, 'PREDICTION'))
                if receipt.get('spreadsheet') != sheet.spreadsheet or receipt.get('tab') != sheet.tab:
                    raise ConflictError('Prediction sheet destination changed after checkpoint')
            if document['kind'] == 'incident' and 'expected_cloud_version' in document:
                result = self.cloud.adapter.reconcile_incident(job['id'], document)
            else:
                result = self.cloud.adapter.write_workspace(job['id'], document['kind'], document)
            if not isinstance(result, dict) or result.get('event_id') != job['id']:
                raise ValueError('Invalid workspace write receipt')
        except ConflictError:
            return self.queue.finish(job, conflict=True)
        except Exception:
            return self.queue.finish(job, error=True)
        return self.queue.finish(job)


RESULT_FIELDS = ('issue_type_id', 'issue_name', 'severity', 'actionable', 'confidence', 'model_version',
                 'owner_department', 'policy_floor', 'execution_mode', 'provider', 'detected_language', 'recommended_action')


def result_snapshot(document):
    snapshot = {key: document[key] for key in RESULT_FIELDS if key in document}
    snapshot.update(id=document['complaint_id'], version=1, prediction_id=document['id'])
    return snapshot


class ResultsSheetWorker:
    """Writes validated model results to the TRUGVOX_Results tab without waiting for Supabase.

    Uses the same delivery job ID and checkpoint step as WorkspaceSync, so a later Supabase
    delivery of the same prediction reuses the row instead of appending a duplicate.
    """

    def __init__(self, path, results_sheet):
        self.path, self.sheet = path, results_sheet
        self.enabled = results_sheet is not None
        if self.enabled:
            with sqlite3.connect(path, timeout=20) as c:
                c.execute('CREATE TABLE IF NOT EXISTS results_sheet_failures(event_id TEXT PRIMARY KEY, retry_after REAL NOT NULL)')

    def run_once(self):
        if not self.enabled:
            return 'DISABLED'
        with sqlite3.connect(self.path, timeout=20) as c:
            row = c.execute("""SELECT j.id, j.payload FROM delivery_jobs j
                WHERE json_extract(j.payload,'$.kind')='prediction'
                  AND NOT EXISTS (SELECT 1 FROM integration_steps s WHERE s.event_id=j.id AND s.step='prediction_sheet')
                  AND j.id NOT IN (SELECT event_id FROM results_sheet_failures WHERE retry_after>?)
                ORDER BY j.rowid LIMIT 1""", (time.time(),)).fetchone()
        if row is None:
            return 'IDLE'
        event_id, document = row[0], json.loads(row[1])
        try:
            self.sheet.require_restricted(self.sheet.spreadsheet)
            self.sheet.step(event_id, 'prediction_sheet',
                            lambda: self.sheet.sheet_event(event_id, result_snapshot(document), 'PREDICTION'))
        except Exception:
            with sqlite3.connect(self.path, timeout=20) as c:
                c.execute('INSERT OR REPLACE INTO results_sheet_failures VALUES(?,?)', (event_id, time.time() + 60))
            return 'RETRY'
        return 'DONE'


class RegionalPublication(BaseModel):
    region: str = Field(min_length=1, max_length=100)
    period_start: date
    period_end: date


def register_publication(app, db, auth, sync):
    @app.post('/api/v1/reports/regional/publications', dependencies=[Depends(auth)], status_code=201)
    def publish_report(body: RegionalPublication):
        user = principal.get()
        if user.stores or (user.regions and body.region not in user.regions):
            raise HTTPException(403, 'Publishing requires access to the full region')
        if body.period_start > body.period_end or body.period_end == date.max:
            raise HTTPException(422, 'Invalid reporting period')
        first = datetime.fromisoformat(str(body.period_start)).replace(tzinfo=timezone.utc).timestamp()
        last = datetime.fromisoformat(str(body.period_end)).replace(tzinfo=timezone.utc).timestamp()+86400
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            predicate = ("json_extract(payload,'$.region')=? AND created>=? AND created<? "
                         "AND json_extract(payload,'$.intake_source') IS NOT 'organizer_csv'")
            args = (body.region, first, last)
            total, reviewed = c.execute('SELECT count(*),count(review) FROM visible_complaints WHERE '+predicate, args).fetchone()
            incidents = c.execute('SELECT count(*) FROM visible_incidents WHERE complaint_id IN (SELECT id FROM visible_complaints WHERE '+predicate+')', args).fetchone()[0]
            summary = dict(total=total, reviewed=reviewed, incidents=incidents)
            encoded = json.dumps(summary, sort_keys=True)
            existing = c.execute("""SELECT id FROM local_regional_reports WHERE region=? AND period_start=?
                AND period_end=? AND sensitive_hr=? AND summary=? LIMIT 1""",
                (body.region, str(body.period_start), str(body.period_end), user.hr_access, encoded)).fetchone()
            if existing:
                return {'id':existing[0], 'summary':summary, 'sensitive_hr':user.hr_access}
            rid = str(uuid.uuid4())
            document = {**body.model_dump(mode='json'), 'kind':'report', 'id':rid,
                        'sensitive_hr':user.hr_access, 'summary':summary}
            c.execute('INSERT INTO local_regional_reports VALUES(?,?,?,?,?,?,?)',
                      (rid, body.region, str(body.period_start), str(body.period_end), user.hr_access, encoded, time.time()))
            sync.queue.put('report:'+rid, document, c)
        return {'id':rid, 'summary':summary, 'sensitive_hr':user.hr_access}

    @app.get('/api/v1/delivery/workspace', dependencies=[Depends(auth)])
    def workspace_status():
        user = principal.get()
        with db() as c:
            rows = c.execute("""SELECT j.id,j.state,j.attempts,j.error,json_extract(j.payload,'$.kind') kind
                FROM delivery_jobs j
                WHERE (json_extract(j.payload,'$.complaint_id') IN (SELECT id FROM visible_complaints)
                  AND (json_extract(j.payload,'$.kind') <> 'incident'
                    OR json_extract(j.payload,'$.id') IN (SELECT id FROM visible_incidents)))
                OR (json_extract(j.payload,'$.kind')='report' AND ? AND
                    json_extract(j.payload,'$.region') IN (
                        SELECT region FROM local_regional_reports
                        WHERE id=json_extract(j.payload,'$.id') AND (NOT sensitive_hr OR ?))
                    AND (? OR json_extract(j.payload,'$.region') IN (SELECT value FROM json_each(?))))
                ORDER BY j.rowid DESC LIMIT 100""",
                (not user.stores, user.hr_access, not user.regions, json.dumps(user.regions))).fetchall()
        return {'enabled':sync.cloud is not None,'events':[dict(row) for row in rows]}


class WorkspaceRetry(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


def register_workspace_retry(app, db, auth):
    """Administrator retry of a prediction or report that Supabase rejected, after the cause was fixed
    (for example a model version that was not yet registered). Incidents use the reconciliation review."""
    @app.post('/api/v1/delivery/workspace/{event_id}/retry', dependencies=[Depends(auth)])
    def retry(event_id: str, body: WorkspaceRetry):
        user = principal.get()
        if user.role != 'admin':
            raise HTTPException(403, 'Administrator access required')
        if not body.note.strip():
            raise HTTPException(422, 'Retry justification required')
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute("SELECT id,payload,state FROM delivery_jobs WHERE id=?", (event_id,)).fetchone()
            if row is None:
                raise HTTPException(404, 'Delivery event not found')
            payload = json.loads(row['payload'])
            if payload.get('kind') not in ('prediction', 'report') or row['state'] not in ('CONFLICT', 'FAILED'):
                raise HTTPException(422, 'Only held prediction or report deliveries can be retried here')
            if payload.get('complaint_id'):
                if not c.execute('SELECT 1 FROM visible_complaints WHERE id=?', (payload['complaint_id'],)).fetchone():
                    raise HTTPException(404, 'Delivery event not found')
                c.execute('INSERT INTO audit(complaint_id,event,detail,created) VALUES(?,?,?,?)',
                          (payload['complaint_id'], 'WORKSPACE_DELIVERY_RETRY',
                           json.dumps({'actor': user.id, 'event_id': event_id, 'note': body.note.strip()}), time.time()))
            c.execute("UPDATE delivery_jobs SET state='PENDING',error=NULL,due=0 WHERE id=?", (event_id,))
        return {'id': event_id, 'state': 'PENDING'}
