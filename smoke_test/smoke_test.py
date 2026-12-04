#!/usr/bin/env python
import os
import select
import sys
import time

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'settings')

import django

django.setup()

from django.db import connection

from pgpubsub.listen import listen_to_channels, process_notifications
from pgpubsub.models import Notification
from pgpubsub.tests.channels import AuthorTriggerChannel
import pgpubsub.tests.listeners  # noqa: F401
from pgpubsub.tests.models import Author, Post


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

        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database(), version()')
            database, version = cursor.fetchone()
        print(f'Smoke test passed against {database}: {version}')
    finally:
        listener.stop()
        connection.close()


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'Smoke test failed: {exc}', file=sys.stderr)
        raise
