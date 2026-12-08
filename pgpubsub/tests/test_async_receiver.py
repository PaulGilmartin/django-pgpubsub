import asyncio
import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from psycopg import Notify

from pgpubsub.channel import ChannelNotFound, resolve_channels
from pgpubsub.listening.receiver import (
    listen_to_channels_async,
    receive_notifications,
)
from pgpubsub.tests.channels import PostReads, PostReadsPayload


def test_resolve_channels_resolves_registered_channel_classes_and_names():
    assert resolve_channels([PostReads]) == [PostReads]
    assert resolve_channels([PostReads.name()]) == [PostReads]


def test_resolve_channels_rejects_an_empty_selection():
    with pytest.raises(ChannelNotFound):
        resolve_channels([])


def test_listen_to_channels_async_subscribes_with_a_transaction():
    async def run():
        connection = MagicMock()
        transaction = AsyncMock()
        cursor_context = AsyncMock()
        cursor = AsyncMock()
        connection.transaction.return_value = transaction
        connection.cursor.return_value = cursor_context
        cursor_context.__aenter__.return_value = cursor

        await listen_to_channels_async(connection, [PostReads])

        connection.transaction.assert_called_once_with()
        connection.cursor.assert_called_once_with()
        cursor.execute.assert_awaited_once_with(
            f'LISTEN {PostReads.listen_safe_name()};'
        )

    asyncio.run(run())


def test_receive_notifications_yields_channel_notifications():
    async def run():
        raw = Notify(
            PostReads.listen_safe_name(),
            PostReads(
                PostReadsPayload(model_id=1, date=datetime.date(2026, 12, 5))
            ).serialize(),
            123,
        )
        release = asyncio.Event()

        async def notifies():
            yield raw
            await release.wait()

        connection = MagicMock()
        connection.notifies.side_effect = notifies

        notifications = receive_notifications(connection)
        notification = await anext(notifications)
        await notifications.aclose()

        assert notification.channel is PostReads
        assert isinstance(notification.payload, PostReadsPayload)
        assert notification.payload.model_id == 1
        assert notification.raw is raw

    asyncio.run(run())
