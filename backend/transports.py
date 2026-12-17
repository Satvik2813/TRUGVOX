"""Opt-in HTTP adapters. Nothing is called by the local app automatically."""
import json
import uuid
from urllib.parse import quote
import httpx

class OfflineError(RuntimeError): pass
class ProviderError(RuntimeError): pass
class AmbiguousProviderError(ProviderError): pass
class ConflictError(RuntimeError): pass
class CloudVersionConflict(ConflictError): pass

class OnlineAdapter:
    def __init__(self, client: httpx.Client, *, enabled=False):
        self.client, self.enabled = client, enabled
        self.session = None

    def request(self, method, url, *, accepted_statuses=(), **kwargs):
        if not self.enabled:
            raise OfflineError('Online integration is disabled')
        try:
            if self.session:
                token = self.session.token()
                kwargs['headers'] = {**kwargs.get('headers', {}), 'Authorization': 'Bearer ' + token}
                kwargs['follow_redirects'] = False
            r = self.client.request(method, url, **kwargs)
            if self.session and r.status_code == 401:
                kwargs['headers']['Authorization'] = 'Bearer ' + self.session.token(rejected=token)
                r = self.client.request(method, url, **kwargs)
        except httpx.HTTPError:
            raise AmbiguousProviderError('Provider connection outcome is unknown') from None
        if r.status_code in accepted_statuses:
            return r
        if r.status_code == 409:
            raise ConflictError('Remote version conflict; human review required')
        if not r.is_success:
            error=ProviderError(f'Provider request failed (HTTP {r.status_code})')
            error.status_code=r.status_code
            raise error
        return r

class GoogleAdapter(OnlineAdapter):
    def __init__(self, client, token, *, enabled=False):
        super().__init__(client, enabled=enabled)
        self.headers = {'Authorization': 'Bearer ' + token}

    def metadata(self, spreadsheet):
        return self.request('GET', f'https://sheets.googleapis.com/v4/spreadsheets/{quote(spreadsheet,safe="")}',
                            headers=self.headers, params={'fields': 'spreadsheetId,sheets.properties'}).json()

    def append_event(self, spreadsheet, tab, event_id, values):
        # Dedicated tab must be inspected/created separately. Never overwrite existing rows.
        a1 = "'" + tab.replace("'", "''") + "'!A:Z"
        base = f'https://sheets.googleapis.com/v4/spreadsheets/{quote(spreadsheet,safe="")}/values/{quote(a1,safe="")}'
        rows = self.request('GET', base, headers=self.headers).json().get('values', [])
        if any(row and row[0] == event_id for row in rows):
            return {'duplicate': True}
        return self.request('POST', base + ':append', headers=self.headers,
                            params={'valueInputOption': 'RAW', 'insertDataOption': 'INSERT_ROWS'},
                            json={'values': [[event_id, *values]]}).json()

    def upload_audio(self, folder, complaint_id, version, content, checksum):
        # Caller supplies a stable Drive-generated ID in a future resumable worker.
        # Existing event lookup prevents replay after a lost successful response.
        key = f'{complaint_id}:{version}:{checksum}'
        query = "trashed = false and appProperties has { key='trugvox_event' and value='" + key.replace("'", "\\'") + "' }"
        existing = self.request('GET', 'https://www.googleapis.com/drive/v3/files', headers=self.headers,
                                params={'q': query, 'fields': 'files(id,parents)', 'pageSize': 100}).json().get('files', [])
        for item in existing:
            if folder in item.get('parents', []):
                return {'id': item['id'], 'duplicate': True}
        if len(content) > 5 * 1024 * 1024:
            raise ProviderError('Multipart adapter limit is 5 MiB; resumable upload required')
        boundary = 'trugvox_' + uuid.uuid4().hex
        metadata = json.dumps({'name': complaint_id + '.wav', 'parents': [folder],
                               'appProperties': {'trugvox_event': key}}).encode()
        body = (f'--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n'.encode()+metadata+
                f'\r\n--{boundary}\r\nContent-Type: audio/wav\r\n\r\n'.encode()+content+f'\r\n--{boundary}--\r\n'.encode())
        return self.request('POST', 'https://www.googleapis.com/upload/drive/v3/files',
                            params={'uploadType': 'multipart', 'fields': 'id'},
                            headers={**self.headers, 'Content-Type': 'multipart/related; boundary=' + boundary}, content=body).json()

