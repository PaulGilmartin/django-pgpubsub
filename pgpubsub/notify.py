import logging
from collections.abc import Iterable
from typing import Any

from django.db import connection
from django.db.transaction import atomic

from pgpubsub.channel import (
    Channel,
    ChannelReference,
    Payload,
    locate_channel,
    registry,
)


logger = logging.getLogger(__name__)


@atomic
def notify(channel: type[Channel[Payload]] | str, **kwargs: Any) -> str:
    channel_cls = locate_channel(channel)
    if not issubclass(channel_cls, Channel):
        raise TypeError('notify() requires a regular Channel')
    channel_instance = channel_cls(**kwargs)
    serialized = channel_instance.serialize()
    with connection.cursor() as cursor:
        name = channel_cls.name()
        logger.info(f'Notifying channel {name} with payload {serialized}')
        cursor.execute(
            f"select pg_notify('{channel_cls.listen_safe_name()}', '{serialized}');")
        if channel_cls.lock_notifications:
            from pgpubsub.models import Notification
            Notification.objects.create(
                channel=name,
                payload=serialized,
            )
    return serialized


def process_stored_notifications(
    channels: Iterable[ChannelReference] | None = None,
) -> None:
    """Have processes listening to channels process current stored notifications.

    This function sends a notification with an empty payload to all listening channels.
    The result of this is to have the channels process all notifications
    currently in the database. This can be useful if for some reason
    a Notification object was not correctly processed after it initially
    attempted to notify a listener (e.g. if all listeners happened to be
    down at that point).
    """
    if channels is None:
        resolved_channels = list(registry)
    else:
        requested_channels = [locate_channel(channel) for channel in channels]
        resolved_channels = [
            channel
            for channel in registry
            if issubclass(channel, tuple(requested_channels))
        ]
    with connection.cursor() as cursor:
        lock_channels = [c for c in resolved_channels if c.lock_notifications]
        for channel_cls in lock_channels:
            payload = ''
            logger.info(
                f'Notifying channel {channel_cls.name()} to recover '
                f'previously stored notifications.\n')
            cursor.execute(
                f"select pg_notify('{channel_cls.listen_safe_name()}', '{payload}');")


