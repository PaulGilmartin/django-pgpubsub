import datetime
from unittest.mock import patch

from django.db import connection
import pytest
import psycopg
from psycopg import Notify

from pgpubsub.channel import ChannelNotification, registry
from pgpubsub.listening.streaming import stream_notifications
from pgpubsub.models import Notification
from pgpubsub.tests.channels import AuthorTriggerChannel, PostReads
from pgpubsub.tests.listeners import post_reads_per_date_cache
from pgpubsub.tests.models import Author


def test_channel_notification_builds_listener_payload_without_callbacks():
    raw = Notify(
        PostReads.listen_safe_name(),
        '{"kwargs": {"model_id": 1, "model_type": "post", "date": "2026-12-04"}}',
        123,
    )

    notification = ChannelNotification.from_notify(raw)

    assert notification.channel is PostReads
    assert notification.payload == {
        'model_id': 1,
        'model_type': 'post',
        'date': datetime.date(2026, 12, 4),
    }
    assert notification.raw is raw


@pytest.mark.django_db(transaction=True)
def test_stream_notifications_yields_regular_channel_in_fifo_order(mocker):
    raw_notifications = [
        Notify(
            PostReads.listen_safe_name(),
            PostReads(
                model_id=1,
                date=datetime.date(2026, 12, 4),
            ).serialize(),
            123,
        ),
        Notify(
            PostReads.listen_safe_name(),
            PostReads(
                model_id=2,
                date=datetime.date(2026, 12, 5),
            ).serialize(),
            123,
        ),
    ]
    receiver = mocker.MagicMock()
    receiver.notifies = raw_notifications.copy()
    mocker.patch(
        'pgpubsub.listening.worker.listen_to_channels',
        return_value=receiver,
    )
    mocker.patch('pgpubsub.listening.streaming.psycopg.connect')

    with stream_notifications([PostReads]) as notifications:
        first = next(notifications)
        second = next(notifications)

    assert first.channel is PostReads
    assert first.payload['model_id'] == 1
    assert second.payload['model_id'] == 2
    assert first.raw.pid == second.raw.pid == 123


@pytest.mark.django_db(transaction=True)
def test_stream_notifications_deserializes_trigger_without_running_callbacks(
    pg_connection,
):
    post_reads_per_date_cache.clear()
    author = Author.objects.create(name='Billy')
    raw = pg_connection.notifies.pop(0)
    notification = ChannelNotification.from_notify(raw)

    assert notification.channel is AuthorTriggerChannel
    assert notification.payload['old'] is None
    assert notification.payload['new'].pk == author.pk
    assert post_reads_per_date_cache == {}
    assert Notification.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_stream_notifications_uses_dedicated_connection_and_cleans_up(mocker):
    connection.ensure_connection()
    django_raw_connection = connection.connection
    real_connection = psycopg.connect(**connection.get_connection_params())
    receiver = mocker.MagicMock()
    receiver.notifies = [
        Notify(
            PostReads.listen_safe_name(),
            PostReads(
                model_id=1,
                date=datetime.date(2026, 12, 4),
            ).serialize(),
            123,
        )
    ]

    with patch(
        'pgpubsub.listening.streaming.psycopg.connect',
        return_value=real_connection,
    ), patch(
        'pgpubsub.listening.worker.listen_to_channels',
        return_value=receiver,
    ):
        with stream_notifications([PostReads]) as notifications:
            assert real_connection is not django_raw_connection
            next(notifications)

    assert real_connection.closed
    assert connection.connection is django_raw_connection
    assert not django_raw_connection.closed


def test_channel_notification_does_not_attach_registered_callbacks():
    raw = Notify(
        PostReads.listen_safe_name(),
        PostReads(
            model_id=1,
            date=datetime.date(2026, 12, 4),
        ).serialize(),
        123,
    )

    notification = ChannelNotification.from_notify(raw)
    channel = notification.channel.build_from_payload(raw.payload, callbacks=[])

    assert registry[PostReads]
    assert channel.callbacks == []
