import asyncio
import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from psycopg import Notify

from pgpubsub.channel import ChannelNotification
from pgpubsub.listening.streaming_listener import (
    StreamingListener,
    StreamingListenerNotRunning,
    StreamingListenerState,
    StreamingSubscriberOverflow,
)
from pgpubsub.tests.channels import MediaTriggerChannel, PostReads


def test_streaming_listener_start_and_stop_are_idempotent():
    async def run():
        connection = AsyncMock()
        receive_started = asyncio.Event()

        async def receive_notifications(_connection):
            receive_started.set()
            await asyncio.Event().wait()
            yield

        listener = StreamingListener([PostReads])

        with patch(
            'pgpubsub.listening.streaming_listener.AsyncConnection.connect',
            return_value=connection,
        ) as connect, patch(
            'pgpubsub.listening.streaming_listener.connections'
        ) as connections, patch(
            'pgpubsub.listening.streaming_listener.listen_to_channels_async',
            new_callable=AsyncMock,
        ) as listen, patch(
            'pgpubsub.listening.streaming_listener.receive_notifications',
            side_effect=receive_notifications,
        ):
            connections['default'].get_connection_params.return_value = {}
            await listener.start()
            await receive_started.wait()
            await listener.start()

            assert listener.state is StreamingListenerState.RUNNING
            connect.assert_awaited_once()
            listen.assert_awaited_once_with(connection, listener.channels)

            await listener.stop()
            await listener.stop()

        connection.close.assert_awaited_once_with()
        assert listener.state is StreamingListenerState.STOPPED

    asyncio.run(run())


def test_streaming_listener_fans_out_to_every_subscriber():
    listener = StreamingListener([PostReads])
    first = asyncio.Queue()
    second = asyncio.Queue()
    first_subscriber = MagicMock()
    first_subscriber.channels = {PostReads}
    first_subscriber.queue = first
    second_subscriber = MagicMock()
    second_subscriber.channels = {PostReads}
    second_subscriber.queue = second
    listener._subscribers.update((first_subscriber, second_subscriber))
    notification = MagicMock(spec=ChannelNotification, channel=PostReads)

    listener._fan_out(notification)

    assert first.get_nowait() is notification
    assert second.get_nowait() is notification


def test_streaming_listener_records_receive_failure():
    async def run():
        connection = AsyncMock()
        failure = RuntimeError('connection failed')
        failed = asyncio.Event()

        async def receive_notifications(_connection):
            try:
                raise failure
                yield
            finally:
                failed.set()

        listener = StreamingListener([PostReads])

        with patch(
            'pgpubsub.listening.streaming_listener.AsyncConnection.connect',
            return_value=connection,
        ), patch(
            'pgpubsub.listening.streaming_listener.connections'
        ) as connections, patch(
            'pgpubsub.listening.streaming_listener.listen_to_channels_async',
            new_callable=AsyncMock,
        ), patch(
            'pgpubsub.listening.streaming_listener.receive_notifications',
            side_effect=receive_notifications,
        ):
            connections['default'].get_connection_params.return_value = {}
            await listener.start()
            await failed.wait()

            assert listener.state is StreamingListenerState.FAILED
            assert listener.failure is failure

            await listener.stop()

    asyncio.run(run())


def test_stream_filters_channels_and_cleans_up_on_exit():
    async def run():
        listener = StreamingListener([PostReads, MediaTriggerChannel])
        listener.state = StreamingListenerState.RUNNING
        matching = ChannelNotification.from_notify(
            Notify(
                PostReads.listen_safe_name(),
                PostReads(
                    model_id=1,
                    date=datetime.date(2026, 12, 5),
                ).serialize(),
                123,
            )
        )
        other = MagicMock(
            spec=ChannelNotification,
            channel=MediaTriggerChannel,
        )

        async with listener.stream([PostReads]) as notifications:
            assert len(listener._subscribers) == 1
            listener._fan_out(other)
            listener._fan_out(matching)
            assert await anext(notifications) is matching

        assert listener._subscribers == set()

    asyncio.run(run())


def test_stream_cleans_up_when_consumer_is_cancelled():
    async def run():
        listener = StreamingListener([PostReads])
        listener.state = StreamingListenerState.RUNNING
        entered = asyncio.Event()

        async def consume():
            async with listener.stream() as notifications:
                entered.set()
                await anext(notifications)

        task = asyncio.create_task(consume())
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert listener._subscribers == set()

    asyncio.run(run())


def test_stream_disconnects_only_overflowed_subscriber():
    async def run():
        listener = StreamingListener([PostReads], max_queue_size=1)
        listener.state = StreamingListenerState.RUNNING
        notification = MagicMock(
            spec=ChannelNotification,
            channel=PostReads,
        )

        async with listener.stream() as slow, listener.stream() as fast:
            listener._fan_out(notification)
            assert await anext(fast) is notification

            listener._fan_out(notification)
            assert await anext(fast) is notification

            with pytest.raises(StreamingSubscriberOverflow):
                await anext(slow)
            assert len(listener._subscribers) == 1

    asyncio.run(run())


def test_stream_requires_a_running_listener():
    async def run():
        listener = StreamingListener([PostReads])

        with pytest.raises(StreamingListenerNotRunning):
            async with listener.stream():
                pass

    asyncio.run(run())
