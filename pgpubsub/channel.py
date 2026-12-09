from __future__ import annotations

import hashlib
import inspect
import json
from abc import abstractmethod
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pydoc import locate
from typing import Any, Callable, ClassVar, Generic, Iterable, TypeAlias, TypeVar, cast

from django.apps import apps
from django.conf import settings
from django.core import serializers
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, connections, models
from django.db.utils import InternalError

from psycopg import Notify
from pydantic import BaseModel, ConfigDict, create_model

Callback: TypeAlias = Callable[..., Any]
ChannelRegistry: TypeAlias = defaultdict[type[Any], list[Callback]]

registry: ChannelRegistry = defaultdict(list)

class Payload(BaseModel):
    """Immutable base model for notification payload schemas."""

    model_config = ConfigDict(
        arbitrary_types_allowed=True,
        extra='allow',
        frozen=True,
    )


PayloadType = TypeVar('PayloadType', bound=Payload)
ModelType = TypeVar('ModelType', bound=models.Model)


class BaseChannel(Generic[PayloadType]):
    payload_type: ClassVar[type[Payload]]
    lock_notifications = False

    def __init__(self, payload: PayloadType) -> None:
        if not isinstance(payload, self.payload_type):
            raise TypeError(
                f'{type(self).__name__} requires a '
                f'{self.payload_type.__name__}, '
                f'got {type(payload).__name__}'
            )
        self.payload: PayloadType = payload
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
    def _load_payload_mapping(
        cls, payload: dict[str, Any] | str
    ) -> dict[str, Any]:
        if isinstance(payload, str):
            payload = json.loads(payload, parse_float=Decimal)
        if not isinstance(payload, dict):
            raise TypeError('Notification payload must be a mapping')
        return payload

    @classmethod
    @abstractmethod
    def deserialize(cls, payload: dict[str, Any] | str) -> Any:
        """Deserialize a stored or PostgreSQL notification payload."""

    @classmethod
    @abstractmethod
    def build_from_payload(
        cls,
        notification_payload: dict[str, Any] | str,
        callbacks: list[Callback],
    ) -> BaseChannel[PayloadType]:
        """Build a channel instance carrying deserialized notification data."""

    def execute_callbacks(self) -> None:
        for callback in self.callbacks:
            callback(self.payload)


@dataclass(frozen=True)
class ChannelNotification(Generic[PayloadType]):
    channel: type[BaseChannel[PayloadType]]
    payload: PayloadType
    raw: Notify

    @classmethod
    def from_notify(
        cls,
        notification: Notify,
        channels: Iterable[type[BaseChannel[Payload]]] = (),
    ) -> ChannelNotification[Payload]:
        return channel_notification_from_notify(notification, channels)


class Channel(BaseChannel[PayloadType], Generic[PayloadType]):
    payload_type: ClassVar[type[PayloadType]]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        payload_type = getattr(cls, 'payload_type', None)
        if (
            not isinstance(payload_type, type)
            or not issubclass(payload_type, Payload)
        ):
            raise TypeError(
                f'{cls.__qualname__} must declare a Payload subclass '
                'as payload_type'
            )

    @classmethod
    def deserialize(
        cls, payload: dict[str, Any] | str
    ) -> PayloadType:
        """Validate the ``kwargs`` envelope as this channel's payload type."""
        payload_mapping = cls._load_payload_mapping(payload)
        return cls.payload_type.model_validate(payload_mapping['kwargs'])

    @classmethod
    def build_from_payload(
        cls,
        notification_payload: dict[str, Any] | str,
        callbacks: list[Callback],
    ) -> Channel[PayloadType]:
        channel = cls(cls.deserialize(notification_payload))
        channel.callbacks.extend(callbacks)
        return channel

    def serialize(self) -> str:
        """Serialize while preserving the historical notification envelope."""
        return json.dumps({
            'kwargs': self.payload.model_dump(mode='json'),
        })


class TriggerPayload(Payload, Generic[ModelType]):
    old: ModelType | None
    new: ModelType | None
    context: dict[str, Any] | None = None


