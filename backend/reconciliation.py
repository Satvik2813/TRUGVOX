"""Scoped, version-pinned decisions for delivery conflicts."""
import json

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Literal

from backend.access import principal
from backend.delivery import SupabaseDelivery
from backend.transports import ProviderError


class Decision(BaseModel):
    action: Literal['keep_cloud', 'retry_local', 'retry_provider']
    decision_id: str | None = None
    remote_version: int | None = Field(default=None, ge=1)
    local_head: int | None = Field(default=None, ge=1)
    note: str = Field(min_length=1, max_length=500)


def register_reconciliation(app, db, auth, event):
    def conflict(connection, event_id):
        if principal.get().role != 'admin':
            raise HTTPException(403, 'Administrator role required')
        row = connection.execute('SELECT * FROM visible_outbox WHERE id=?', (event_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'Delivery event not found')
        if row['status'] != 'CONFLICT':
            raise HTTPException(409, 'Event no longer has an open conflict')
        return row, json.loads(row['receipt'] or '{}')

    def inspect_cloud(row):
        worker = app.state.delivery_worker
        handler = worker.handler
        cloud = handler if isinstance(handler, SupabaseDelivery) else getattr(handler, 'cloud', None)
        if not worker.enabled or not isinstance(cloud, SupabaseDelivery):
            raise HTTPException(503, 'Cloud delivery is not configured')
        local = json.loads(row['snapshot'])
        try:
            remote = cloud.adapter.get_complaint(row['complaint_id'])
        except ProviderError:
            raise HTTPException(503, 'Cloud record could not be retrieved') from None
        payload = local['payload']
        if (not remote or remote.get('id') != row['complaint_id']
                or remote.get('organization_id') != cloud.organization_id
                or remote.get('region') != payload['region'] or remote.get('store_id') != payload['store_id']
                or not isinstance(remote.get('version'), int) or remote['version'] < 1):
            raise HTTPException(409, 'No matching cloud record is visible in this scope')
        cloud_payload = remote.get('payload') or {}
        reviews = [remote.get('human_review'), cloud_payload.get('local_review')]
        if not principal.get().hr_access and (remote.get('sensitive_hr') or any(
                isinstance(review, dict) and review.get('department') == 'HR' for review in reviews)):
            raise HTTPException(404, 'Cloud record not found')
        compatible = (remote.get('original_text') == payload['text']
                      and bool(remote.get('sensitive_hr')) == payload.get('sensitive_hr', False))
        return local, remote, compatible

    @app.get('/api/v1/delivery/{event_id}/conflict', dependencies=[Depends(auth)])
    def preview(event_id: str):
        with db() as connection:
            row, receipt = conflict(connection, event_id)
            head = connection.execute('SELECT version FROM visible_complaints WHERE id=?',
                                      (row['complaint_id'],)).fetchone()[0]
        result = {'kind': receipt.get('kind', 'provider'), 'decision_id': receipt.get('decision_id'),
                  'local_version': row['version'], 'local_head': head}
        if result['kind'] == 'supabase_version':
            local, remote, compatible = inspect_cloud(row)
            result.update(local=local, remote=remote, can_retry_local=compatible)
        return result

    @app.post('/api/v1/delivery/{event_id}/conflict', dependencies=[Depends(auth)])
    def resolve(event_id: str, body: Decision):
        if not body.note.strip():
            raise HTTPException(422, 'Resolution justification required')
        with db() as connection:
            row, receipt = conflict(connection, event_id)
        if receipt.get('decision_id') != body.decision_id:
            raise HTTPException(409, 'Conflict changed. Reopen the review before resolving.')
        if receipt.get('kind') == 'supabase_version':
            if body.action == 'retry_provider':
                raise HTTPException(422, 'Choose how to resolve the cloud version conflict')
            _, remote, compatible = inspect_cloud(row)
            if remote['version'] != body.remote_version:
                raise HTTPException(409, 'Cloud version changed. Review the current version.')
            if body.action == 'retry_local' and not compatible:
                raise HTTPException(409, 'Local evidence or sensitivity differs from the cloud record')
        elif body.action != 'retry_provider':
            raise HTTPException(422, 'Repair the provider conflict before retrying')

        with db() as connection:
            connection.execute('BEGIN IMMEDIATE')
            current, current_receipt = conflict(connection, event_id)
            if current_receipt != receipt:
                raise HTTPException(409, 'Conflict changed. Reopen the review before resolving.')
            if body.action == 'keep_cloud':
                head = connection.execute('SELECT version FROM visible_complaints WHERE id=?',
                                          (current['complaint_id'],)).fetchone()[0]
                if head != body.local_head:
                    raise HTTPException(409, 'Local version changed. Reopen the conflict before resolving.')
            if body.action != 'retry_provider':
                connection.execute('''INSERT INTO cloud_receipts VALUES(?,?,?) ON CONFLICT(complaint_id)
                    DO UPDATE SET remote_version=excluded.remote_version,event_id=excluded.event_id''',
                    (current['complaint_id'], body.remote_version, event_id))
            if body.action == 'keep_cloud':
                # Retire the local versions that existed when the administrator made this decision.
                changed = connection.execute("""UPDATE outbox SET status='SUPERSEDED',error=NULL
                    WHERE complaint_id=? AND version>=? AND status IN ('CONFLICT','PENDING','FAILED')""",
                    (current['complaint_id'], current['version']))
                status, affected = 'SUPERSEDED', changed.rowcount
            else:
                connection.execute("""UPDATE outbox SET status='PENDING',attempts=0,next_attempt=0,
                    receipt=NULL,error=NULL WHERE id=?""", (event_id,))
                status, affected = 'PENDING', 1
            event(connection, current['complaint_id'], 'DELIVERY_CONFLICT_RESOLVED',
                  {'event_id': event_id, 'action': body.action, 'remote_version': body.remote_version,
                   'affected_events': affected, 'note': body.note.strip()})
        return {'status': status, 'affected_events': affected}
