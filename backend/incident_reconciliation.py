"""Scoped administrator decisions on conflicting normalized incident writes."""
import hashlib
import json
import uuid
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from backend.access import principal
from backend.transports import ProviderError


class IncidentDecision(BaseModel):
    action: Literal['keep_cloud', 'publish_local']
    review_token: str = Field(min_length=64, max_length=64)
    note: str = Field(min_length=1, max_length=500)


def register_incident_reconciliation(app, db, auth, audit, sync):
    def load(connection, event_id):
        if principal.get().role != 'admin':
            raise HTTPException(403, 'Administrator role required')
        job = connection.execute("""SELECT id,state,lease_token,payload FROM delivery_jobs
            WHERE id=? AND json_extract(payload,'$.kind')='incident'
              AND json_extract(payload,'$.id') IN (SELECT id FROM visible_incidents)""", (event_id,)).fetchone()
        if not job:
            raise HTTPException(404, 'Incident delivery event not found')
        if job['state'] != 'CONFLICT':
            raise HTTPException(409, 'Incident conflict is no longer open')
        snapshot = json.loads(job['payload'])
        local = dict(connection.execute('SELECT * FROM visible_incidents WHERE id=?', (snapshot['id'],)).fetchone())
        return dict(job), local

    def review(event_id):
        with db() as connection:
            job, local = load(connection, event_id)
            source = json.loads(connection.execute('SELECT payload FROM visible_complaints WHERE id=?',
                                                   (local['complaint_id'],)).fetchone()[0])
        if sync.cloud is None:
            raise HTTPException(503, 'Supabase delivery is offline')
        try:
            remote = sync.cloud.adapter.get_incident(local['id'])
        except ProviderError:
            raise HTTPException(503, 'Cloud incident could not be retrieved') from None
        if (not remote or remote.get('id') != local['id'] or remote.get('complaint_id') != local['complaint_id']
                or remote.get('organization_id') != sync.cloud.organization_id
                or type(remote.get('version')) is not int or remote['version'] < 1):
            raise HTTPException(409, 'Matching cloud incident is unavailable')
        complaint = remote.get('complaint') or {}
        if complaint.get('region') != source['region'] or complaint.get('store_id') != source['store_id']:
            raise HTTPException(409, 'Matching cloud incident scope is unavailable')
        history = remote.get('history') or []
        if not principal.get().hr_access and (complaint.get('sensitive_hr') or remote.get('sensitive_hr') or remote.get('department') == 'HR'
                or any(entry.get('department') == 'HR' for entry in history)):
            raise HTTPException(404, 'Cloud incident not found')
        token = hashlib.sha256(json.dumps([job['id'], job['lease_token'], local['version'], remote],
                                          sort_keys=True).encode()).hexdigest()
        return job, local, remote, token

    @app.get('/api/v1/delivery/workspace/{event_id}/conflict', dependencies=[Depends(auth)])
    def preview(event_id: str):
        _, local, remote, token = review(event_id)
        return {'local': local, 'remote': remote, 'review_token': token}

    @app.post('/api/v1/delivery/workspace/{event_id}/conflict', dependencies=[Depends(auth)])
    def resolve(event_id: str, body: IncidentDecision):
        note = body.note.strip()
        if not note:
            raise HTTPException(422, 'Resolution justification required')
        job, local, remote, token = review(event_id)
        if token != body.review_token:
            raise HTTPException(409, 'Incident changed. Reopen conflict review.')
        incident_id, local_version = local['id'], local['version']
        with db() as connection:
            connection.execute('BEGIN IMMEDIATE')
            current, head = load(connection, event_id)
            if current != job or head['version'] != local_version:
                raise HTTPException(409, 'Incident changed. Reopen conflict review.')
            changed = connection.execute("""UPDATE delivery_jobs SET state='SUPERSEDED',error=NULL
                WHERE json_extract(payload,'$.kind')='incident' AND json_extract(payload,'$.id')=?
                  AND state IN ('CONFLICT','PENDING','FAILED')""", (incident_id,))
            base_version = local_version - (body.action == 'publish_local')
            connection.execute("""INSERT INTO incident_cloud_bases VALUES(?,?,?) ON CONFLICT(incident_id)
                DO UPDATE SET local_version=excluded.local_version,cloud_version=excluded.cloud_version""",
                (incident_id, base_version, remote['version']))
            replacement = None
            if body.action == 'publish_local':
                replacement = sync.incident(connection, incident_id, resolution_id=str(uuid.uuid4()),
                                            resolution_note=note)
            audit(connection, local['complaint_id'], 'INCIDENT_DELIVERY_RECONCILED', {
                'incident_id': incident_id, 'event_id': event_id, 'action': body.action,
                'local_version': local_version, 'cloud_version': remote['version'],
                'replacement_event_id': replacement, 'superseded': changed.rowcount, 'note': note,
            })
        return {'status': 'PENDING' if replacement else 'SUPERSEDED',
                'replacement_event_id': replacement, 'superseded': changed.rowcount}
