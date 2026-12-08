"""Typed payloads must keep reading and writing the historical JSON formats."""
import datetime
import json
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from pgpubsub.channel import Payload
from pgpubsub.listen import listen
from pgpubsub.models import Notification
from pgpubsub.notify import notify
from pgpubsub.tests.channels import (
    AuthorTriggerChannel,
    PostReads,
    PostReadsPayload,
    ReadsPayload,
)
from pgpubsub.tests.models import Author, Media, Post


def _historical_author_row(**overrides):
    row = {
        'id': 1,
        'name': 'Billy',
        'age': None,
        'active': True,
        'user_id': None,
        'picture': None,
        'other': None,
    }
    row.update(overrides)
    return row


def test_regular_payload_serializes_to_the_historical_payload_format():
    serialized = PostReads(
        PostReadsPayload(model_id=7, date=datetime.date(2021, 1, 2))
    ).serialize()

    assert serialized == (
        '{"kwargs": {"model_id": 7, "model_type": "Post", '
        '"date": "2021-01-02"}}'
    )


def test_regular_payload_reads_the_historical_payload_format():
    stored = (
        '{"kwargs": {"model_id": 7, "model_type": "Post", '
        '"date": "2021-01-02"}}'
    )

    payload = PostReads.deserialize(stored)

    assert isinstance(payload, PostReadsPayload)
    assert payload.model_id == 7
    assert payload.date == datetime.date(2021, 1, 2)


def test_regular_payload_reads_a_null_date():
    stored = '{"kwargs": {"model_id": 7, "model_type": "Post", "date": null}}'

    assert PostReads.deserialize(stored).date is None


def test_callbacks_receive_the_payload_object():
    received: list[Payload] = []
    channel = PostReads.build_from_payload(
        '{"kwargs": {"model_id": 7, "model_type": "Post", "date": null}}',
        callbacks=[received.append],
    )

    channel.execute_callbacks()

    assert received == [PostReadsPayload(model_id=7)]


def test_channel_rejects_a_payload_of_another_type():
    with pytest.raises(TypeError, match='PostReadsPayload'):
        PostReads(ReadsPayload(model_id=7, model_type='Post'))


def test_trigger_payload_reads_the_historical_payload_format_without_context():
    stored = json.dumps({
        'app': 'tests',
        'model': 'Author',
        'old': None,
        'new': _historical_author_row(),
    })

    payload = AuthorTriggerChannel.deserialize(stored)

    # mypy cannot resolve the derived payload_type on a trigger channel class.
    assert isinstance(payload, AuthorTriggerChannel.payload_type)  # type: ignore[misc]
    assert payload.old is None
    assert payload.new.name == 'Billy'
    assert payload.context is None


def test_trigger_payload_carries_context_when_listeners_receive_it(settings):
    settings.PGPUBSUB_PASS_CONTEXT_TO_LISTENERS = True
    stored = json.dumps({
        'app': 'tests',
        'model': 'Author',
        'old': None,
        'new': _historical_author_row(),
        'context': {'source': 'import'},
    })

    payload = AuthorTriggerChannel.deserialize(stored)

    assert payload.context == {'source': 'import'}


def test_trigger_payload_rejects_instances_of_another_model():
    with pytest.raises(ValidationError):
        AuthorTriggerChannel.payload_type.model_validate(  # type: ignore[misc]
            {'old': None, 'new': Media(name='avatar.jpg')}
        )


@pytest.mark.django_db(transaction=True)
def test_notify_publishes_the_historical_payload_format(pg_connection):
    pg_connection.poll()
    pg_connection.notifies.clear()

    notify(PostReads, PostReadsPayload(model_id=7, date=datetime.date(2021, 1, 2)))

    pg_connection.poll()
    assert [n.payload for n in pg_connection.notifies] == [(
        '{"kwargs": {"model_id": 7, "model_type": "Post", '
        '"date": "2021-01-02"}}'
    )]


@pytest.mark.django_db(transaction=True)
def test_notify_rejects_a_payload_of_another_type():
    with pytest.raises(TypeError, match='PostReadsPayload'):
        notify(PostReads, ReadsPayload(model_id=7, model_type='Post'))


@pytest.mark.django_db(transaction=True)
def test_recovery_processes_rows_stored_in_the_historical_format():
    author = Author.objects.create(name='Billy')
    Notification.objects.all().delete()
    # Trigger-stored rows are keyed by the PostgreSQL channel name.
    Notification.objects.create(
        channel=AuthorTriggerChannel.listen_safe_name(),
        payload={
            'app': 'tests',
            'model': 'Author',
            'old': None,
            'new': _historical_author_row(id=author.pk),
        },
    )

    with patch('pgpubsub.listening.worker.POLL', False):
        listen(recover=True)

    assert Notification.objects.count() == 0
    assert Post.objects.get().author == author
