"""Online-only durable speech jobs. Original text and audio remain immutable."""
import hashlib
import json
import sqlite3
import time
import uuid
from pathlib import Path
from contextlib import contextmanager
from backend.transports import AmbiguousProviderError, ProviderError
from pydantic import BaseModel, Field, ConfigDict, model_validator

class Segment(BaseModel):
    model_config=ConfigDict(extra='allow',allow_inf_nan=False)
    start:float=Field(ge=0)
    end:float=Field(ge=0)
    text:str|None=None
    @model_validator(mode='after')
    def ordered(self):
        if self.end<self.start:raise ValueError('Invalid segment interval')
        return self

class Transcript(BaseModel):
    text:str=Field(min_length=1,max_length=200000)
    language:str|None=Field(default=None,max_length=100)
    segments:list[Segment]=Field(default_factory=list,max_length=10000)
    model:str=Field(min_length=1,max_length=100)

class TranscriptionWorker:
    def __init__(self,path,adapter=None,*,enabled=False,clock=time.time):
        self.path,self.adapter,self.enabled,self.clock=Path(path),adapter,enabled,clock
        with self.db() as c:
            cols={r[1] for r in c.execute('PRAGMA table_info(jobs)')}
            for name,kind in [('lease_token','TEXT'),('lease_until','REAL NOT NULL DEFAULT 0')]:
                if name not in cols:c.execute(f'ALTER TABLE jobs ADD COLUMN {name} {kind}')
            c.execute('''CREATE TABLE IF NOT EXISTS transcripts(complaint_id TEXT PRIMARY KEY REFERENCES complaints(id),
              checksum TEXT NOT NULL,result TEXT NOT NULL,created REAL NOT NULL)''')
            c.execute("INSERT OR IGNORE INTO jobs(id,complaint_id,kind,status,error) SELECT id||'-transcription',id,'TRANSCRIPTION','BLOCKED','Online transcription not configured' FROM complaints WHERE media IS NOT NULL")

    @contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=20);c.row_factory=sqlite3.Row
        try:
            with c:yield c
        finally:c.close()

    def run_once(self,now=None):
        if not self.enabled or self.adapter is None:return 'DISABLED'
        now=self.clock() if now is None else now
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute("SELECT 1 FROM jobs WHERE kind='TRANSCRIPTION' AND status='RUNNING' AND lease_until>?",(now,)).fetchone():return 'IDLE'
            row=c.execute("""SELECT j.*,c.media,c.checksum FROM jobs j JOIN complaints c ON c.id=j.complaint_id WHERE j.kind='TRANSCRIPTION'
              AND ((j.status IN ('BLOCKED','PENDING') AND j.next_attempt<=? AND j.attempts<8) OR (j.status='RUNNING' AND j.lease_until<=?))
              ORDER BY j.rowid LIMIT 1""",(now,now)).fetchone()
            if not row:return 'IDLE'
            # Groq supplies no durable request idempotency guarantee. Never repeat an uncertain in-flight call.
            if row['status']=='RUNNING':
                c.execute("UPDATE jobs SET status='REVIEW_REQUIRED',error='Interrupted transcription outcome unknown; inspect provider before retry' WHERE id=?",(row['id'],))
                c.execute('INSERT INTO audit(complaint_id,event,detail,created) VALUES(?,?,?,?)',
                    (row['complaint_id'],'TRANSCRIPTION_REVIEW_REQUIRED',json.dumps({'actor':'transcription-worker','job_id':row['id'],'reason':'expired_inflight_request'}),now))
                return 'REVIEW_REQUIRED'
            lease=uuid.uuid4().hex
            c.execute("UPDATE jobs SET status='RUNNING',attempts=attempts+1,lease_token=?,lease_until=? WHERE id=?",(lease,now+120,row['id']))
        state,result,error='DONE',None,None
        try:
            blob=(self.path.parent/'media'/row['media']).read_bytes()
            if hashlib.sha256(blob).hexdigest()!=row['checksum']:raise ValueError('Evidence integrity failure')
            result=self.adapter.transcribe(blob)
            result=Transcript.model_validate(result).model_dump()
            if not isinstance(result.get('text'),str) or not result['text'].strip():raise ValueError('Transcript is empty or invalid')
        except AmbiguousProviderError:
            state,error='REVIEW_REQUIRED','Transcription outcome unknown; inspect provider before retry'
        except ProviderError as exc:
            code=getattr(exc,'status_code',None)
            state='PENDING' if code==429 and row['attempts']+1<8 else 'REVIEW_REQUIRED' if code and code>=500 else 'FAILED'
            error='Provider rate limited; retry scheduled' if state=='PENDING' else 'Transcription provider error; inspect configuration or outcome'
        except Exception:
            state,error='FAILED','Audio integrity or transcript validation failed'
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            changed=c.execute('UPDATE jobs SET status=?,error=?,next_attempt=?,lease_until=0 WHERE id=? AND lease_token=? AND status=\'RUNNING\'',
                (state,error,now+min(3600,5*2**min(row['attempts']+1,10)),row['id'],lease))
            if not changed.rowcount:raise ValueError('Transcription job lease ownership lost')
            if state=='DONE':
                c.execute('INSERT INTO transcripts VALUES(?,?,?,?)',(row['complaint_id'],row['checksum'],json.dumps(result,ensure_ascii=False),now))
                c.execute("UPDATE complaints SET version=version+1,status=CASE WHEN review IS NOT NULL THEN status ELSE 'TRANSCRIBED' END WHERE id=?",(row['complaint_id'],))
                version=c.execute('SELECT version FROM complaints WHERE id=?',(row['complaint_id'],)).fetchone()[0]
                c.execute('INSERT INTO outbox(id,complaint_id,version) VALUES(?,?,?)',(str(uuid.uuid4()),row['complaint_id'],version))
            c.execute('INSERT INTO audit(complaint_id,event,detail,created) VALUES(?,?,?,?)',(row['complaint_id'],'TRANSCRIPTION_'+state,json.dumps({'actor':'transcription-worker','job_id':row['id']}),now))
        return state

def configured_transcription(path):
    import os
    import httpx
    from backend.transports import GroqAdapter
    if os.environ.get('TRUGVOX_TRANSCRIPTION_ENABLED')!='1' or os.environ.get('GROQ_FREE_QUOTA_CONFIRMED')!='1' or not os.environ.get('GROQ_API_KEY'):
        return TranscriptionWorker(path)
    client=httpx.Client(timeout=60,follow_redirects=False)
    worker=TranscriptionWorker(path,GroqAdapter(client,os.environ['GROQ_API_KEY'],enabled=True),enabled=True)
    worker.client=client
    return worker
