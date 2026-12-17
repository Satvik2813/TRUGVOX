import hashlib
import io
import json
import sqlite3
import wave
from urllib.parse import unquote
import httpx
import pytest
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.google_delivery import GoogleDelivery, GooglePipeline, HEADERS
from backend.delivery import DeliveryWorker
from backend.transports import GoogleAdapter, GroqAdapter, ConflictError, ProviderError
from backend.transcription import TranscriptionWorker
from tests.test_offline import AUTH, PAYLOAD, submit

def recording():
    stream=io.BytesIO()
    with wave.open(stream,'wb') as w:
        w.setparams((1,2,16000,0,'NONE','not compressed'));w.writeframes(b'\x01\x00'*160)
    return stream.getvalue()

def audio_case(tmp_path):
    app=create_app(tmp_path,'test-token');c=TestClient(app);cid=submit(c).json()['id']
    assert c.post(f'/api/v1/complaints/{cid}/audio',headers=AUTH,files={'file':('a.wav',recording())}).status_code==200
    return app,c,cid

class GoogleServer:
    def __init__(self,content=b'',interrupt=False):
        self.rows={1:HEADERS};self.content=content;self.uploaded=b'';self.complete=False;self.interrupt=interrupt
        self.generated=0;self.sheet_writes=0;self.sessions=0
    def __call__(self,r):
        path=unquote(r.url.path)
        if path.endswith('/permissions'):
            return httpx.Response(200,json={'permissions':[{'type':'user'}]})
        if path.endswith('/generateIds'):
            self.generated+=1;return httpx.Response(200,json={'ids':['stable-file']})
        if path=='/drive/v3/files/stable-file':
            return httpx.Response(200,json={'id':'stable-file','parents':['folder'],'appProperties':{'sha256':hashlib.sha256(self.content).hexdigest()},'md5Checksum':hashlib.md5(self.content).hexdigest()}) if self.complete else httpx.Response(404)
        if path=='/upload/drive/v3/files':
            self.sessions+=1;return httpx.Response(200,headers={'Location':'https://www.googleapis.com/resumable/session'})
        if path=='/resumable/session':
            if r.headers.get('Content-Range','').startswith('bytes */'):
                return httpx.Response(308,headers={'Range':f'bytes=0-{len(self.uploaded)-1}'})
            self.uploaded+=r.content
            if len(self.uploaded)==len(self.content):
                self.complete=True
                if self.interrupt:
                    self.interrupt=False;raise httpx.ReadTimeout('response lost',request=r)
                return httpx.Response(200,json={'id':'stable-file'})
            return httpx.Response(308,headers={'Range':f'bytes=0-{len(self.uploaded)-1}'})
        if '/values/' in path:
            a1=path.split('/values/')[1]
            if a1.endswith('A:E'):
                return httpx.Response(200,json={'values':[self.rows.get(i,[]) for i in range(1,max(self.rows)+1)]})
            number=int(a1.split('!A')[1].split(':')[0])
            if r.method=='PUT':
                self.sheet_writes+=1;self.rows[number]=json.loads(r.content)['values'][0]
                return httpx.Response(200,json={'updatedRows':1})
            return httpx.Response(200,json={'values':[self.rows[number]] if number in self.rows else []})
        if path=='/v4/spreadsheets/sheet':
            return httpx.Response(200,json={'sheets':[{'properties':{'title':title,'sheetId':id,'gridProperties':{'rowCount':1000}}}
                for id,title in enumerate(['TRUGVOX_Events','TRUGVOX_Results'],1)]})
        raise AssertionError((r.method,str(r.url)))

