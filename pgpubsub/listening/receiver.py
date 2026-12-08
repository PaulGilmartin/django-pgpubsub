from collections.abc import AsyncGenerator, Iterable
from typing import Any

from psycopg import AsyncConnection, Connection, Notify

from pgpubsub.channel import (
    BaseChannel,
    ChannelNotification,
    ChannelReference,
    Payload,
    resolve_channels,
)


async def listen_to_channels_async(
    connection: AsyncConnection,
    channels: Iterable[ChannelReference] | None = None,
) -> None:
    """Subscribe an async psycopg connection to the selected channels."""
    resolved_channels = resolve_channels(channels)

    async with connection.transaction():
        async with connection.cursor() as cursor:
            for channel in resolved_channels:
                await cursor.execute(f'LISTEN {channel.listen_safe_name()};')


async def receive_notifications(
    connection: AsyncConnection,
) -> AsyncGenerator[ChannelNotification[Payload], None]:
    """Yield deserialized notifications without blocking the event loop.

    Cancellation propagates to psycopg's async notification generator, which
    releases its connection lock before this iterator exits.
    """
    async for notification in connection.notifies():
        yield ChannelNotification.from_notify(notification)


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
