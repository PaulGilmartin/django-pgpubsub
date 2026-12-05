import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from pgpubsub.channel import ChannelNotification
from pgpubsub.listening.streaming_listener import (
    StreamingListener,
    StreamingListenerState,
)
from pgpubsub.tests.channels import PostReads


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
    listener._subscribers.update((first, second))
    notification = MagicMock(spec=ChannelNotification)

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
