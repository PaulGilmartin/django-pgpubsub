import select
from contextlib import contextmanager
from typing import Iterator

import psycopg
from django.db import DEFAULT_DB_ALIAS, connections

from pgpubsub.channel import BaseChannel, ChannelNotification


@contextmanager
def stream_notifications(
    channels: list[type[BaseChannel]] | list[str] | None = None,
    using: str = DEFAULT_DB_ALIAS,
) -> Iterator[Iterator[ChannelNotification]]:
    """Yield live notifications on a dedicated PostgreSQL connection.

    The stream deserializes payloads but does not execute registered callbacks
    or process durable, lockable notifications.
    """
    from pgpubsub.listening.worker import listen_to_channels

    django_connection = connections[using]
    connection = psycopg.connect(**django_connection.get_connection_params())
    receiver = None

    def notifications() -> Iterator[ChannelNotification]:
        while True:
            receiver.poll()

            while receiver.notifies:
                notification = receiver.notifies.pop(0)
                yield ChannelNotification.from_notify(notification)

            select.select([receiver.connection], [], [])

    try:
        receiver = listen_to_channels(
            channels,
            db_connection=connection,
        )
        yield notifications()
    finally:
        if receiver is not None:
            receiver.stop()
        connection.close()
