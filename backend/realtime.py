"""Server-side Supabase activity stream with bounded, scope-filtered readback."""
import asyncio
import json
import os
import time
from urllib.parse import urlencode, urlsplit, urlunsplit

from fastapi import Depends
from websockets.asyncio.client import connect

from backend.access import principal
from backend.delivery import SupabaseDelivery

TOPIC = 'realtime:trugvox-activity'
TABLE = 'workspace_signals'


class WorkspaceRealtime:
    def __init__(self, cloud=None, *, connector=connect, heartbeat_seconds=15):
        self.cloud = cloud
        self.connector = connector
        self.heartbeat_seconds = heartbeat_seconds
        self.status = 'offline' if cloud is None else 'connecting'
        self.rows = ()

    def visible_activity(self, user):
        return {
            'status': self.status,
            'activity': [
                {'id': row['id'], 'resource': row['resource'], 'created_at': row['created_at']}
                for row in self.rows
                if (not user.regions or row['region'] in user.regions)
                and (not user.stores or row['store_id'] in user.stores)
                and (not row['sensitive_hr'] or user.hr_access)
            ][:20],
        }

    def _token(self):
        adapter = self.cloud.adapter
        if adapter.session is not None:
            return adapter.session.token()
        return adapter.headers['Authorization'].removeprefix('Bearer ')

    def _recent(self):
        adapter = self.cloud.adapter
        result = adapter.request('GET', adapter.url + '/rest/v1/' + TABLE, headers=adapter.headers, params={
            'organization_id': 'eq.' + self.cloud.organization_id,
            'select': 'id,organization_id,region,store_id,sensitive_hr,resource,created_at',
            'order': 'id.desc', 'limit': '100',
        }).json()
        return tuple(row for row in result if row['organization_id'] == self.cloud.organization_id)

    async def listen(self):
        adapter = self.cloud.adapter
        endpoint = urlsplit(adapter.url)
        query = urlencode({'apikey': adapter.headers['apikey'], 'vsn': '1.0.0'})
        url = urlunsplit(('wss', endpoint.netloc, endpoint.path + '/realtime/v1/websocket', query, ''))
        # REST can refresh an expired seed token before joining the WebSocket.
        if adapter.session is not None:
            await asyncio.to_thread(self._recent)
        async with self.connector(url, proxy=None, open_timeout=10, close_timeout=2, max_size=256_000) as socket:
            token = await asyncio.to_thread(self._token)
            await socket.send(json.dumps({'topic': TOPIC, 'event': 'phx_join', 'ref': '1', 'payload': {
                'access_token': token,
                'config': {'broadcast': {'self': False}, 'presence': {'key': ''}, 'postgres_changes': [
                    {'event': 'INSERT', 'schema': 'public', 'table': TABLE,
                     'filter': 'organization_id=eq.' + self.cloud.organization_id}
                ]},
            }}))
            response = json.loads(await asyncio.wait_for(socket.recv(), 10))
            if (response.get('event') != 'phx_reply' or response.get('ref') != '1'
                    or response.get('payload', {}).get('status') != 'ok'
                    or not response['payload'].get('response', {}).get('postgres_changes')):
                raise RuntimeError('Realtime subscription was rejected')

            self.rows = await asyncio.to_thread(self._recent)
            self.status = 'connected'
            deadline = time.monotonic() + self.heartbeat_seconds
            sequence = 1
            pending = None
            dirty = False
            while True:
                try:
                    frame = json.loads(await asyncio.wait_for(socket.recv(), max(0, deadline - time.monotonic())))
                except TimeoutError:
                    if pending is not None:
                        raise RuntimeError('Realtime heartbeat timed out') from None
                    if await asyncio.to_thread(self._token) != token:
                        return  # Rejoin with the refreshed authorization.
                    sequence += 1
                    pending = str(sequence)
                    await socket.send(json.dumps({'topic': 'phoenix', 'event': 'heartbeat', 'ref': pending, 'payload': {}}))
                    if dirty:
                        self.rows = await asyncio.to_thread(self._recent)
                        dirty = False
                    deadline = time.monotonic() + self.heartbeat_seconds
                    continue
                event = frame.get('event')
                if event == 'phx_reply' and pending is not None and frame.get('ref') == pending:
                    if frame.get('payload', {}).get('status') != 'ok':
                        raise RuntimeError('Realtime heartbeat rejected')
                    pending = None
                if frame.get('topic') != TOPIC:
                    continue
                if event in ('phx_error', 'phx_close') or (
                        event == 'system' and frame.get('payload', {}).get('status') == 'error'):
                    raise RuntimeError('Realtime channel disconnected')
                data = frame.get('payload', {}).get('data', {})
                if event == 'postgres_changes' and (data.get('schema'), data.get('table'), data.get('type')) == ('public', TABLE, 'INSERT'):
                    dirty = True  # Batch bursts and use RLS-scoped REST readback.

    async def run(self):
        backoff = 1
        try:
            while True:
                try:
                    await self.listen()
                except Exception:
                    # Neither credentials nor raw provider messages enter application logs.
                    if self.status == 'connected':
                        backoff = 1
                    self.status, self.rows = 'reconnecting', ()
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 30)
                else:
                    self.status, self.rows = 'connecting', ()
                    backoff = 1
        finally:
            self.status, self.rows = 'offline', ()


def register_realtime(app, worker, auth):
    handler = worker.handler
    cloud = handler if isinstance(handler, SupabaseDelivery) else getattr(handler, 'cloud', None)
    realtime = WorkspaceRealtime(cloud if worker.enabled and os.getenv('TRUGVOX_REALTIME_ENABLED') == '1' else None)

    @app.get('/api/v1/cloud/activity', dependencies=[Depends(auth)])
    async def activity():
        return realtime.visible_activity(principal.get())

    return realtime