def test_reserved_sheet_replay_and_human_edit_conflict(tmp_path):
    c=TestClient(create_app(tmp_path,'test-token'));cid=submit(c).json()['id']
    server=GoogleServer()
    with httpx.Client(transport=httpx.MockTransport(server)) as client:
        g=GoogleDelivery(tmp_path/'trugvox.db',GoogleAdapter(client,'token',enabled=True),'sheet','folder')
        document={'id':cid,'version':1,'payload':{'text':'=untrusted'}}
        assert g.sheet_event('event',document)['row']==2
        assert g.sheet_event('event',document)['row']==2 and server.sheet_writes==1
        server.rows[2][4]='human edit'
        with pytest.raises(ConflictError):g.sheet_event('event',document)
        assert server.sheet_writes==1
        server.rows[1]=['Other owner header']
        with pytest.raises(ConflictError):g.sheet_event('another',document)

def test_resumable_upload_lost_response_recovers_file_id(tmp_path):
    create_app(tmp_path,'test-token')
    content=b'a'*(2*1024*1024+100)
    (tmp_path/'media'/'audio.wav').write_bytes(content)
    server=GoogleServer(content,interrupt=True)
    snapshot={'id':'cid','media':'audio.wav','checksum':hashlib.sha256(content).hexdigest()}
    with httpx.Client(transport=httpx.MockTransport(server)) as client:
        g=GoogleDelivery(tmp_path/'trugvox.db',GoogleAdapter(client,'token',enabled=True),'sheet','folder')
        with pytest.raises(ProviderError):g.upload(snapshot)
        # Recreate delivery object to simulate application restart after remote completion.
        g=GoogleDelivery(tmp_path/'trugvox.db',GoogleAdapter(client,'token',enabled=True),'sheet','folder')
        assert g.upload(snapshot)['file_id']=='stable-file'
        assert server.generated==server.sessions==1 and server.uploaded==content

def test_partial_upload_resumes_from_provider_offset(tmp_path):
    create_app(tmp_path,'test-token');content=b'b'*(2*1024*1024+30)
    (tmp_path/'media'/'audio.wav').write_bytes(content)
    class Interrupted(GoogleServer):
        once=True
        def __call__(self,r):
            if r.url.path=='/resumable/session' and len(self.uploaded)==1024*1024 and not r.headers.get('Content-Range','').startswith('bytes */') and self.once:
                self.once=False;raise httpx.ConnectError('interrupted',request=r)
            return super().__call__(r)
    server=Interrupted(content);snapshot={'id':'cid','media':'audio.wav','checksum':hashlib.sha256(content).hexdigest()}
    with httpx.Client(transport=httpx.MockTransport(server)) as client:
        g=GoogleDelivery(tmp_path/'trugvox.db',GoogleAdapter(client,'token',enabled=True),'sheet','folder')
        with pytest.raises(ProviderError):g.upload(snapshot)
        assert len(server.uploaded)==1024*1024
        assert g.upload(snapshot)['file_id']=='stable-file'
        assert server.uploaded==content and server.sessions==1

def test_sheet_lost_write_response_is_reconciled_without_duplicate(tmp_path):
    create_app(tmp_path,'test-token')
    class Lost(GoogleServer):
        once=True
        def __call__(self,r):
            result=super().__call__(r)
            if '/values/' in r.url.path and r.method=='PUT' and self.once:
                self.once=False;raise httpx.ReadTimeout('write response lost',request=r)
            return result
    server=Lost()
    with httpx.Client(transport=httpx.MockTransport(server)) as client:
        g=GoogleDelivery(tmp_path/'trugvox.db',GoogleAdapter(client,'key',enabled=True),'sheet','folder')
        doc={'id':'cid','version':1}
        with pytest.raises(ProviderError):g.sheet_event('evt',doc)
        assert g.sheet_event('evt',doc)['row']==2 and server.sheet_writes==1

def test_pipeline_checkpoints_prevent_repeating_google_when_cloud_retries(tmp_path):
    c=TestClient(create_app(tmp_path,'test-token'));submit(c)
    server=GoogleServer();count=[]
    def cloud(*args):
        count.append(1)
        if len(count)==1:raise ProviderError('Cloud unavailable')
        return {'version':1}
    with httpx.Client(transport=httpx.MockTransport(server)) as client:
        g=GoogleDelivery(tmp_path/'trugvox.db',GoogleAdapter(client,'token',enabled=True),'sheet','folder')
        worker=DeliveryWorker(tmp_path/'trugvox.db',GooglePipeline(g,cloud),enabled=True)
        assert worker.run_once(now=1)=='PENDING'
        assert worker.run_once(now=100)=='DONE'
        assert server.sheet_writes==1

