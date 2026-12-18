"""Durable analysis of immutable complaint text using a trusted local engine."""
import json
import time
import uuid

from fastapi import Depends, HTTPException

from backend.access import principal, require_record
from backend.intelligence import ModelUnavailable, Prediction

MAX_ATTEMPTS = 5
LEASE_SECONDS = 900
MODEL_GATE = 'Verified local checkpoint and official taxonomy required'


class InferenceWorker:
    def __init__(self, db, queue, engine=None, taxonomy=None, *, clock=time.time, mode="offline", concurrency=1):
        self.db, self.queue, self.engine, self.clock = db, queue, engine, clock
        self.taxonomy = frozenset(taxonomy or ())
        self.mode = mode
        self.gate = MODEL_GATE
        self.enabled = engine is not None and bool(self.taxonomy)
        self.provider = getattr(engine, 'provider', 'local')
        # Remote APIs are slow per call; allow a few parallel leases. The local model stays serial.
        self.concurrency = max(1, int(concurrency)) if self.provider != 'local' else 1
        if self.provider != 'local' and mode != 'online':
            raise ValueError('Cloud analysis is only permitted in online mode')
        # Offline, newest first: a live report is never stuck behind a bulk organizer import (the scan also stops
        # at the first match). Online keeps first-come, first-served.
        self.order = 'DESC' if mode == 'offline' else 'ASC'
        if self.enabled and mode == 'offline' and db is not None:
            # Offline analysis runs only in this process, serially: a lease still marked RUNNING belongs to a
            # previous process that stopped mid-analysis, so make it claimable now instead of after its lease.
            with db() as connection:
                connection.execute("UPDATE jobs SET lease_until=0 WHERE kind='ANALYSIS' AND status='RUNNING'")

    def claim(self, cid=None):
        now = self.clock()
        with self.db() as connection:
            connection.execute('BEGIN IMMEDIATE')
            if cid is not None:
                require_record(connection, cid)
            running = connection.execute("""SELECT count(*) FROM jobs WHERE kind='ANALYSIS'
                AND status='RUNNING' AND lease_until>?""", (now,)).fetchone()[0]
            if running >= self.concurrency:
                return None
            row = connection.execute("""SELECT j.*,c.payload,c.version AS source_version,t.result AS transcript,t.checksum AS transcript_checksum
                FROM jobs j JOIN complaints c ON c.id=j.complaint_id LEFT JOIN transcripts t ON t.complaint_id=c.id
                WHERE j.kind='ANALYSIS' AND (? IS NULL OR j.complaint_id=?)
                  AND (?='offline' OR json_extract(c.payload,'$.intake_source') IS NOT 'organizer_csv')
                  AND (json_extract(c.payload,'$.analysis_source') IS NOT 'transcript' OR t.result IS NOT NULL)
                  AND ((j.status IN ('BLOCKED','PENDING') AND j.next_attempt<=?)
                    OR (j.status='RUNNING' AND j.lease_until<=?))
                ORDER BY j.rowid """ + self.order + " LIMIT 1",
                (cid, cid, self.mode, now, now)).fetchone()
            if row is None:
                return None
            if row['attempts'] >= MAX_ATTEMPTS:
                connection.execute("""UPDATE jobs SET status='FAILED',error=?,lease_token=NULL,lease_until=0
                    WHERE id=?""", ('Analysis retry limit reached', row['id']))
                self._audit(connection, row['complaint_id'], 'FAILED', row['id'], now)
                return None
            lease = str(uuid.uuid4())
            connection.execute("""UPDATE jobs SET status='RUNNING',attempts=attempts+1,error=NULL,
                lease_token=?,lease_until=? WHERE id=?""", (lease, now+LEASE_SECONDS, row['id']))
            return {**dict(row), 'lease_token':lease, 'attempts':row['attempts']+1}

    def run_once(self):
        if not self.enabled:
            return 'DISABLED'
        job = self.claim()
        return self.process(job)[0] if job else 'IDLE'

    def process(self, job):
        prediction = None
        status, error, delay = 'DONE', None, 0
        try:
            payload = json.loads(job['payload'])
            from_transcript = payload.get('analysis_source') == 'transcript'
            original = json.loads(job['transcript'])['text'] if from_transcript else payload['text']
            with_metadata = getattr(self.engine, 'analyze_feedback', None)
            output = with_metadata(original, payload) if with_metadata else self.engine.analyze(original)
        except ModelUnavailable:
            status, error, delay = 'BLOCKED', ('Online analysis provider unavailable' if self.provider != 'local'
                                               else 'Verified local model unavailable'), 60
        except Exception:
            status = 'FAILED' if job['attempts'] >= MAX_ATTEMPTS else 'PENDING'
            error = 'Online analysis failed' if self.provider != 'local' else 'Local inference failed'
            delay = min(300, 5 * 2 ** (job['attempts'] - 1))
        else:
            try:
                data = output.model_dump() if isinstance(output, Prediction) else output
                provider = data.get("provider") if self.provider == "hybrid" else self.provider
                prediction = Prediction.model_validate({**data, "provider": provider, "execution_mode": self.mode})
                prediction.validate_against(original, self.taxonomy)
            except ValueError:
                status, error = 'REVIEW_REQUIRED', 'Prediction failed taxonomy or evidence validation'
            else:
                return self.finish(job, status, prediction=prediction)
        return self.finish(job, status, error=error, delay=delay)

    def finish(self, job, status, *, prediction=None, error=None, delay=0):
        now = self.clock()
        cid = job['complaint_id']
        with self.db() as connection:
            connection.execute('BEGIN IMMEDIATE')
            if principal.get() is not None:
                require_record(connection, cid)
            changed = connection.execute("""UPDATE jobs SET status=?,error=?,next_attempt=?,lease_token=NULL,lease_until=0,
                attempts=attempts-? WHERE id=? AND kind='ANALYSIS' AND status='RUNNING' AND lease_token=? AND lease_until>?""",
                (status, error, now+delay, int(status == 'BLOCKED'), job['id'], job['lease_token'], now))
            if not changed.rowcount:
                return 'LEASE_LOST', None
            if prediction is None:
                self._audit(connection, cid, status, job['id'], now)
                return status, None
            result = prediction.model_dump(exclude_none=True)
            if json.loads(job['payload']).get('analysis_source') == 'transcript':
                result['evidence_source'] = 'generated_transcript'
            encoded = json.dumps(result, sort_keys=True)
            if result.get('owner_department') == 'HR':
                connection.execute('INSERT OR IGNORE INTO prediction_hr_restrictions VALUES(?)', (cid,))
            existing = connection.execute('SELECT id FROM local_predictions WHERE complaint_id=? AND result=?',
                                          (cid, encoded)).fetchone()
            pid = existing[0] if existing else str(uuid.uuid4())
            if not existing:
                connection.execute('INSERT INTO local_predictions VALUES(?,?,?,?)', (pid, cid, encoded, now))
                if (json.loads(job['payload']).get('intake_source') != 'organizer_csv'
                    and (result.get('owner_department') != 'HR' or json.loads(job['payload']).get('sensitive_hr'))):
                    outgoing = {**result, 'kind':'prediction', 'id':pid, 'complaint_id':cid}
                    if result.get('evidence_source') == 'generated_transcript':
                        outgoing.update(evidence_audio_sha256=job['transcript_checksum'],
                                        source_complaint_version=job['source_version'])
                    self.queue.put('prediction:'+pid, outgoing, connection)
            self._audit(connection, cid, status, job['id'], now, pid)
            return status, {'id':pid, 'prediction':result}

    def _audit(self, connection, cid, status, job_id, now, prediction_id=None):
        user = principal.get()
        detail = {'actor':user.id if user else 'inference-worker', 'job_id':job_id}
        if prediction_id:
            detail['prediction_id'] = prediction_id
        connection.execute('INSERT INTO audit(complaint_id,event,detail,created) VALUES(?,?,?,?)',
                           (cid, 'ANALYSIS_'+status, json.dumps(detail), now))


def register_inference(app, db, auth, worker):
    @app.post('/api/v1/complaints/{cid}/predict', dependencies=[Depends(auth)])
    def predict(cid: str):
        with db() as connection:
            require_record(connection, cid)
            if not worker.enabled:
                raise HTTPException(503, worker.gate)
            existing = connection.execute('SELECT id,result FROM local_predictions WHERE complaint_id=? ORDER BY created DESC LIMIT 1',
                                          (cid,)).fetchone()
            if existing:
                return {'id':existing['id'], 'prediction':json.loads(existing['result'])}
        job = worker.claim(cid)
        if not job:
            raise HTTPException(409, 'Analysis is running or waiting for retry or review')
        status, result = worker.process(job)
        if status == 'DONE':
            return result
        if status == 'REVIEW_REQUIRED':
            raise HTTPException(422, 'Prediction failed taxonomy or evidence validation')
        if status == 'LEASE_LOST':
            raise HTTPException(409, 'Analysis lease expired. Check Processing jobs.')
        raise HTTPException(503, 'Analysis unavailable. Check Processing jobs.')
