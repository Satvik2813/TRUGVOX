"""Online dashboard view of processed results read back from Supabase.

Supabase RLS limits rows to the server session's membership. Rows are then filtered again with the
local principal's store, region and HR scope. Offline mode never makes this request.
"""
import asyncio

from fastapi import Depends, HTTPException, Query

from backend.access import allowed, principal
from backend.transports import OfflineError, ProviderError



def _channel(payload):
    # The delivered payload keeps the original intake record under source_payload.
    return payload.get('channel') or (payload.get('source_payload') or {}).get('channel')

def register_cloud_results(app, auth, cloud, mode, enabled):
    @app.get('/api/v1/cloud/results', dependencies=[Depends(auth)])
    async def cloud_results(limit: int = Query(default=200, ge=1, le=1000)):
        if mode != 'online':
            return {'status': 'OFFLINE', 'detail': 'Offline mode reads the local database only.', 'rows': []}
        if cloud is None or not enabled:
            return {'status': 'NOT_CONFIGURED', 'detail': 'Supabase delivery is not configured for this server.', 'rows': []}
        user = principal.get()
        if user is None:  # fail closed: never return unscoped cloud rows
            raise HTTPException(401, 'Authenticated principal required')
        try:
            rows = await asyncio.to_thread(cloud.adapter.cloud_results, limit)
        except (OfflineError, ProviderError) as error:
            return {'status': 'UNAVAILABLE', 'detail': str(error), 'rows': []}
        visible = []
        for row in rows if isinstance(rows, list) else []:
            complaint = row.get('complaint') or {}
            scope = {'region': complaint.get('region'), 'store_id': complaint.get('store_id'),
                     'sensitive_hr': bool(complaint.get('sensitive_hr'))}
            review = complaint.get('human_review') or None
            token = principal.set(user)
            try:
                if not allowed(scope, review):
                    continue
            finally:
                principal.reset(token)
            visible.append({
                'id': row.get('id'), 'complaint_id': row.get('complaint_id'), 'model_version': row.get('model_version'),
                'issue_type_id': row.get('issue_type_id'), 'severity': row.get('severity'), 'actionable': row.get('actionable'),
                'confidence': row.get('confidence'), 'created_at': row.get('created_at'), 'evidence': row.get('evidence'),
                'evidence_source': row.get('evidence_source'), 'store_id': complaint.get('store_id'),
                'region': complaint.get('region'), 'text': complaint.get('original_text'),
                'channel': _channel(complaint.get('payload') or {}), 'complaint_version': complaint.get('version'),
                'human_review': review})
        return {'status': 'ONLINE', 'detail': 'Read from Supabase under row-level security.', 'rows': visible}