class GroqAdapter(OnlineAdapter):
    def __init__(self, client, key, *, enabled=False):
        super().__init__(client, enabled=enabled)
        self.headers = {'Authorization': 'Bearer ' + key}

    def transcribe(self, audio):
        if len(audio) > 25 * 1024 * 1024:
            raise ProviderError('Audio exceeds free-tier request size limit')
        r = self.request('POST', 'https://api.groq.com/openai/v1/audio/transcriptions', headers=self.headers,
                         data={'model': 'whisper-large-v3', 'response_format': 'verbose_json',
                               'timestamp_granularities[]': 'segment'}, files={'file': ('audio.wav', audio, 'audio/wav')})
        result = r.json()
        if not isinstance(result.get('text'), str):
            raise ProviderError('Transcription response has no valid text')
        return {'text': result['text'], 'language': result.get('language'), 'segments': result.get('segments', []),
                'model': 'whisper-large-v3'}

class SupabaseAdapter(OnlineAdapter):
    def __init__(self, client, url, publishable_key, user_token, *, enabled=False):
        if not url.startswith('https://'):
            raise ValueError('Supabase requires HTTPS')
        super().__init__(client, enabled=enabled)
        self.url = url.rstrip('/')
        self.headers = {'apikey': publishable_key, 'Authorization': 'Bearer ' + user_token}

    def compare_and_swap(self, complaint_id, expected_version, document):
        return self.request('POST', self.url + '/rest/v1/rpc/trugvox_sync_complaint', headers=self.headers,
                            json={'p_id': complaint_id, 'p_expected_version': expected_version,
                                  'p_document': document}).json()

    def get_complaint(self, complaint_id):
        rows = self.request('GET', self.url + '/rest/v1/complaints', headers=self.headers,
                            params={'id': 'eq.' + complaint_id,
                                    'select': 'id,version,payload,human_review,store_id,region,organization_id,original_text,sensitive_hr',
                                    'limit': '1'}).json()
        return rows[0] if rows else None

    def cloud_results(self, limit=200):
        """Processed predictions with their complaint, as visible to this session under RLS."""
        return self.request('GET', self.url + '/rest/v1/predictions', headers=self.headers, params={
            'select': 'id,complaint_id,model_version,issue_type_id,severity,actionable,confidence,created_at,evidence,evidence_source,'
                      'complaint:complaints(store_id,region,original_text,sensitive_hr,payload,human_review,version,updated_at)',
            'order': 'created_at.desc', 'limit': str(max(1, min(int(limit), 1000))),
        }).json()

    def write_workspace(self, event_id, kind, document):
        return self.request('POST', self.url + '/rest/v1/rpc/trugvox_write_workspace', headers=self.headers,
                            json={'p_event': event_id, 'p_kind': kind, 'p_document': document}).json()

    def get_incident(self, incident_id):
        rows = self.request('GET', self.url + '/rest/v1/incidents', headers=self.headers, params={
            'id': 'eq.' + incident_id, 'limit': '1',
            'select': 'id,organization_id,complaint_id,title,state,department,version,sensitive_hr,'
                      'complaint:complaints(region,store_id,sensitive_hr),'
                      'history:incident_events(id,state,department,note,created_at)',
            'history.order': 'created_at.desc,id.asc', 'history.limit': '25',
        }).json()
        return rows[0] if rows else None

    def reconcile_incident(self, event_id, document):
        return self.request('POST', self.url + '/rest/v1/rpc/trugvox_reconcile_incident', headers=self.headers,
                            json={'p_event': event_id, 'p_document': document}).json()
