import io
import httpx
import pytest
from openpyxl import load_workbook
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.privacy import redact
from backend.transports import GoogleAdapter, GroqAdapter, SupabaseAdapter, OfflineError, ProviderError, ConflictError
from tests.test_offline import AUTH, PAYLOAD

def test_redacted_exports_and_original_integrity(tmp_path):
    c = TestClient(create_app(tmp_path, 'test-token'))
    text = '=Broken terminal. Contact test@example.com or 9876543210'
    cid = c.post('/api/v1/complaints', headers={**AUTH, 'Idempotency-Key': 'a'}, json={**PAYLOAD, 'text': text}).json()['id']
    preview = c.get(f'/api/v1/complaints/{cid}/privacy', headers=AUTH).json()
    assert 'test@example.com' not in preview['text']
    assert preview['matches'] == {'EMAIL': 1, 'PHONE': 1}
    assert c.get(f'/api/v1/complaints/{cid}', headers=AUTH).json()['payload']['text'] == text
    raw = c.get('/api/v1/reports/complaints.xlsx?redacted=false', headers=AUTH)
    wb = load_workbook(io.BytesIO(raw.content))
    assert wb.active['E2'].value == text
    assert wb.active['E2'].data_type == 's'
    redacted = load_workbook(io.BytesIO(c.get('/api/v1/reports/complaints.xlsx', headers=AUTH).content))
    assert '[EMAIL REDACTED]' in redacted.active['E2'].value
    pdf = c.get('/api/v1/reports/complaints.pdf', headers=AUTH)
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF-')
    assert c.get('/api/v1/reports/complaints.xlsx').status_code == 401

def test_transports_disabled_and_safe_errors():
    def forbidden(r):
        raise AssertionError('Network attempted while disabled')
    with httpx.Client(transport=httpx.MockTransport(forbidden)) as client:
        with pytest.raises(OfflineError):
            GroqAdapter(client, 'secret').transcribe(b'audio')
        with pytest.raises(OfflineError):
            GoogleAdapter(client, 'secret').metadata('sheet')
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429, text='key=SECRET'))) as client:
        with pytest.raises(ProviderError) as exc:
            GroqAdapter(client, 'secret', enabled=True).transcribe(b'audio')
        assert 'SECRET' not in str(exc.value)

def test_groq_original_language_contract():
    def handler(r):
        assert str(r.url).endswith('/audio/transcriptions')
        assert b'whisper-large-v3' in r.content
        assert b'translation' not in r.content
        return httpx.Response(200, json={'text': 'paal sari illa', 'language': 'tamil', 'segments': [{'start': 0, 'end': 1}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = GroqAdapter(client, 'secret', enabled=True).transcribe(b'audio')
        assert result['text'] == 'paal sari illa' and result['segments']

def test_google_append_raw_and_replay():
    seen = []
    def handler(r):
        seen.append(r)
        if r.method == 'GET':
            return httpx.Response(200, json={'values': [['existing', 'value']]})
        assert 'valueInputOption=RAW' in str(r.url)
        assert r.method == 'POST'
        return httpx.Response(200, json={'updates': {'updatedRows': 1}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        g = GoogleAdapter(client, 'secret', enabled=True)
        assert g.append_event('sheet', 'Inbox', 'existing', ['text'])['duplicate']
        assert len(seen) == 1
        assert g.append_event('sheet', 'Inbox', 'new', ['=untrusted'])['updates']['updatedRows'] == 1

def test_supabase_conflict_is_explicit():
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(409))) as client:
        adapter = SupabaseAdapter(client, 'https://example.supabase.co', 'public', 'user', enabled=True)
        with pytest.raises(ConflictError):
            adapter.compare_and_swap('id', 1, {'version': 2})

def test_reject_truncated_wav(tmp_path):
    c = TestClient(create_app(tmp_path, 'test-token'))
    cid = c.post('/api/v1/complaints', headers={**AUTH, 'Idempotency-Key': 'a'}, json=PAYLOAD).json()['id']
    r = c.post(f'/api/v1/complaints/{cid}/audio', headers=AUTH, files={'file': ('bad.wav', b'RIFF'+b'\x00'*4+b'WAVE')})
    assert r.status_code == 415

def test_drive_replay_and_multipart_upload():
    seen = []
    def handler(r):
        seen.append(r)
        if r.method == 'GET':
            return httpx.Response(200, json={'files': []})
        assert 'multipart/related' in r.headers['content-type']
        assert b'trugvox_event' in r.content and b'audio-bytes' in r.content
        return httpx.Response(200, json={'id': 'uploaded'})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert GoogleAdapter(client, 'key', enabled=True).upload_audio('folder', 'uuid', 1, b'audio-bytes', 'hash')['id'] == 'uploaded'
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={'files': [{'id': 'old', 'parents': ['folder']}]}))) as client:
        assert GoogleAdapter(client, 'key', enabled=True).upload_audio('folder', 'uuid', 1, b'audio-bytes', 'hash')['duplicate']

def test_pdf_rejects_unsupported_glyphs_and_xlsx_preserves_unicode(tmp_path):
    c = TestClient(create_app(tmp_path, 'test-token'))
    text = '\u0c2a\u0c3e\u0c32\u0c41'
    c.post('/api/v1/complaints', headers={**AUTH, 'Idempotency-Key': 'unicode'}, json={**PAYLOAD, 'text': text})
    assert c.get('/api/v1/reports/complaints.pdf', headers=AUTH).status_code == 422
    book = load_workbook(io.BytesIO(c.get('/api/v1/reports/complaints.xlsx', headers=AUTH).content))
    assert book.active['E2'].value == text
