"""Restart-safe Google delivery using reserved rows, file IDs and resumable uploads."""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote, urlparse
from backend.transports import ConflictError, ProviderError

HEADERS = ['trugvox_event_id', 'complaint_uuid', 'local_version', 'record_kind', 'record_json']

class GoogleDelivery:
    def __init__(self, path, adapter, spreadsheet, folder, tab='TRUGVOX_Events'):
        if not tab.startswith('TRUGVOX_'):
            raise ValueError('Use a dedicated TRUGVOX_ tab')
        self.path,self.adapter,self.spreadsheet,self.folder,self.tab=Path(path),adapter,spreadsheet,folder,tab
        with self.db() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS google_rows(event_id TEXT PRIMARY KEY,spreadsheet TEXT NOT NULL,tab TEXT NOT NULL,row_number INTEGER NOT NULL,
              UNIQUE(spreadsheet,tab,row_number));
            CREATE TABLE IF NOT EXISTS media_transfers(complaint_id TEXT PRIMARY KEY,checksum TEXT NOT NULL,file_id TEXT NOT NULL,
              session TEXT,offset INTEGER NOT NULL DEFAULT 0,status TEXT NOT NULL DEFAULT 'PENDING');
            CREATE TABLE IF NOT EXISTS integration_steps(event_id TEXT NOT NULL,step TEXT NOT NULL,receipt TEXT NOT NULL,
              PRIMARY KEY(event_id,step));
            ''')

    def for_results(self):
        return GoogleDelivery(self.path, self.adapter, self.spreadsheet, self.folder, 'TRUGVOX_Results')

    @contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=20);c.row_factory=sqlite3.Row
        try:
            with c:yield c
        finally:c.close()

    def step(self,event_id,name,fn):
        with self.db() as c:
            old=c.execute('SELECT receipt FROM integration_steps WHERE event_id=? AND step=?',(event_id,name)).fetchone()
        if old:return json.loads(old[0])
        result=fn()
        with self.db() as c:
            c.execute('INSERT OR IGNORE INTO integration_steps VALUES(?,?,?)',(event_id,name,json.dumps(result)))
        return result

    def require_restricted(self, file_id):
        url = 'https://www.googleapis.com/drive/v3/files/' + quote(file_id, safe='') + '/permissions'
        params = {'fields':'nextPageToken,permissions(type)', 'pageSize':100, 'supportsAllDrives':'true'}
        found = False
        for _ in range(10):
            result = self.adapter.request('GET', url, headers=self.adapter.headers, params=params).json()
            permissions = result.get('permissions', [])
            found = found or bool(permissions)
            if any(permission.get('type') not in ('user','group','domain') for permission in permissions):
                raise ProviderError('Google destination has public or unverifiable link access')
            token = result.get('nextPageToken')
            if not token:
                if not found:
                    raise ProviderError('Google destination sharing could not be verified')
                return
            params['pageToken'] = token
        raise ProviderError('Google destination sharing could not be fully verified')

    def sheet_base(self,a1):
        return f'https://sheets.googleapis.com/v4/spreadsheets/{quote(self.spreadsheet,safe="")}/values/{quote(a1,safe="")}'

    def read_values(self,a1):
        return self.adapter.request('GET',self.sheet_base(a1),headers=self.adapter.headers).json().get('values',[])

    def write_values(self,a1,values):
        return self.adapter.request('PUT',self.sheet_base(a1),headers=self.adapter.headers,params={'valueInputOption':'RAW'},json={'values':values}).json()

    def ensure_tab(self):
        metadata=self.adapter.metadata(self.spreadsheet)
        properties=next((s['properties'] for s in metadata.get('sheets',[]) if s['properties']['title']==self.tab),None)
        name="'"+self.tab.replace("'","''")+"'"
        if properties is None:
            result=self.adapter.request('POST',f'https://sheets.googleapis.com/v4/spreadsheets/{quote(self.spreadsheet,safe="")}:batchUpdate',
                headers=self.adapter.headers,json={'requests':[{'addSheet':{'properties':{'title':self.tab}}}]}).json()
            properties=result['replies'][0]['addSheet']['properties']
            self.write_values(name+'!A1:E1',[HEADERS])
        header=self.read_values(name+'!A1:E1')
        if header!=[HEADERS]:raise ConflictError('Dedicated sheet header changed; no existing content overwritten')
        return name,properties

    def sheet_event(self,event_id,snapshot,kind='COMPLAINT'):
        name,properties=self.ensure_tab()
        values=[event_id,snapshot['id'],str(snapshot['version']),kind,json.dumps(snapshot,ensure_ascii=False,sort_keys=True)]
        # Google cells have a 50k character limit; never truncate original evidence.
        if any(len(str(v))>45000 for v in values):raise ProviderError('Structured sheet record exceeds safe cell size')
        with self.db() as c:
            reservation=c.execute('SELECT * FROM google_rows WHERE event_id=?',(event_id,)).fetchone()
        if reservation and (reservation['spreadsheet']!=self.spreadsheet or reservation['tab']!=self.tab):
            raise ConflictError('Sheet destination changed for an existing delivery')
        if not reservation:
            rows=self.read_values(name+'!A:E')
            with self.db() as c:
                c.execute('BEGIN IMMEDIATE')
                last=c.execute('SELECT max(row_number) FROM google_rows WHERE spreadsheet=? AND tab=?',(self.spreadsheet,self.tab)).fetchone()[0] or 1
                number=max(len(rows)+1,last+1,2)
                c.execute('INSERT OR IGNORE INTO google_rows VALUES(?,?,?,?)',(event_id,self.spreadsheet,self.tab,number))
                reservation=c.execute('SELECT * FROM google_rows WHERE event_id=?',(event_id,)).fetchone()
        number=reservation['row_number']
        capacity=properties.get('gridProperties',{}).get('rowCount',1000)
        if number>capacity:
            self.adapter.request('POST',f'https://sheets.googleapis.com/v4/spreadsheets/{quote(self.spreadsheet,safe="")}:batchUpdate',headers=self.adapter.headers,
                json={'requests':[{'appendDimension':{'sheetId':properties['sheetId'],'dimension':'ROWS','length':number-capacity+100}}]})
        a1=f'{name}!A{number}:E{number}'
        existing=self.read_values(a1)
        if existing and existing!=[values]:raise ConflictError('Reserved sheet row contains other or edited content')
        if not existing:self.write_values(a1,[values])
        return {'spreadsheet':self.spreadsheet,'tab':self.tab,'row':number}

    def upload(self, snapshot):
        cid = snapshot['id']
        content = (self.path.parent/'media'/snapshot['media']).read_bytes()
        return self.upload_evidence(cid, cid, content, snapshot['checksum'], 'audio/wav', '.wav')

    def upload_image(self, snapshot):
        cid = snapshot['id']
        with self.db() as c:
            image = c.execute('SELECT content,mime,sha256 FROM staff_images WHERE complaint_id=?',(cid,)).fetchone()
        descriptor = snapshot['image']
        if not image or (image['mime'],image['sha256']) != (descriptor['mime'],descriptor['sha256']):
            raise ConflictError('Original image differs from the queued evidence')
        extension = {'image/jpeg':'.jpg','image/png':'.png'}.get(image['mime'])
        if extension is None:
            raise ConflictError('Original image format is unsupported')
        return self.upload_evidence(cid, cid+':image', image['content'], image['sha256'], image['mime'], extension)

    def upload_evidence(self, complaint_id, transfer_key, content, expected_checksum, mime, extension):
        checksum = hashlib.sha256(content).hexdigest()
        if checksum != expected_checksum:
            raise ConflictError('Original media checksum mismatch')
        a = self.adapter
        with self.db() as c:transfer=c.execute('SELECT * FROM media_transfers WHERE complaint_id=?',(transfer_key,)).fetchone()
        if not transfer:
            file_id=a.request('GET','https://www.googleapis.com/drive/v3/files/generateIds',headers=a.headers,params={'count':1,'space':'drive','type':'files'}).json()['ids'][0]
            with self.db() as c:
                c.execute('INSERT OR IGNORE INTO media_transfers(complaint_id,checksum,file_id) VALUES(?,?,?)',(transfer_key,checksum,file_id))
                transfer=c.execute('SELECT * FROM media_transfers WHERE complaint_id=?',(transfer_key,)).fetchone()
        if transfer['checksum']!=checksum:raise ConflictError('Original media identity changed')
        fid=transfer['file_id'];endpoint='https://www.googleapis.com/drive/v3/files/'+quote(fid,safe='')
        remote=a.request('GET',endpoint,headers=a.headers,params={'fields':'id,parents,appProperties,md5Checksum,trashed'},accepted_statuses=(404,))
        if remote.status_code==200:
            r=remote.json()
            if r.get('trashed') or self.folder not in r.get('parents',[]) or r.get('appProperties',{}).get('sha256')!=checksum or r.get('md5Checksum')!=hashlib.md5(content).hexdigest():
                raise ConflictError('Drive file identity or integrity mismatch')
            with self.db() as c:c.execute("UPDATE media_transfers SET status='DONE',session=NULL WHERE complaint_id=?",(transfer_key,))
            return {'file_id':fid,'sha256':checksum}
        session=transfer['session'];offset=0
        if session:
            parsed=urlparse(session)
            if parsed.scheme!='https' or parsed.hostname!='www.googleapis.com':raise ConflictError('Invalid resumable session host')
            r=a.request('PUT',session,headers={**a.headers,'Content-Length':'0','Content-Range':f'bytes */{len(content)}'},content=b'',accepted_statuses=(308,404,410))
            if r.status_code in (200,201):raise ProviderError('Upload completed; metadata verification pending')
            if r.status_code in (404,410):session=None
            else:offset=int(r.headers.get('Range','bytes=0--1').rsplit('-',1)[-1])+1 if r.headers.get('Range') else 0
        if not session:
            r=a.request('POST','https://www.googleapis.com/upload/drive/v3/files',params={'uploadType':'resumable'},
                headers={**a.headers,'X-Upload-Content-Type':mime,'X-Upload-Content-Length':str(len(content))},
                json={'id':fid,'name':complaint_id+extension,'parents':[self.folder],'appProperties':{'sha256':checksum,'complaint_uuid':complaint_id}})
            session=r.headers.get('Location','')
            if urlparse(session).scheme!='https' or urlparse(session).hostname!='www.googleapis.com':raise ProviderError('Invalid Google resumable session')
            with self.db() as c:c.execute('UPDATE media_transfers SET session=?,offset=0 WHERE complaint_id=?',(session,transfer_key))
        while offset<len(content):
            chunk=content[offset:offset+1024*1024]
            r=a.request('PUT',session,headers={**a.headers,'Content-Type':mime,'Content-Range':f'bytes {offset}-{offset+len(chunk)-1}/{len(content)}'},content=chunk,accepted_statuses=(308,))
            if r.status_code==308:
                next_offset=int(r.headers['Range'].rsplit('-',1)[-1])+1
                if not offset<next_offset<=offset+len(chunk):raise ProviderError('Invalid upload progress')
                offset=next_offset
            else:
                if r.json().get('id')!=fid:raise ConflictError('Upload returned an unexpected file ID')
                offset=len(content)
            with self.db() as c:c.execute('UPDATE media_transfers SET offset=? WHERE complaint_id=?',(offset,transfer_key))
        # Verify provider metadata, including bytes, before publishing the Drive reference.
        verified=a.request('GET',endpoint,headers=a.headers,params={'fields':'id,parents,appProperties,md5Checksum,trashed'},accepted_statuses=(404,))
        if verified.status_code==404:raise ProviderError('Upload metadata verification pending')
        r=verified.json()
        if r.get('trashed') or self.folder not in r.get('parents',[]) or r.get('appProperties',{}).get('sha256')!=checksum or r.get('md5Checksum')!=hashlib.md5(content).hexdigest():
            raise ConflictError('Uploaded media integrity mismatch')
        with self.db() as c:c.execute("UPDATE media_transfers SET status='DONE',session=NULL WHERE complaint_id=?",(transfer_key,))
        return {'file_id':fid,'sha256':checksum}

class GooglePipeline:
    def __init__(self,google,cloud=None):self.google,self.cloud=google,cloud
    def __call__(self,event_id,snapshot,expected):
        g=self.google
        g.require_restricted(g.spreadsheet)
        if snapshot.get('media') or snapshot.get('image'):
            g.require_restricted(g.folder)
        document=dict(snapshot)
        if snapshot.get('media'):
            document['drive']=g.step(event_id,'drive',lambda:g.upload(snapshot))
        if snapshot.get('image'):
            document['drive_image'] = g.step(event_id,'drive_image',lambda:g.upload_image(snapshot))
        receipt=g.step(event_id,'sheet',lambda:g.sheet_event(event_id,document,'TRANSCRIPT' if snapshot.get('transcript') else 'COMPLAINT'))
        if receipt.get('spreadsheet')!=g.spreadsheet or receipt.get('tab')!=g.tab:
            raise ConflictError('Delivery destination changed after checkpoint')
        if self.cloud:return self.cloud(event_id,snapshot,expected)
        return {'version':expected+1,'event_id':event_id,'provider':'google'}
