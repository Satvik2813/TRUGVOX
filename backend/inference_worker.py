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
    def __init__(self, db, queue, engine=None, taxonomy=None, *, clock=time.time):
        self.db, self.queue, self.engine, self.clock = db, queue, engine, clock
        self.taxonomy = frozenset(taxonomy or ())
        self.enabled = engine is not None and bool(self.taxonomy)

    def claim(self, cid=None):
        now = self.clock()
        with self.db() as connection:
            connection.execute('BEGIN IMMEDIATE')
            if cid is not None:
                require_record(connection, cid)
            if connection.execute("""SELECT 1 FROM jobs WHERE kind='ANALYSIS'
                AND status='RUNNING' AND lease_until>? LIMIT 1""", (now,)).fetchone():
                return None
            row = connection.execute("""SELECT j.*,c.payload FROM jobs j JOIN complaints c ON c.id=j.complaint_id
                WHERE j.kind='ANALYSIS' AND (? IS NULL OR j.complaint_id=?)
                  AND ((j.status IN ('BLOCKED','PENDING') AND j.next_attempt<=?)
                    OR (j.status='RUNNING' AND j.lease_until<=?))
                ORDER BY j.rowid LIMIT 1""", (cid, cid, now, now)).fetchone()
            if row is None:
                return None
            if row['attempts'] >= MAX_ATTEMPTS:
                connection.execute("""UPDATE jobs SET status='FAILED',error=?,lease_token=NULL,lease_until=0
                    WHERE id=?""", ('Local inference retry limit reached', row['id']))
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
            original = json.loads(job['payload'])['text']
            output = self.engine.analyze(original)
        except ModelUnavailable:
            status, error, delay = 'BLOCKED', 'Verified local model unavailable', 60
        except Exception:
            status = 'FAILED' if job['attempts'] >= MAX_ATTEMPTS else 'PENDING'
            error = 'Local inference failed'
            delay = min(300, 5 * 2 ** (job['attempts'] - 1))
        else:
            try:
                data = output.model_dump() if isinstance(output, Prediction) else output
                prediction = Prediction.model_validate(data).validate_against(original, self.taxonomy)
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
            result = prediction.model_dump()
            encoded = json.dumps(result, sort_keys=True)
            existing = connection.execute('SELECT id FROM local_predictions WHERE complaint_id=? AND result=?',
                                          (cid, encoded)).fetchone()
            pid = existing[0] if existing else str(uuid.uuid4())
            if not existing:
                connection.execute('INSERT INTO local_predictions VALUES(?,?,?,?)', (pid, cid, encoded, now))
                self.queue.put('prediction:'+pid, {**result, 'kind':'prediction', 'id':pid, 'complaint_id':cid}, connection)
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
                raise HTTPException(503, MODEL_GATE)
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
        raise HTTPException(503, 'Local analysis unavailable. Check Processing jobs.')