def test_transcription_preserves_evidence_review_and_enqueues_result(tmp_path):
    app,c,cid=audio_case(tmp_path)
    c.post(f'/api/v1/complaints/{cid}/review',headers=AUTH,json={'version':2,'severity':'high','department':'Digital','actionable':True,'note':'Original review'})
    calls=[]
    class Adapter:
        def transcribe(self,blob):
            calls.append(blob);return {'text':'paal sari illa','language':'tamil','segments':[{'start':0,'end':1,'text':'paal sari illa'}],'model':'whisper-large-v3'}
    worker=TranscriptionWorker(tmp_path/'trugvox.db',Adapter())
    assert worker.run_once(now=1)=='DISABLED' and not calls
    worker.enabled=True
    assert worker.run_once(now=2)=='DONE'
    assert worker.run_once(now=3)=='IDLE' and len(calls)==1
    row=c.get(f'/api/v1/complaints/{cid}',headers=AUTH).json()
    assert row['payload']['text']==PAYLOAD['text'] and row['review']['note']=='Original review'
    assert row['transcript']['language']=='tamil' and row['version']==4
    with sqlite3.connect(tmp_path/'trugvox.db') as db:
        snapshot=json.loads(db.execute('SELECT snapshot FROM outbox WHERE complaint_id=? AND version=4',(cid,)).fetchone()[0])
    assert snapshot['transcript']['text']=='paal sari illa'

def test_rate_limit_retries_but_unknown_transcription_pauses(tmp_path):
    app,c,cid=audio_case(tmp_path)
    statuses=[429,None]
    def handler(r):
        if statuses.pop(0)==429:return httpx.Response(429)
        raise httpx.ReadTimeout('secret response lost',request=r)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        w=TranscriptionWorker(tmp_path/'trugvox.db',GroqAdapter(client,'secret',enabled=True),enabled=True)
        assert w.run_once(now=1)=='PENDING'
        assert w.run_once(now=2)=='IDLE'
        assert w.run_once(now=20)=='REVIEW_REQUIRED'
        assert w.run_once(now=100)=='IDLE'
        job=next(j for j in c.get('/api/v1/jobs',headers=AUTH).json() if j['kind']=='TRANSCRIPTION')
        assert 'secret' not in job['error']
        assert c.post('/api/v1/transcription/'+job['id']+'/retry',headers=AUTH,json={'note':'Checked'}).status_code==422
        assert c.post('/api/v1/transcription/'+job['id']+'/retry',headers=AUTH,json={'note':'Provider outcome checked','provider_checked':True}).status_code==200

def test_expired_transcription_is_not_blindly_repeated(tmp_path):
    app,c,cid=audio_case(tmp_path)
    with sqlite3.connect(tmp_path/'trugvox.db') as db:
        db.execute("UPDATE jobs SET status='RUNNING',lease_until=1 WHERE kind='TRANSCRIPTION'")
    class Never:
        def transcribe(self,blob):raise AssertionError('Must not repeat an unknown request')
    w=TranscriptionWorker(tmp_path/'trugvox.db',Never(),enabled=True)
    assert w.run_once(now=2)=='REVIEW_REQUIRED'

@pytest.mark.parametrize('path',['online', 'internal', 'internal?channel=staff', 'internal?channel=audio',
                                 'in-app', 'staff', 'call-centre'])
def test_channel_pages_are_directly_loadable(tmp_path,path):
    c=TestClient(create_app(tmp_path,'test-token'))
    assert c.get('/intake/'+path).status_code==200

