"""Provision/revoke local accounts using OS-protected database access. Tokens printed once."""
import argparse
import hashlib
import json
import secrets
import sqlite3
import sys
from pathlib import Path
from typing import get_args
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.access import Department
from backend.portal_auth import project_url

def provision(path, user_id, role, regions=(), stores=(), hr=False, *, intake_portal=None, department=None):
    if role not in ('admin', 'reviewer', 'viewer') or not user_id.strip() or user_id == 'local-admin':
        raise ValueError('Invalid user ID or role')
    if intake_portal and (intake_portal not in ('staff', 'call_centre') or role != 'reviewer' or not (regions or stores)):
        raise ValueError('An intake portal account requires reviewer role and a store or region scope')
    if department and (department not in get_args(Department) or role == 'admin' or intake_portal):
        raise ValueError('A department account requires reviewer or viewer role and its own portal')
    if department == 'HR' and not hr:
        raise ValueError('An HR department account requires explicit HR access')
    token = secrets.token_urlsafe(32)
    with sqlite3.connect(Path(path) / 'trugvox.db') as c:
        columns = 'id,token_hash,role,regions,stores,hr_access,active'
        values = (user_id, hashlib.sha256(token.encode()).hexdigest(), role, json.dumps(list(regions)), json.dumps(list(stores)), int(hr), 1)
        if intake_portal:
            columns += ',intake_portal'
            values += (intake_portal,)
        if department:
            columns += ',department'
            values += (department,)
        placeholders = ','.join('?' for _ in values)
        c.execute(f'INSERT INTO local_users({columns}) VALUES({placeholders})', values)
    return token

def bind_portal(path, user_id, project, subject):
    identity = (project_url(project), str(UUID(subject)), user_id)
    with sqlite3.connect(Path(path) / 'trugvox.db') as c:
        row = c.execute('SELECT intake_portal,department FROM local_users WHERE id=? AND active=1',
                        (user_id,)).fetchone()
        if not row or not any(row):
            raise ValueError('An active scoped intake or department account is required')
        c.execute('INSERT INTO portal_identities(project,subject,local_user) VALUES(?,?,?)', identity)

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['create', 'revoke', 'bind-portal'])
    p.add_argument('user_id')
    p.add_argument('--data', default=str(Path.home() / '.trugvox'))
    p.add_argument('--role', choices=['admin', 'reviewer', 'viewer'], default='viewer')
    p.add_argument('--region', action='append', default=[])
    p.add_argument('--store', action='append', default=[])
    p.add_argument('--portal', choices=['staff','call_centre'])
    p.add_argument('--department', choices=get_args(Department))
    p.add_argument('--hr', action='store_true')
    p.add_argument('--project')
    p.add_argument('--subject')
    a = p.parse_args()
    if a.action == 'create':
        print(provision(a.data, a.user_id, a.role, a.region, a.store, a.hr, intake_portal=a.portal, department=a.department))
    elif a.action == 'bind-portal':
        if not a.project or not a.subject:
            p.error('bind-portal requires --project and --subject')
        bind_portal(a.data, a.user_id, a.project, a.subject)
    else:
        with sqlite3.connect(Path(a.data) / 'trugvox.db') as c:
            c.execute('UPDATE local_users SET active=0 WHERE id=?', (a.user_id,))
