import importlib
import logging
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import Func, Q, Value
from psycopg import Notify

from pgpubsub.channel import Channel
from pgpubsub.listeners import ListenerFilterProvider
from pgpubsub.listening.receiver import NotificationReceiver
from pgpubsub.models import Notification

logger = logging.getLogger(__name__)


def process_notifications(receiver: NotificationReceiver) -> None:
    receiver.poll()
    while receiver.notifies:
        notification = receiver.notifies.pop(0)
        with transaction.atomic():
            for processor_cls in [
                NotificationProcessor,
                LockableNotificationProcessor,
                NotificationRecoveryProcessor,
            ]:
                try:
                    processor = processor_cls(notification, receiver)
                except InvalidNotificationProcessor:
                    continue
                else:
                    processor.process()
                    break


class NotificationProcessor:
    def __init__(
        self,
        notification: Notify,
        receiver: NotificationReceiver,
    ):
        self.notification: Any = notification
        self.channel_cls, self.callbacks = Channel.get(notification.channel)
        self.receiver = receiver
        self.validate()

    def validate(self) -> None:
        if self.channel_cls.lock_notifications:
            raise InvalidNotificationProcessor

    def process(self) -> None:
        logger.info(f'Processing notification for {self.channel_cls.name()}\n')
        self._execute()

    def _execute(self) -> None:
        channel = self.channel_cls.build_from_payload(
            self.notification.payload,
            self.callbacks,
        )
        channel.execute_callbacks()
        self.receiver.poll()


class CastToJSONB(Func):
    template = '((%(expressions)s)::jsonb)'


def get_extra_filter() -> Q:
    extra_filter_provider_fq_name = getattr(
        settings, 'PGPUBSUB_LISTENER_FILTER', None
    )
    if extra_filter_provider_fq_name:
        module = importlib.import_module(
            '.'.join(extra_filter_provider_fq_name.split('.')[:-1])
        )
        clazz = getattr(module, extra_filter_provider_fq_name.split('.')[-1])
        extra_filter_provider: ListenerFilterProvider = clazz()
        return extra_filter_provider.get_filter()
    else:
        return Q()


class LockableNotificationProcessor(NotificationProcessor):
    def validate(self) -> None:
        if self.notification.payload == '':
            raise InvalidNotificationProcessor

    def process(self) -> None:
        logger.info(f'Processing notification for {self.channel_cls.name()}')
        payload_filter = Q(
            payload=CastToJSONB(Value(self.notification.payload))
        ) | Q(payload=self.notification.payload)
        payload_filter &= get_extra_filter()
        notification = (
            Notification.objects.select_for_update(skip_locked=True)
            .filter(
                payload_filter,
                channel=self.notification.channel,
            )
            .first()
        )
        if notification is None:
            logger.info(
                f'Could not obtain a lock on notification '
                f'{self.notification.pid}\n'
            )
        else:
            logger.info(f'Obtained lock on {notification}')
            self.notification = notification
            self._execute()
            self.notification.delete()


class NotificationRecoveryProcessor(LockableNotificationProcessor):
    def validate(self) -> None:
        if self.notification.payload != '':
            raise InvalidNotificationProcessor

    def process(self) -> None:
        logger.info(
            f'Processing all notifications for channel {self.channel_cls.name()} \n'
        )
        payload_filter = Q(
            channel=self.notification.channel
        ) & get_extra_filter()
        notifications = (
            Notification.objects.select_for_update(skip_locked=True)
            .filter(payload_filter)
            .iterator()
        )
        logger.info(f'Found notifications: {notifications}')
        for notification in notifications:
            self.notification = notification
            try:
                with transaction.atomic():
                    self._execute()
            except Exception as e:
                logger.error(
                    f'Encountered {e} exception when processing notification '
                    f'{notification}',
                    exc_info=e,
                )
            else:
                logger.info(
                    f'Successfully processed notification {notification}'
                )
                self.notification.delete()


class InvalidNotificationProcessor(Exception):
    pass
