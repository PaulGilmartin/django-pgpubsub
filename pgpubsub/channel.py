from __future__ import annotations

import datetime
import hashlib
import inspect
import json
from abc import abstractmethod
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pydoc import locate
from typing import Any, Callable, ClassVar, Generic, Iterable, TypeAlias, TypeVar

from django.apps import apps
from django.conf import settings
from django.core import serializers
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, connections, models
from django.db.utils import InternalError

from psycopg import Notify
from pydantic import BaseModel, ConfigDict

Callback: TypeAlias = Callable[..., Any]
ChannelRegistry: TypeAlias = defaultdict[type[Any], list[Callback]]

registry: ChannelRegistry = defaultdict(list)

ChannelReference: TypeAlias = type[Any] | str


class Payload(BaseModel):
    """Immutable base model for notification payload schemas."""

    model_config = ConfigDict(
        arbitrary_types_allowed=True,
        extra='allow',
        frozen=True,
    )


PayloadType = TypeVar('PayloadType', bound=Payload)
ModelType = TypeVar('ModelType', bound=models.Model)


@dataclass
class BaseChannel(Generic[PayloadType]):
    payload_type: ClassVar[type[Payload]]
    lock_notifications = False

    def __post_init__(self) -> None:
        self.callbacks: list[Callback] = []

    @classmethod
    def name(cls) -> str:
        module = inspect.getmodule(cls)
        if module is None:
            raise RuntimeError(f'Could not locate module for channel {cls!r}')
        module_name = module.__name__
        return f'{module_name}.{cls.__name__}'

    @classmethod
    def listen_safe_name(cls) -> str:
        # Postgres LISTEN protocol accepts channel names
        # which are at most 63 characters long.
        model_hash = hashlib.sha1(
            cls.name().encode()).hexdigest()[:5]
        return f'pgpubsub_{model_hash}'

    @classmethod
    def get(
        cls, name: str
    ) -> tuple[type[BaseChannel[Payload]], list[Callback]]:
        for channel_cls, callbacks in registry.items():
            if channel_cls.listen_safe_name() == name:
                return channel_cls, callbacks
        raise ChannelNotFound()

    @classmethod
    def register(cls, callback: Callback) -> None:
        registry[cls].append(callback)

    @classmethod
    @abstractmethod
    def deserialize(
        cls, payload: dict[str, Any] | str
    ) -> dict[str, Any]:
        if isinstance(payload, str):
            payload = json.loads(payload, parse_float=Decimal)
        if not isinstance(payload, dict):
            raise TypeError('Notification payload must be a mapping')
        return payload

    @classmethod
    def build_from_payload(
        cls,
        notification_payload: dict[str, Any] | str,
        callbacks: list[Callback],
    ) -> BaseChannel[PayloadType]:
        deserialized = cls.deserialize(notification_payload)
        channel = cls(**deserialized)
        channel.callbacks.extend(callbacks)
        return channel

    @property
    def signature(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()
                if k in self.__dataclass_fields__}

    def execute_callbacks(self) -> None:
        for callback in self.callbacks:
            callback(**self.signature)


@dataclass(frozen=True)
class ChannelNotification(Generic[PayloadType]):
    channel: type[BaseChannel[PayloadType]]
    payload: PayloadType
    raw: Notify

    @classmethod
    def from_notify(
        cls, notification: Notify
    ) -> ChannelNotification[Payload]:
        return channel_notification_from_notify(notification)


@dataclass
class Channel(BaseChannel[PayloadType], Generic[PayloadType]):

    @classmethod
    def deserialize(
        cls, payload: dict[str, Any] | str
    ) -> dict[str, Any]:
        payload = super().deserialize(payload)
        serialized_kwargs = payload['kwargs']
        kwargs = {}
        for kwarg_name, val in serialized_kwargs.items():
            deserialized_val = val
            kwarg_type: Any = cls.__dataclass_fields__[kwarg_name].type
            origin_type = getattr(kwarg_type, '__origin__', kwarg_type)
            if origin_type is dict:
                key_type, val_type = kwarg_type.__args__
                deserialized_val = {
                    cls._deserialize_arg(key, key_type):
                        cls._deserialize_arg(val, val_type)
                    for key, val in val.items()
                }
            elif origin_type in (list, tuple, set):
                (element_type,) = kwarg_type.__args__
                deserialized_val = origin_type(
                    cls._deserialize_arg(x, element_type) for x in val)
            kwargs[kwarg_name] = cls._deserialize_arg(
                deserialized_val, origin_type)
        return kwargs

    def serialize(self) -> str:
        serialized_kwargs = {}
        for kwarg, val in self.signature.items():
            serialized_val = val
            kwarg_type: Any = self.__dataclass_fields__[kwarg].type
            origin_type = getattr(kwarg_type, '__origin__', kwarg_type)
            if origin_type is dict:
                serialized_val = {
                    self._date_serial(k): self._date_serial(v)
                    for k, v in val.items()
                }
            elif origin_type in (list, tuple, set):
                serialized_val = [self._date_serial(x) for x in val]
            serialized_kwargs[kwarg] = serialized_val
        return json.dumps(
            {'kwargs': serialized_kwargs},
            default=self._date_serial,
            cls=DjangoJSONEncoder,
        )

    @staticmethod
    def _date_serial(obj: Any) -> Any:
        if isinstance(obj, (datetime.datetime, datetime.date)):
            return obj.isoformat()
        return obj

    @classmethod
    def _deserialize_arg(cls, arg: Any, arg_type: type[Any]) -> Any:
        if arg_type in (datetime.datetime, datetime.date):
            return arg_type.fromisoformat(arg)
        else:
            return arg_type(arg)


class TriggerPayload(Payload, Generic[ModelType]):
    old: ModelType | None
    new: ModelType | None
    context: dict[str, Any] | None = None


