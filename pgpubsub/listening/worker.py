import logging
import multiprocessing
import select
import sys
from collections.abc import Iterable
from typing import Any

from django.core.management import execute_from_command_line
from django.db import connection, transaction
from psycopg import Connection

from pgpubsub.channel import (
    ChannelReference,
    resolve_channels,
)
from pgpubsub.listening.processing import process_notifications
from pgpubsub.listening.receiver import NotificationReceiver
from pgpubsub.notify import process_stored_notifications

logger = logging.getLogger(__name__)

POLL = True


def start_listen_in_a_process(
    channels: Iterable[ChannelReference] | None = None,
    recover: bool = False,
    autorestart_on_failure: bool = True,
    start_method: str = 'spawn',
    name: str | None = None,
) -> multiprocessing.Process:
    connection.close()
    multiprocessing.set_start_method(start_method, force=True)
    logger.info('Restarting process')
    if channels:
        channel_names = [
            channel if isinstance(channel, str) else channel.name()
            for channel in channels
        ]
    else:
        channel_names = []
    if start_method == 'fork':
        logger.debug('  using fork')
        process = multiprocessing.Process(
            name=name,
            target=listen,
            args=(channels, recover, autorestart_on_failure, 'fork'),
        )
    elif start_method == 'spawn':
        args = [sys.argv[0], 'listen', '--worker', '--worker-start-method', 'spawn']
        if recover:
            args.append('--recover')
        if not autorestart_on_failure:
            args.append('--no-restart-on-failure')
        if channel_names:
            args.append('--channels')
            args.extend(channel_names)
        logger.debug(f'  with {args=}')
        process = multiprocessing.Process(
            name=name, target=execute_from_command_line, args=(args,)
        )
    else:
        raise ValueError(f'Unsupported start method {start_method}')

    process.start()
    return process


def listen(
    channels: Iterable[ChannelReference] | None = None,
    recover: bool = False,
    autorestart_on_failure: bool = True,
    start_method: str = 'spawn',
) -> None:
    receiver = listen_to_channels(channels)

    try:
        if recover:
            process_stored_notifications(channels)
            process_notifications(receiver)

        logger.info('Listening for notifications... \n')
        while POLL:
            if select.select([receiver.connection], [], [], 1) == ([], [], []):
                pass
            else:
                try:
                    process_notifications(receiver)
                except Exception as e:
                    logger.error(f'Encountered exception {e}', exc_info=e)
                    if autorestart_on_failure:
                        start_listen_in_a_process(
                            channels,
                            recover,
                            autorestart_on_failure,
                            start_method,
                        )
                    raise
    finally:
        receiver.stop()


def listen_to_channels(
    channels: Iterable[ChannelReference] | None = None,
    db_connection: Connection[Any] | None = None,
) -> NotificationReceiver:
    """Subscribe a database connection to the selected PostgreSQL channels.

    Uses Django's default connection when ``db_connection`` is omitted. A
    supplied psycopg connection is configured and returned without transferring
    ownership; the caller remains responsible for closing it.
    """
    resolved_channels = resolve_channels(channels)

    # Notifications are started to being delivered only after the transaction commits.
    # Check LISTEN documentation for detailed description.
    usable_connection = db_connection or connection
    transaction_context = (
        db_connection.transaction()
        if db_connection is not None
        else transaction.atomic()
    )
    with transaction_context:
        with usable_connection.cursor() as cursor:
            for channel in resolved_channels:
                logger.info(f'Listening on {channel.name()}\n')
                cursor.execute(f'LISTEN {channel.listen_safe_name()};')

    raw_connection = db_connection or connection.connection
    return NotificationReceiver(raw_connection)
