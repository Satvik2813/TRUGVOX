"""One-time Supabase sign-in for the TRUGVOX delivery server account.

Usage:  .venv\\Scripts\\python scripts/supabase_session.py [server@trugvox.test]

You type the password at a hidden prompt. The script exchanges it for a refresh token and
writes SUPABASE_REFRESH_TOKEN to the private online settings file (~/.trugvox/online.env).
The password is never stored or printed; the app rotates the refresh token itself afterwards.
"""
import getpass
import os
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from google_oauth import update_env  # noqa: E402


def read_env(path):
    return dict(line.split('=', 1) for line in path.read_text(encoding='utf-8').splitlines()
                if '=' in line and not line.startswith('#'))


def main():
    email = sys.argv[1] if len(sys.argv) > 1 else 'server@trugvox.test'
    data = Path(os.environ.get('TRUGVOX_DATA') or Path.home() / '.trugvox')
    target = Path(os.environ.get('TRUGVOX_ONLINE_ENV') or data / 'online.env')
    env = read_env(target)
    url, key = env.get('SUPABASE_URL'), env.get('SUPABASE_ANON_KEY')
    if not url or not key:
        sys.exit('SUPABASE_URL and SUPABASE_ANON_KEY must be in ' + str(target))
    password = getpass.getpass(f'Supabase password for {email}: ')
    response = httpx.post(url.rstrip('/') + '/auth/v1/token', params={'grant_type': 'password'},
                          headers={'apikey': key}, json={'email': email, 'password': password}, timeout=30)
    password = None
    body = response.json() if response.headers.get('content-type', '').startswith('application/json') else {}
    if response.status_code != 200 or 'refresh_token' not in body:
        sys.exit(f'Sign-in failed (HTTP {response.status_code}). Check the account exists and is confirmed.')
    update_env(target, {'SUPABASE_REFRESH_TOKEN': body['refresh_token'], 'TRUGVOX_SYNC_ENABLED': '1'})
    print(f'Signed in {email}. Saved the delivery session to {target}. Restart with scripts/start-online.ps1.')


if __name__ == '__main__':
    main()
