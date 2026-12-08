import asyncio
from typing import cast
from unittest.mock import AsyncMock

from asgiref.typing import Scope

from pgpubsub.listening.asgi import StreamingListenerApplication


def test_streaming_listener_application_handles_lifespan():
    async def run():
        application = AsyncMock()
        listener = AsyncMock()
        wrapped = StreamingListenerApplication(application, listener)
        messages = iter(
            [
                {'type': 'lifespan.startup'},
                {'type': 'lifespan.shutdown'},
            ]
        )
        sent = []

        async def receive():
            return next(messages)

        async def send(message):
            sent.append(message)

        await wrapped(cast(Scope, {'type': 'lifespan'}), receive, send)

        listener.start.assert_awaited_once_with()
        listener.stop.assert_awaited_once_with()
        application.assert_not_awaited()
        assert sent == [
            {'type': 'lifespan.startup.complete'},
            {'type': 'lifespan.shutdown.complete'},
        ]

    asyncio.run(run())


def test_streaming_listener_application_delegates_http():
    async def run():
        application = AsyncMock()
        listener = AsyncMock()
        wrapped = StreamingListenerApplication(application, listener)
        scope = cast(Scope, {'type': 'http'})
        receive = AsyncMock()
        send = AsyncMock()

        await wrapped(scope, receive, send)

        application.assert_awaited_once_with(scope, receive, send)
        listener.start.assert_not_awaited()
        listener.stop.assert_not_awaited()

    asyncio.run(run())


def test_streaming_listener_application_reports_startup_failure():
    async def run():
        application = AsyncMock()
        listener = AsyncMock()
        listener.start.side_effect = RuntimeError('database unavailable')
        wrapped = StreamingListenerApplication(application, listener)
        sent = []

        async def receive():
            return {'type': 'lifespan.startup'}

        async def send(message):
            sent.append(message)

        await wrapped(cast(Scope, {'type': 'lifespan'}), receive, send)

        assert sent == [
            {
                'type': 'lifespan.startup.failed',
                'message': 'database unavailable',
            }
        ]
        listener.stop.assert_not_awaited()

    asyncio.run(run())
