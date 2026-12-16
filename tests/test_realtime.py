import asyncio
import json

import httpx
from fastapi.testclient import TestClient
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from backend.access import Principal
from backend.app import create_app
from backend.delivery import SupabaseDelivery
from backend.realtime import WorkspaceRealtime
from backend.transports import SupabaseAdapter
from tests.test_offline import AUTH


def test_realtime_offline_is_authenticated(tmp_path):
    with TestClient(create_app(tmp_path, 'test-token')) as client:
        assert client.get('/api/v1/cloud/activity').status_code == 401
        assert client.get('/api/v1/cloud/activity', headers=AUTH).json() == {'status': 'offline', 'activity': []}


def test_websocket_join_heartbeat_readback_and_scope():
    async def exercise():
        calls = []
        received_heartbeat = asyncio.Event()
        base = dict(organization_id='org', region='West', store_id='S1', sensitive_hr=False,
                    created_at='2026-12-16T12:00:00Z', resource='complaints')

        def readback(request):
            assert request.headers['Authorization'] == 'Bearer user'
            assert request.url.params['organization_id'] == 'eq.org'
            calls.append(request)
            return httpx.Response(200, json=[
                dict(base, id=1), dict(base, id=2, store_id='S2'),
                dict(base, id=3, sensitive_hr=True), dict(base, id=4, organization_id='other'),
            ])

        async def local_realtime(socket):
            join = json.loads(await socket.recv())
            assert join['event'] == 'phx_join'
            assert join['payload']['access_token'] == 'user'
            subscription = join['payload']['config']['postgres_changes'][0]
            assert subscription == {'event': 'INSERT', 'schema': 'public', 'table': 'workspace_signals',
                                    'filter': 'organization_id=eq.org'}
            await socket.send(json.dumps(dict(topic=join['topic'], ref=join['ref'], event='phx_reply',
                payload={'status': 'ok', 'response': {'postgres_changes': [dict(subscription, id=12)]}})))
            await socket.send(json.dumps(dict(topic=join['topic'], event='postgres_changes',
                payload={'data': {'schema': 'public', 'table': 'workspace_signals', 'type': 'INSERT',
                                  'record': {'original_text': 'Never forward frame content'}}})))
            heartbeat = json.loads(await socket.recv())
            assert heartbeat['topic'] == 'phoenix' and heartbeat['event'] == 'heartbeat'
            await socket.send(json.dumps(dict(topic='phoenix', ref=heartbeat['ref'], event='phx_reply',
                                             payload={'status': 'ok'})))
            received_heartbeat.set()
            await socket.wait_closed()

        async with serve(local_realtime, '127.0.0.1', 0) as server:
            port = server.sockets[0].getsockname()[1]
            with httpx.Client(transport=httpx.MockTransport(readback)) as client:
                adapter = SupabaseAdapter(client, 'https://example.test', 'key', 'user', enabled=True)

                def connector(url, **kwargs):
                    assert url.startswith('wss://example.test/realtime/v1/websocket?')
                    return connect(f'ws://127.0.0.1:{port}', **kwargs)

                realtime = WorkspaceRealtime(SupabaseDelivery(adapter, 'org'), connector=connector, heartbeat_seconds=.1)
                task = asyncio.create_task(realtime.run())
                try:
                    await asyncio.wait_for(received_heartbeat.wait(), 3)
                    for _ in range(30):
                        if len(calls) >= 2:
                            break
                        await asyncio.sleep(.01)
                    assert len(calls) >= 2
                    result = realtime.visible_activity(Principal('viewer', 'viewer', ('West',), ('S1',)))
                    assert result == {'status': 'connected', 'activity': [
                        {'id': 1, 'created_at': base['created_at'], 'resource': 'complaints'}
                    ]}
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                assert realtime.rows == () and realtime.status == 'offline'

    asyncio.run(exercise())


def test_realtime_reconnects_and_reloads_recent_activity():
    async def exercise():
        attempts = []
        readbacks = []
        async def local_realtime(socket):
            join = json.loads(await socket.recv())
            attempts.append(join)
            reply = dict(topic=join['topic'], ref='1', event='phx_reply')
            if len(attempts) == 1:
                await socket.send(json.dumps(dict(reply, payload={'status': 'error'})))
                return
            await socket.send(json.dumps(dict(reply, payload={'status': 'ok',
                'response': {'postgres_changes': [{'id': 1}]}})))
            await socket.wait_closed()

        def readback(request):
            readbacks.append(request.url.path)
            return httpx.Response(200, json=[])

        async with serve(local_realtime, '127.0.0.1', 0) as server:
            port = server.sockets[0].getsockname()[1]
            with httpx.Client(transport=httpx.MockTransport(readback)) as client:
                adapter = SupabaseAdapter(client, 'https://example.test', 'key', 'user', enabled=True)
                realtime = WorkspaceRealtime(SupabaseDelivery(adapter, 'org'),
                    connector=lambda url, **kwargs: connect(f'ws://127.0.0.1:{port}', **kwargs))
                task = asyncio.create_task(realtime.run())
                try:
                    async with asyncio.timeout(4):
                        while realtime.status != 'connected':
                            await asyncio.sleep(.01)
                    assert len(attempts) == 2
                    assert readbacks == ['/rest/v1/workspace_signals']
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    asyncio.run(exercise())