class TriggerChannel(
    BaseChannel[TriggerPayload[ModelType]],
    Generic[ModelType],
):
    model: ClassVar[type[models.Model]]
    payload_type: ClassVar[type[TriggerPayload[ModelType]]]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        model = getattr(cls, 'model', None)
        if not isinstance(model, type) or not issubclass(model, models.Model):
            raise TypeError(
                f'{cls.__qualname__} must set model to a Django model class'
            )
        field_definitions = cast(
            dict[str, Any],
            {
                'old': (model | None, ...),
                'new': (model | None, ...),
            },
        )
        cls.payload_type = cast(
            type[TriggerPayload[ModelType]],
            create_model(
                f'{cls.__qualname__}Payload',
                __base__=TriggerPayload,
                __module__=cls.__module__,
                **field_definitions,
            ),
        )

    @classmethod
    def deserialize(
        cls, payload: dict[str, Any] | str
    ) -> TriggerPayload[ModelType]:
        """Rebuild trigger rows, then validate them as a trigger payload."""
        return cls.payload_type.model_validate(
            cls._deserialize_trigger_payload(payload)
        )

    @classmethod
    def build_from_payload(
        cls,
        notification_payload: dict[str, Any] | str,
        callbacks: list[Callback],
    ) -> TriggerChannel[ModelType]:
        channel = cls(cls.deserialize(notification_payload))
        channel.callbacks.extend(callbacks)
        return channel

    @classmethod
    def pass_context_to_listeners(cls) -> bool:
        return getattr(settings, 'PGPUBSUB_PASS_CONTEXT_TO_LISTENERS', False)

    @classmethod
    def _deserialize_trigger_payload(
        cls, payload: dict[str, Any] | str
    ) -> dict[str, Any]:
        payload_dict = cls._load_payload_mapping(payload)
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
        fields: dict[str, Any] = {'old': old, 'new': new}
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
    channels: Iterable[type[BaseChannel[Payload]]] = (),
) -> ChannelNotification[Payload]:
    """Build a typed notification envelope from a psycopg notification.

    The channel is looked up among ``channels`` first, then among the channels
    with processing listeners. A streaming listener passes its own channels
    because a channel which is only streamed has no processing listener.
    """
    channel_cls = next(
        (
            candidate
            for candidate in channels
            if candidate.listen_safe_name() == notification.channel
        ),
        None,
    )
    if channel_cls is None:
        channel_cls, _ = BaseChannel.get(notification.channel)
    channel = channel_cls.build_from_payload(
        notification.payload,
        callbacks=[],
    )
    return ChannelNotification(
        channel=channel_cls,
        payload=channel.payload,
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


ChannelReference: TypeAlias = type[BaseChannel[Any]] | str


def locate_channel(channel: ChannelReference) -> type[BaseChannel[Payload]]:
    if isinstance(channel, str):
        located = locate(channel)
    else:
        located = channel
    if not isinstance(located, type) or not issubclass(located, BaseChannel):
        raise ChannelNotFound()
    return located


def _registered_subclasses(
    requested_channels: list[type[BaseChannel[Payload]]],
) -> list[type[BaseChannel[Payload]]]:
    """The channels with processing listeners which subclass any requested one."""
    return [
        cast(type[BaseChannel[Payload]], channel)
        for channel in registry
        if issubclass(channel, tuple(requested_channels))
    ]


def resolve_channels(
    channels: Iterable[ChannelReference] | None = None,
) -> list[type[BaseChannel[Payload]]]:
    """Resolve channel references to the registered channel classes."""
    if channels is None:
        resolved_channels = list(registry)
    else:
        resolved_channels = _registered_subclasses(
            [locate_channel(channel) for channel in channels]
        )

    if not resolved_channels:
        raise ChannelNotFound()

    return resolved_channels


def resolve_streaming_channels(
    channels: Iterable[ChannelReference],
) -> list[type[BaseChannel[Payload]]]:
    """Resolve the channels a streaming listener may listen to.

    Unlike resolve_channels(), the requested channels do not need a processing
    listener: a channel which is only streamed has no callbacks, so it is not in
    the registry. Registered subclasses of a requested channel are included.
    """
    requested_channels = [locate_channel(channel) for channel in channels]
    # dict.fromkeys de-duplicates while keeping the requested channels first.
    resolved_channels = list(
        dict.fromkeys(requested_channels + _registered_subclasses(requested_channels))
    )

    if not resolved_channels:
        raise ChannelNotFound()

    return resolved_channels


class ChannelNotFound(Exception):
    def __str__(self) -> str:
        return 'Channel not found!'
