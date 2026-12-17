"""One-time Google consent for TRUGVOX online delivery (Drive media + Sheets records/results).

Usage:  .venv\\Scripts\\python scripts/google_oauth.py PATH_TO_client_secret.json

Create the OAuth client in Google Cloud Console (APIs & Services > Credentials > Create
credentials > OAuth client ID > Desktop app) with the Drive and Sheets APIs enabled. The script
opens your browser for consent on a loopback address, exchanges the code with PKCE, and writes
GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN to the private online settings
file (default ~/.trugvox/online.env). Token values are never printed.
"""
import base64
import hashlib
import http.server
import json
import os
import secrets
import sys
import threading
import urllib.parse
import webbrowser
from pathlib import Path

import httpx

SCOPES = 'https://www.googleapis.com/auth/drive https://www.googleapis.com/auth/spreadsheets'


def update_env(path, values):
    lines = path.read_text(encoding='utf-8').splitlines() if path.exists() else []
    kept = [line for line in lines if line.split('=', 1)[0] not in values]
    kept += [f'{k}={v}' for k, v in values.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(kept) + '\n', encoding='utf-8')
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    config = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    client = config.get('installed') or config.get('web')
    if not client:
        sys.exit('Expected a Desktop app OAuth client JSON.')
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    state = secrets.token_urlsafe(24)
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if query.get('state', [''])[0] == state and 'code' in query:
                result['code'] = query['code'][0]
                message = 'TRUGVOX received Google consent. You can close this tab.'
            else:
                result['error'] = query.get('error', ['invalid response'])[0]
                message = 'Consent was not completed. Return to the terminal.'
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.end_headers()
            self.wfile.write(message.encode())
            threading.Thread(target=self.server.shutdown, daemon=True).start()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    redirect = f'http://127.0.0.1:{server.server_port}/'
    url = 'https://accounts.google.com/o/oauth2/v2/auth?' + urllib.parse.urlencode({
        'client_id': client['client_id'], 'redirect_uri': redirect, 'response_type': 'code', 'scope': SCOPES,
        'access_type': 'offline', 'prompt': 'consent', 'state': state,
        'code_challenge': challenge, 'code_challenge_method': 'S256'})
    print('Opening Google consent in your browser. If it does not open, visit:\n' + url)
    webbrowser.open(url)
    server.serve_forever()
    if 'code' not in result:
        sys.exit('Google consent failed: ' + result.get('error', 'unknown'))
    response = httpx.post('https://oauth2.googleapis.com/token', timeout=30, data={
        'code': result['code'], 'client_id': client['client_id'], 'client_secret': client.get('client_secret', ''),
        'redirect_uri': redirect, 'grant_type': 'authorization_code', 'code_verifier': verifier})
    token = response.json()
    if response.status_code != 200 or 'refresh_token' not in token:
        sys.exit(f'Token exchange failed (HTTP {response.status_code}).')
    data = Path(os.environ.get('TRUGVOX_DATA') or Path.home() / '.trugvox')
    target = Path(os.environ.get('TRUGVOX_ONLINE_ENV') or data / 'online.env')
    destinations = json.loads((data / 'google-destinations.json').read_text()) if (data / 'google-destinations.json').exists() else {}
    values = {'GOOGLE_CLIENT_ID': client['client_id'], 'GOOGLE_CLIENT_SECRET': client.get('client_secret', ''),
              'GOOGLE_REFRESH_TOKEN': token['refresh_token'], 'TRUGVOX_GOOGLE_DELIVERY_ENABLED': '1', 'TRUGVOX_SYNC_ENABLED': '1'}
    if destinations.get('drive_folder_id'):
        values['GOOGLE_DRIVE_FOLDER_ID'] = destinations['drive_folder_id']
    if destinations.get('spreadsheet_id'):
        values['GOOGLE_SPREADSHEET_ID'] = destinations['spreadsheet_id']
    update_env(target, values)
    print(f'Saved Google delivery settings to {target}. Restart with scripts/start-online.ps1.')


if __name__ == '__main__':
    main()
