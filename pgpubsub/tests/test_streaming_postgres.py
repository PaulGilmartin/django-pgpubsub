"""Streaming tests that talk to a real PostgreSQL database.

test_streaming_listener.py mocks the connection to test the listener's logic.
These tests check the whole path: a NOTIFY committed by Django is received on
the listener's own async connection and delivered to a subscriber.
"""
import asyncio
import datetime
import json
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import pytest
from asgiref.sync import sync_to_async
from django.db import connections

from pgpubsub import StreamingListener, notify
from pgpubsub.channel import TriggerPayload
from pgpubsub.models import Notification
from pgpubsub.tests.channels import (
    AuthorTriggerChannel,
    PostReads,
    PostReadsPayload,
    ReadsPayload,
    StreamOnlyReads,
    TagTriggerChannel,
)
from pgpubsub.tests.models import Author, Tag

T = TypeVar('T')

TIMEOUT = 5


async def _next(notifications: Any) -> Any:
    return await asyncio.wait_for(anext(notifications), TIMEOUT)


async def _in_thread(func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run blocking Django code and close the thread's database connections."""

    def run() -> T:
        try:
            return func(*args, **kwargs)
        finally:
            connections.close_all()

    return await sync_to_async(run, thread_sensitive=False)()


@pytest.mark.django_db(transaction=True)
def test_a_committed_notify_reaches_every_subscriber():
    async def run():
        listener = StreamingListener([PostReads])
        await listener.start()
        payload = PostReadsPayload(model_id=7, date=datetime.date(2021, 1, 2))
        try:
            async with listener.stream(PostReads) as first:
                async with listener.stream(PostReads) as second:
                    await _in_thread(notify, PostReads, payload)

                    first_notification = await _next(first)
                    second_notification = await _next(second)
        finally:
            await listener.stop()

        for notification in (first_notification, second_notification):
            assert notification.channel is PostReads
            assert notification.payload == payload

    asyncio.run(run())


@pytest.mark.django_db(transaction=True)
def test_a_trigger_notification_carries_a_typed_model_payload():
    async def run():
        listener = StreamingListener([AuthorTriggerChannel])
        await listener.start()
        try:
            async with listener.stream(AuthorTriggerChannel) as notifications:
                await _in_thread(Author.objects.create, name='Billy')
                notification = await _next(notifications)
        finally:
            await listener.stop()

        payload = notification.payload
        assert isinstance(payload, TriggerPayload)
        assert payload.old is None
        assert isinstance(payload.new, Author)
        assert payload.new.name == 'Billy'

    asyncio.run(run())


@pytest.mark.django_db(transaction=True)
def test_a_channel_with_only_a_trigger_streams_without_a_listener():
    async def run():
        listener = StreamingListener([TagTriggerChannel])
        await listener.start()
        try:
            async with listener.stream(TagTriggerChannel) as notifications:
                await _in_thread(Tag.objects.create, name='python')
                notification = await _next(notifications)
        finally:
            await listener.stop()

        assert notification.channel is TagTriggerChannel
        assert notification.payload.old is None
        assert notification.payload.new.name == 'python'

    asyncio.run(run())


@pytest.mark.django_db(transaction=True)
def test_a_notify_only_channel_without_a_listener_can_be_streamed():
    async def run():
        listener = StreamingListener([StreamOnlyReads])
        await listener.start()
        payload = ReadsPayload(model_id=3, model_type='Post')
        try:
            async with listener.stream(StreamOnlyReads) as notifications:
                await _in_thread(notify, StreamOnlyReads, payload)
                notification = await _next(notifications)
        finally:
            await listener.stop()

        assert notification.channel is StreamOnlyReads
        assert notification.payload == payload

    asyncio.run(run())


@pytest.mark.django_db(transaction=True)
def test_streaming_leaves_stored_notifications_for_processing_workers():
    # AuthorTriggerChannel sets lock_notifications = True, so the trigger
    # stores a Notification row. Streaming must neither claim nor delete it.
    async def run():
        listener = StreamingListener([AuthorTriggerChannel])
        await listener.start()
        try:
            async with listener.stream(AuthorTriggerChannel) as notifications:
                await _in_thread(Author.objects.create, name='Billy')
                await _next(notifications)
        finally:
            await listener.stop()

    asyncio.run(run())

    assert Notification.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_a_notification_is_not_delivered_to_a_stream_for_another_channel():
    async def run():
        listener = StreamingListener([PostReads, AuthorTriggerChannel])
        await listener.start()
        try:
            async with listener.stream(AuthorTriggerChannel) as notifications:
                await _in_thread(
                    notify,
                    PostReads,
                    PostReadsPayload(model_id=1, date=datetime.date.today()),
                )
                await _in_thread(Author.objects.create, name='Billy')
                notification = await _next(notifications)
        finally:
            await listener.stop()

        assert notification.channel is AuthorTriggerChannel

    asyncio.run(run())


def _raw_notify(channel: type[Any], payload: str) -> None:
    with connections['default'].cursor() as cursor:
        cursor.execute(
            'select pg_notify(%s, %s)', [channel.listen_safe_name(), payload]
        )


@pytest.mark.django_db(transaction=True)
def test_a_recovery_nudge_or_bad_payload_does_not_break_the_stream():
    # process_stored_notifications() notifies with an empty payload; a
    # malformed payload could come from anything else that can NOTIFY.
    async def run():
        listener = StreamingListener([PostReads])
        await listener.start()
        connection = listener._connection
        payload = PostReadsPayload(model_id=7, date=datetime.date(2021, 1, 2))
        try:
            async with listener.stream(PostReads) as notifications:
                await _in_thread(_raw_notify, PostReads, '')
                await _in_thread(_raw_notify, PostReads, 'not json')
                await _in_thread(notify, PostReads, payload)
                notification = await _next(notifications)

            assert notification.payload == payload
            assert listener.state.value == 'running'
            assert listener.failure is None
            # The same connection was kept: no teardown and reconnect.
            assert listener._connection is connection
        finally:
            await listener.stop()

    asyncio.run(run())


# --- SSE through the ASGI application -------------------------------------


def _http_scope(path: str) -> dict[str, Any]:
    return {
        'type': 'http',
        'asgi': {'version': '3.0'},
        'http_version': '1.1',
        'method': 'GET',
        'scheme': 'http',
        'path': path,
        'raw_path': path.encode(),
        'query_string': b'',
        'root_path': '',
        'headers': [(b'host', b'localhost')],
        'client': ('127.0.0.1', 12345),
        'server': ('localhost', 80),
    }


async def _until(condition: Callable[[], bool]) -> None:
    async def poll() -> None:
        while not condition():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), TIMEOUT)


