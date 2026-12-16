"""Provision/revoke local accounts using OS-protected database access. Tokens printed once."""
import argparse
import hashlib
import json
import secrets
import sqlite3
from pathlib import Path

def provision(path, user_id, role, regions=(), stores=(), hr=False):
    if role not in ('admin', 'reviewer', 'viewer') or not user_id.strip() or user_id == 'local-admin':
        raise ValueError('Invalid user ID or role')
    token = secrets.token_urlsafe(32)
    with sqlite3.connect(Path(path) / 'trugvox.db') as c:
        c.execute('INSERT INTO local_users(id,token_hash,role,regions,stores,hr_access,active) VALUES(?,?,?,?,?,?,1)',
                  (user_id, hashlib.sha256(token.encode()).hexdigest(), role, json.dumps(list(regions)), json.dumps(list(stores)), int(hr)))
    return token

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['create', 'revoke'])
    p.add_argument('user_id')
    p.add_argument('--data', default=str(Path.home() / '.trugvox'))
    p.add_argument('--role', choices=['admin', 'reviewer', 'viewer'], default='viewer')
    p.add_argument('--region', action='append', default=[])
    p.add_argument('--store', action='append', default=[])
    p.add_argument('--hr', action='store_true')
    a = p.parse_args()
    if a.action == 'create':
        print(provision(a.data, a.user_id, a.role, a.region, a.store, a.hr))
    else:
        with sqlite3.connect(Path(a.data) / 'trugvox.db') as c:
            c.execute('UPDATE local_users SET active=0 WHERE id=?', (a.user_id,))
