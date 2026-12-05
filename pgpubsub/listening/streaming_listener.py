import asyncio
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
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


class StreamingListenerNotRunning(RuntimeError):
    pass


class StreamingSubscriberOverflow(RuntimeError):
    pass


@dataclass(eq=False)
class _Subscriber:
    channels: frozenset[type[BaseChannel]]
    queue: asyncio.Queue[ChannelNotification | BaseException]


class StreamingListener:
    """Receive PostgreSQL notifications and fan them out within one event loop."""

    def __init__(
        self,
        channels: Iterable[ChannelReference] | None = None,
        using: str = DEFAULT_DB_ALIAS,
        max_queue_size: int = 100,
    ):
        if max_queue_size <= 0:
            raise ValueError('max_queue_size must be greater than zero')

        self.channels: tuple[type[BaseChannel], ...] = tuple(
            resolve_channels(channels)
        )
        self.using = using
        self.max_queue_size = max_queue_size
        self.state = StreamingListenerState.STOPPED
        self.failure: BaseException | None = None
        self._connection: AsyncConnection | None = None
        self._receive_task: asyncio.Task[None] | None = None
        self._subscribers: set[_Subscriber] = set()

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

    @asynccontextmanager
    async def stream(
        self,
        channels: Iterable[ChannelReference] | None = None,
        max_queue_size: int | None = None,
    ) -> AsyncIterator[AsyncIterator[ChannelNotification]]:
        """Register a bounded request stream for matching notifications.

        1. Validate that the listener is running and resolve the requested channels.
        2. Create and register a bounded, request-local notification queue.
        3. Yield an async iterator over notifications placed in that queue by
           the PostgreSQL listening task started by ``start()``.
        4. Unregister the queue when the context exits or the request is cancelled.
        """
        if self.state is not StreamingListenerState.RUNNING:
            raise StreamingListenerNotRunning(
                'StreamingListener must be running before opening a stream'
            )

        selected_channels = (
            self.channels
            if channels is None
            else tuple(resolve_channels(channels))
        )
        unavailable_channels = set(selected_channels).difference(self.channels)
        if unavailable_channels:
            raise ValueError(
                'Stream channels must be configured on the StreamingListener'
            )

        queue_size = (
            self.max_queue_size
            if max_queue_size is None
            else max_queue_size
        )
        if queue_size <= 0:
            raise ValueError('max_queue_size must be greater than zero')

        subscriber = _Subscriber(
            channels=frozenset(selected_channels),
            queue=asyncio.Queue(maxsize=queue_size),
        )
        self._subscribers.add(subscriber)

        async def notifications() -> AsyncIterator[ChannelNotification]:
            while True:
                # Pause this request task without blocking the event loop.
                # The background task started by start() asynchronously waits
                # on PostgreSQL's listening connection, then _fan_out() places
                # each matching notification in this request's private queue.
                item = await subscriber.queue.get()
                if isinstance(item, BaseException):
                    raise item
                yield item

        try:
            yield notifications()
        finally:
            self._subscribers.discard(subscriber)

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
        for subscriber in tuple(self._subscribers):
            if notification.channel not in subscriber.channels:
                continue
            try:
                # This makes a request waiting on subscriber.queue.get() ready
                # to resume on the next event-loop scheduling opportunity.
                subscriber.queue.put_nowait(notification)
            except asyncio.QueueFull:
                self._disconnect_overflowed_subscriber(subscriber)

    def _disconnect_overflowed_subscriber(self, subscriber: _Subscriber) -> None:
        self._subscribers.discard(subscriber)
        while not subscriber.queue.empty():
            subscriber.queue.get_nowait()
        subscriber.queue.put_nowait(
            StreamingSubscriberOverflow(
                'Notification stream disconnected because its queue overflowed'
            )
        )