@dataclass
class TriggerChannel(
    BaseChannel[TriggerPayload[ModelType]],
    Generic[ModelType],
):

    model: ClassVar[type[models.Model]]
    old: models.Model
    new: models.Model
    context: dict[str, Any] | None = None

    @classmethod
    def pass_context_to_listeners(cls) -> bool:
        return getattr(settings, 'PGPUBSUB_PASS_CONTEXT_TO_LISTENERS', False)

    @property
    def signature(self) -> dict[str, Any]:
        return {
            k: v for k, v in self.__dict__.items()
            if k in self.__dataclass_fields__ and (
                k != 'context' or self.pass_context_to_listeners()
            )
        }

    @classmethod
    def deserialize(
        cls, payload: dict[str, Any] | str
    ) -> dict[str, Any]:
        payload_dict = super().deserialize(payload)
        old_model_data = cls._build_model_serializer_data(payload_dict, state='old')
        new_model_data = cls._build_model_serializer_data(payload_dict, state='new')

        old_deserialized_objects = serializers.deserialize(
            'json',
            json.dumps(old_model_data, cls=DjangoJSONEncoder),
            ignorenonexistent=True,
        )
        new_deserialized_objects = serializers.deserialize(
            'json',
            json.dumps(new_model_data, cls=DjangoJSONEncoder),
            ignorenonexistent=True,
        )

        old_deserialized = next(old_deserialized_objects, None)
        old = old_deserialized.object if old_deserialized is not None else None
        new_deserialized = next(new_deserialized_objects, None)
        new = new_deserialized.object if new_deserialized is not None else None
        fields = {'old': old, 'new': new}
        if cls.pass_context_to_listeners():
            fields['context'] = payload_dict.get('context', {})
        return fields

    @classmethod
    def _build_model_serializer_data(
        cls, payload: dict[str, Any], state: str
    ) -> list[dict[str, Any]]:
        """Reformat serialized data into shape as expected
        by the Django model deserializer.
        """
        app = payload['app']
        model_name = payload['model']
        model_cls = apps.get_model(
            app_label=payload['app'],
            model_name=payload['model'],
        )
        fields = {
            field.name: field for field in model_cls._meta.fields
        }
        db_columns = {
            field.column: field for field in model_cls._meta.fields
        }

        original_state = payload[state]
        new_state = {}
        model_data = []
        if payload[state] is not None:
            for db_field in list(original_state):
                # Triggers serialize the notification payload with
                # respect to how the model fields look as columns
                # in the database. We therefore need to translate
                # to model fields and skip outdated fields
                value = original_state.pop(db_field)
                if db_field in db_columns:
                    model_field = db_columns[db_field].name
                    new_state[model_field] = value

            pk = model_cls._meta.pk
            serialized = {
                'fields': new_state,
                'pk': new_state[pk.name],
                'model': f'{app}.{model_name}',
            }
            if isinstance(pk, models.fields.related.OneToOneField):
                serialized['fields'][pk.remote_field.model._meta.pk.name] = serialized['pk']
            model_data.append(serialized)
        return model_data


def channel_notification_from_notify(
    notification: Notify,
) -> ChannelNotification[Payload]:
    """Build a typed notification envelope from a psycopg notification."""
    channel_cls, _ = BaseChannel.get(notification.channel)
    channel = channel_cls.build_from_payload(
        notification.payload,
        callbacks=[],
    )
    payload_type = getattr(channel_cls, 'payload_type', Payload)
    payload = payload_type.model_construct(**channel.signature)
    return ChannelNotification(
        channel=channel_cls,
        payload=payload,
        raw=notification,
    )


TX_ABORTED_ERROR_MESSAGE = (
    'current transaction is aborted, commands ignored until end of transaction block'
)

def set_notification_context(
    context: dict[str, Any], using: str | None = None
) -> None:
    if using:
        conn = connections[using]
    else:
        conn = connection
    if conn.needs_rollback:
        return
    use_tx_bound_notification_context = getattr(
        settings, 'PGPUBSUB_TX_BOUND_NOTIFICATION_CONTEXT', False
    )
    if use_tx_bound_notification_context and not conn.in_atomic_block:
        raise RuntimeError(
            'Transaction bound context can be only set in atomic block. '
            'Either start transaction with `atomic` or do not use transaction bound '
            'payload context via PGPUBSUB_TX_BOUND_NOTIFICATION_CONTEXT=False'
        )
    with conn.cursor() as cursor:
        try:
            if use_tx_bound_notification_context:
                scope = 'LOCAL'
            else:
                scope = 'SESSION'
            cursor.execute(
                f'SET {scope} pgpubsub.notification_context = %s',
                (json.dumps(context),)
            )
        except InternalError as e:
            if TX_ABORTED_ERROR_MESSAGE in str(e):
                return
            else:
                raise


def locate_channel(channel: ChannelReference) -> type[BaseChannel[Payload]]:
    if isinstance(channel, str):
        located = locate(channel)
    else:
        located = channel
    if not isinstance(located, type) or not issubclass(located, BaseChannel):
        raise ChannelNotFound()
    return located


def resolve_channels(
    channels: Iterable[ChannelReference] | None = None,
) -> list[type[BaseChannel[Payload]]]:
    """Resolve channel references to the registered channel classes."""
    if channels is None:
        resolved_channels = list(registry)
    else:
        requested_channels = [locate_channel(channel) for channel in channels]
        resolved_channels = [
            channel
            for channel in registry
            if issubclass(channel, tuple(requested_channels))
        ]

    if not resolved_channels:
        raise ChannelNotFound()

    return resolved_channels


class ChannelNotFound(Exception):
    def __str__(self) -> str:
        return 'Channel not found!'
