#!/usr/bin/env python
import asyncio
import os
import select
import sys
import time

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'settings')

import django

django.setup()

from asgiref.sync import sync_to_async
from django.db import connection, connections

from pgpubsub import StreamingListener
from pgpubsub.listen import listen_to_channels, process_notifications
from pgpubsub.models import Notification
from pgpubsub.tests.channels import AuthorTriggerChannel, TagTriggerChannel
import pgpubsub.tests.listeners  # noqa: F401
from pgpubsub.tests.models import Author, Post, Tag


async def check_streaming():
    """Trigger notifications reach StreamingListener subscribers, with and
    without a processing listener on the channel."""
    def create_author():
        try:
            return Author.objects.create(name='Streamed Author')
        finally:
            connections.close_all()

    listener = StreamingListener([AuthorTriggerChannel])
    await listener.start()
    try:
        async with listener.stream(AuthorTriggerChannel) as notifications:
            await sync_to_async(create_author, thread_sensitive=False)()
            notification = await asyncio.wait_for(anext(notifications), 10)
    finally:
        await listener.stop()

    if notification.payload.new.name != 'Streamed Author':
        raise RuntimeError(f'Unexpected streamed payload: {notification.payload}')

    # TagTriggerChannel has a trigger but no processing listener at all.
    def create_tag():
        try:
            return Tag.objects.create(name='streamed-tag')
        finally:
            connections.close_all()

    listener = StreamingListener([TagTriggerChannel])
    await listener.start()
    try:
        async with listener.stream(TagTriggerChannel) as notifications:
            await sync_to_async(create_tag, thread_sensitive=False)()
            notification = await asyncio.wait_for(anext(notifications), 10)
    finally:
        await listener.stop()

    if notification.payload.new.name != 'streamed-tag':
        raise RuntimeError(f'Unexpected streamed tag: {notification.payload}')


def main():
    listener = listen_to_channels([AuthorTriggerChannel])

    try:
        author = Author.objects.create(name='Smoke Test Author')

        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            listener.poll()
            if listener.notifies:
                break
            select.select([listener.connection], [], [], 0.25)

        if listener.notifies:
            process_notifications(listener)

        post = Post.objects.filter(author=author).first()
        if post is None:
            raise RuntimeError('Author trigger did not create a post')
        if post.content != 'Welcome! This is your first post':
            raise RuntimeError(f'Unexpected post content: {post.content}')
        if Notification.objects.exists():
            raise RuntimeError('Stored notification was not processed')

        asyncio.run(check_streaming())

        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database(), version()')
            database, version = cursor.fetchone()
        print(f'Smoke test passed (processing and streaming) against {database}: {version}')
    finally:
        listener.stop()
        connection.close()


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'Smoke test failed: {exc}', file=sys.stderr)
        raise