def test_staff_image_snapshot_drives_resumable_upload_and_sheet_receipt(tmp_path):
    from PIL import Image

    app = create_app(tmp_path,'test-token')
    c = TestClient(app)
    image = io.BytesIO()
    Image.new('RGB',(3,3),'red').save(image,'PNG')
    staff = c.post('/api/v1/staff-notes',headers={**AUTH,'Idempotency-Key':'staff-image-cloud'},
                   data={'store_id':'S1','region':'West','text':'Original shift note'},
                   files={'file':('original.png',image.getvalue())})
    assert staff.status_code==201
    cid=staff.json()['feedback_id']
    with sqlite3.connect(tmp_path/'trugvox.db') as db:
        queued=json.loads(db.execute('SELECT snapshot FROM outbox WHERE complaint_id=?',(cid,)).fetchone()[0])
    assert queued['image']['mime']=='image/png'
    assert queued['image']['sha256']==hashlib.sha256(image.getvalue()).hexdigest()
    server=GoogleServer(image.getvalue())
    with httpx.Client(transport=httpx.MockTransport(server)) as client:
        adapter=GoogleAdapter(client,'token',enabled=True)
        worker=DeliveryWorker(tmp_path/'trugvox.db',GooglePipeline(GoogleDelivery(tmp_path/'trugvox.db',adapter,'sheet','folder')),enabled=True)
        assert worker.run_once()=='DONE'
        assert server.uploaded==image.getvalue()
        assert json.loads(server.rows[2][4])['drive_image']['sha256']==queued['image']['sha256']


def test_public_google_destination_stops_before_any_evidence_request(tmp_path):
    c=TestClient(create_app(tmp_path,'test-token'));submit(c)
    calls=[]
    def public(r):
        calls.append((r.method,r.url.path))
        return httpx.Response(200,json={'permissions':[{'type':'anyone'}]})
    with httpx.Client(transport=httpx.MockTransport(public)) as client:
        adapter=GoogleAdapter(client,'token',enabled=True)
        worker=DeliveryWorker(tmp_path/'trugvox.db',GooglePipeline(GoogleDelivery(tmp_path/'trugvox.db',adapter,'sheet','folder')),enabled=True)
        assert worker.run_once()=='PENDING'
    assert calls==[('GET','/drive/v3/files/sheet/permissions')]


def test_prediction_results_tab_survives_supabase_retry(tmp_path):
    from backend.workspace_sync import WorkspaceSync
    from backend.transports import ProviderError

    create_app(tmp_path,'test-token')
    cid='a453b286-4886-459a-9670-2eac14ff46a9'
    data={'kind':'prediction','id':'e47970c4-117b-4b65-8d90-5b9d90858855','complaint_id':cid,
          'issue_type_id':'fixture','model_version':'fixture','normalized_english':'Private original wording'}
    calls=[]
    class Cloud:
        organization_id='f129aab0-cdee-4049-b6ee-ba7dbc96d5f6'
        @property
        def adapter(self):return self
        def write_workspace(self,event,kind,document):
            calls.append((event,kind))
            if len(calls)==1:raise ProviderError('Transport unavailable')
            return {'event_id':event}
    server=GoogleServer()
    with httpx.Client(transport=httpx.MockTransport(server)) as client:
        adapter=GoogleAdapter(client,'token',enabled=True)
        google=GoogleDelivery(tmp_path/'trugvox.db',adapter,'sheet','folder')
        sync=WorkspaceSync(tmp_path/'trugvox.db',Cloud(),results_sheet=google.for_results())
        with sync.queue.connect() as db:
            db.execute('INSERT INTO cloud_receipts VALUES(?,?,?)',(cid,1,'parent'))
            sync.queue.put('prediction:test',data,db)
        assert sync.run_once()=='PENDING'
        with sync.queue.connect() as db:
            db.execute('UPDATE delivery_jobs SET due=0')
        assert sync.run_once()=='DONE'
        with sync.queue.connect() as db:
            assert db.execute('SELECT tab FROM google_rows').fetchone()[0]=='TRUGVOX_Results'
    assert len(calls)==2 and server.sheet_writes==1
    assert 'Private original wording' not in server.rows[2][4]
