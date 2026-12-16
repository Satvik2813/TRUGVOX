"""Refresh provider credentials in a private store separate from complaint backups."""
import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing

import httpx

from backend.transports import ProviderError


class ProviderSession:
    def __init__(self, path, client, endpoint, refresh_token, access_token='', *,
                 form=None, headers=None, clock=time.time):
        self.path, self.client, self.endpoint = path, client, endpoint
        self.seed, self.access, self.clock = refresh_token, access_token, clock
        self.form, self.headers = form, headers or {}
        identity = json.dumps([endpoint, refresh_token, form, self.headers], sort_keys=True)
        self.key = hashlib.sha256(identity.encode()).hexdigest()
        if not path.exists():
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(fd)
            except FileExistsError:
                pass
        with closing(sqlite3.connect(path)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, access TEXT, refresh TEXT, expires REAL)')

    def token(self, rejected=None):
        # Serialize refresh across the server and the optional CLI worker.
        with closing(sqlite3.connect(self.path, timeout=40)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT access,refresh,expires FROM sessions WHERE id=?', (self.key,)).fetchone()
            access, refresh, expires = row or (self.access, self.seed, None)
            if access and access != rejected and (expires is None or expires > self.clock() + 30):
                return access
            if self.form is None:
                args = {'json': {'refresh_token': refresh}, 'params': {'grant_type': 'refresh_token'}}
            else:
                args = {'data': {**self.form, 'grant_type': 'refresh_token', 'refresh_token': refresh}}
            try:
                response = self.client.post(self.endpoint, headers=self.headers, follow_redirects=False, **args)
                if not response.is_success:
                    raise ProviderError(f'Provider session refresh failed (HTTP {response.status_code})')
                result = response.json()
                access = result['access_token']
                refresh = result.get('refresh_token', refresh)
                lifetime = float(result['expires_in'])
                if not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh or not 0 < lifetime <= 86400 * 366:
                    raise ValueError('Invalid token response')
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                raise ProviderError('Provider session refresh failed') from None
            db.execute('INSERT OR REPLACE INTO sessions VALUES(?,?,?,?)',
                       (self.key, access, refresh, self.clock() + lifetime))
            return access
