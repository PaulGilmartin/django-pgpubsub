import logging
from collections.abc import Iterable
from typing import overload

from django.db import connection
from django.db.transaction import atomic

from pgpubsub.channel import (
    Channel,
    ChannelReference,
    Payload,
    PayloadType,
    locate_channel,
    resolve_channels,
)


logger = logging.getLogger(__name__)


@overload
def notify(channel: type[Channel[PayloadType]], payload: PayloadType) -> str:
    ...


@overload
def notify(channel: str, payload: Payload) -> str:
    ...


@atomic
def notify(channel: ChannelReference, payload: Payload) -> str:
    """Publish a payload to a regular channel.

    The payload must be an instance of the channel's ``payload_type``.
    """
    channel_cls = locate_channel(channel)
    if not issubclass(channel_cls, Channel):
        raise TypeError('notify() requires a regular Channel')
    channel_instance = channel_cls(payload)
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
    resolved_channels = resolve_channels(channels)
    with connection.cursor() as cursor:
        lock_channels = [c for c in resolved_channels if c.lock_notifications]
        for channel_cls in lock_channels:
            payload = ''
            logger.info(
                f'Notifying channel {channel_cls.name()} to recover '
                f'previously stored notifications.\n')
            cursor.execute(
                f"select pg_notify('{channel_cls.listen_safe_name()}', '{payload}');")