@pytest.mark.django_db(transaction=True)
def test_sse_view_streams_a_notification_and_cleans_up_on_disconnect():
    from pgpubsub.tests.asgi import application as asgi_application
    from pgpubsub.tests.streaming import streaming_listener

    # The test drives the app with plain dicts, as a server would at runtime.
    application: Any = asgi_application

    async def run():
        # 1. The ASGI server starts the process: lifespan startup starts the
        #    one shared listener.
        lifespan_in: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        lifespan_out: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        lifespan = asyncio.create_task(
            application({'type': 'lifespan'}, lifespan_in.get, lifespan_out.put)
        )
        await lifespan_in.put({'type': 'lifespan.startup'})
        startup = await asyncio.wait_for(lifespan_out.get(), TIMEOUT)
        assert startup == {'type': 'lifespan.startup.complete'}

        # 2. A client opens the SSE endpoint.
        request_in: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        await request_in.put({'type': 'http.request', 'body': b''})
        sent: list[dict[str, Any]] = []

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)

        request = asyncio.create_task(
            application(_http_scope('/events/authors/'), request_in.get, send)
        )
        await _until(lambda: len(streaming_listener._subscribers) == 1)

        # 3. A row is inserted; the trigger notifies; the client gets an event.
        await _in_thread(Author.objects.create, name='Billy')
        await _until(
            lambda: any(b'event: author' in m.get('body', b'') for m in sent)
        )

        start = next(m for m in sent if m['type'] == 'http.response.start')
        assert start['status'] == 200
        headers = {k.lower(): v for k, v in start['headers']}
        assert headers[b'content-type'] == b'text/event-stream'
        body = b''.join(m.get('body', b'') for m in sent)
        data_line = next(
            line for line in body.decode().splitlines()
            if line.startswith('data: ')
        )
        data = json.loads(data_line.removeprefix('data: '))
        assert data['old'] is None
        assert data['new']['name'] == 'Billy'

        # 4. The client disconnects; its subscription is removed.
        await request_in.put({'type': 'http.disconnect'})
        await asyncio.wait_for(request, TIMEOUT)
        assert len(streaming_listener._subscribers) == 0

        # 5. Lifespan shutdown stops the listener.
        await lifespan_in.put({'type': 'lifespan.shutdown'})
        shutdown = await asyncio.wait_for(lifespan_out.get(), TIMEOUT)
        assert shutdown == {'type': 'lifespan.shutdown.complete'}
        await asyncio.wait_for(lifespan, TIMEOUT)

    asyncio.run(run())
