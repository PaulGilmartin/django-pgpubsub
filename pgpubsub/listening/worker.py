import logging
import multiprocessing
import select
import sys
from typing import List, Optional, Union

from django.core.management import execute_from_command_line
from django.db import connection, transaction

from pgpubsub import process_stored_notifications
from pgpubsub.channel import (
    BaseChannel,
    ChannelNotFound,
    locate_channel,
    registry,
)
from pgpubsub.listening.processing import process_notifications
from pgpubsub.listening.receiver import NotificationReceiver

logger = logging.getLogger(__name__)

POLL = True


def start_listen_in_a_process(
    channels: Union[List[BaseChannel], List[str]] = None,
    recover: bool = False,
    autorestart_on_failure: bool = True,
    start_method: str = 'spawn',
    name: Optional[str] = None,
) -> multiprocessing.Process:
    connection.close()
    multiprocessing.set_start_method(start_method, force=True)
    logger.info('Restarting process')
    if channels:
        channels = [c if isinstance(c, str) else c.name() for c in channels]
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
        if channels:
            args.append('--channels')
            args.extend(channels)
        logger.debug(f'  with {args=}')
        process = multiprocessing.Process(
            name=name, target=execute_from_command_line, args=(args,)
        )
    else:
        raise ValueError(f'Unsupported start method {start_method}')

    process.start()
    return process


def listen(
    channels: Union[List[BaseChannel], List[str]] = None,
    recover: bool = False,
    autorestart_on_failure: bool = True,
    start_method: str = 'spawn',
):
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


def listen_to_channels(channels: Union[List[BaseChannel], List[str]] = None):
    if channels is None:
        channels = registry
    else:
        channels = [locate_channel(channel) for channel in channels]
        channels = {
            channel: callbacks
            for channel, callbacks in registry.items()
            if issubclass(channel, tuple(channels))
        }
    if not channels:
        raise ChannelNotFound()
    cursor = connection.cursor()
    # Notifications are started to being delivered only after the transaction commits.
    # Check LISTEN documentation for detailed description.
    with transaction.atomic():
        for channel in channels:
            logger.info(f'Listening on {channel.name()}\n')
            cursor.execute(f'LISTEN {channel.listen_safe_name()};')
    return NotificationReceiver(connection.connection)
