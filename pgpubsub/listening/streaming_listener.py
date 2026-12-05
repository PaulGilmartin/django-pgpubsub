import asyncio
from collections.abc import Iterable
from enum import Enum

from django.db import DEFAULT_DB_ALIAS, connections
from psycopg import AsyncConnection

from pgpubsub.channel import (
    BaseChannel,
    ChannelNotification,
    ChannelReference,
    resolve_channels,
)
from pgpubsub.listening.receiver import (
    listen_to_channels_async,
    receive_notifications,
)


class StreamingListenerState(Enum):
    STOPPED = 'stopped'
    RUNNING = 'running'
    FAILED = 'failed'


class StreamingListener:
    """Receive PostgreSQL notifications and fan them out within one event loop."""

    def __init__(
        self,
        channels: Iterable[ChannelReference] | None = None,
        using: str = DEFAULT_DB_ALIAS,
    ):
        self.channels: tuple[type[BaseChannel], ...] = tuple(
            resolve_channels(channels)
        )
        self.using = using
        self.state = StreamingListenerState.STOPPED
        self.failure: BaseException | None = None
        self._connection: AsyncConnection | None = None
        self._receive_task: asyncio.Task[None] | None = None
        self._subscribers: set[asyncio.Queue[ChannelNotification]] = set()

    async def start(self) -> None:
        """Open the LISTEN session and start receiving in a background task."""
        if self.state is StreamingListenerState.RUNNING:
            return

        self.failure = None
        django_connection = connections[self.using]
        connection = await AsyncConnection.connect(
            **django_connection.get_connection_params()
        )

        try:
            await listen_to_channels_async(connection, self.channels)
        except BaseException:
            await connection.close()
            raise

        self._connection = connection
        self.state = StreamingListenerState.RUNNING
        self._receive_task = asyncio.create_task(self._receive())

    async def stop(self) -> None:
        """Stop receipt and close the dedicated PostgreSQL connection."""
        task = self._receive_task
        self._receive_task = None

        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        connection = self._connection
        self._connection = None
        if connection is not None:
            await connection.close()

        self.state = StreamingListenerState.STOPPED

    async def _receive(self) -> None:
        try:
            async for notification in receive_notifications(self._connection):
                self._fan_out(notification)
        except asyncio.CancelledError:
            raise
        except BaseException as exc:
            self.failure = exc
            self.state = StreamingListenerState.FAILED

    def _fan_out(self, notification: ChannelNotification) -> None:
        for subscriber in self._subscribers:
            subscriber.put_nowait(notification)
