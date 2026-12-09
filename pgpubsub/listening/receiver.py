import logging
from collections.abc import AsyncGenerator, Iterable
from typing import Any

from psycopg import AsyncConnection, Connection, Notify

from pgpubsub.channel import (
    BaseChannel,
    ChannelNotification,
    ChannelReference,
    Payload,
    resolve_streaming_channels,
)


logger = logging.getLogger(__name__)


async def listen_to_channels_async(
    connection: AsyncConnection,
    channels: Iterable[ChannelReference],
) -> None:
    """Subscribe an async psycopg connection to the selected channels."""
    resolved_channels = resolve_streaming_channels(channels)

    async with connection.transaction():
        async with connection.cursor() as cursor:
            for channel in resolved_channels:
                await cursor.execute(f'LISTEN {channel.listen_safe_name()};')


async def receive_notifications(
    connection: AsyncConnection,
    channels: Iterable[type[BaseChannel[Payload]]] = (),
) -> AsyncGenerator[ChannelNotification[Payload], None]:
    """Yield deserialized notifications without blocking the event loop.

    Cancellation propagates to psycopg's async notification generator, which
    releases its connection lock before this iterator exits.
    """
    async for notification in connection.notifies():
        if notification.payload == '':
            # process_stored_notifications() sends an empty payload to tell
            # processing listeners to recover stored rows. There is nothing
            # to stream.
            continue
        try:
            channel_notification = ChannelNotification.from_notify(
                notification, channels
            )
        except Exception:
            # One bad payload must not take down the shared connection and
            # every open stream with it.
            logger.exception(
                f'Skipping undecodable notification on {notification.channel}'
            )
            continue
        yield channel_notification


class NotificationReceiver:
    def __init__(self, conn: Connection[Any]):
        self.connection = conn
        self.notifies: list[Notify] = []
        self.connection.add_notify_handler(self._notify_handler)

    def _notify_handler(self, notification: Notify) -> None:
        self.notifies.append(notification)

    def poll(self) -> None:
        """Dispatch pending notifications from the socket without executing a query."""
        self.connection.pgconn.consume_input()

    def stop(self) -> None:
        self.connection.remove_notify_handler(self._notify_handler)
