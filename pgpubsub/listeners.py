from functools import wraps
from typing import Any, Callable, cast, overload, Protocol, TypeVar

import pgtrigger
from django.db.models import Q
from pgtrigger import Trigger, registered

from pgpubsub.channel import (
    locate_channel,
    ChannelReference,
    Channel,
    Payload,
    PayloadType,
    TriggerChannel,
)

CallbackT = TypeVar('CallbackT', bound=Callable[..., Any])
ResultType = TypeVar('ResultType')


@overload
def listener(
    channel: type[Channel[PayloadType]],
) -> Callable[
    [Callable[[PayloadType], ResultType]],
    Callable[[PayloadType], ResultType],
]:
    ...


@overload
def listener(channel: str) -> Callable[[CallbackT], CallbackT]:
    ...


def listener(channel: ChannelReference) -> Callable[[Any], Any]:
    """Register a callback that receives the channel's payload object."""
    channel_cls = cast(type[Channel[Payload]], locate_channel(channel))
    if not issubclass(channel_cls, Channel):
        raise TypeError('listener() requires a regular Channel')

    def _listen(callback: Callable[[Any], Any]) -> Callable[[Any], Any]:
        channel_cls.register(callback)
        @wraps(callback)
        def wrapper(payload: Any) -> Any:
            return callback(payload)
        return wrapper
    return _listen


def pre_save_listener(
    channel: type[TriggerChannel[Any]] | str,
) -> Callable[[CallbackT], CallbackT]:
    return _trigger_action_listener(
        channel,
        pgtrigger.Before,
        pgtrigger.Update | pgtrigger.Insert,
        )


def post_save_listener(
    channel: type[TriggerChannel[Any]] | str,
) -> Callable[[CallbackT], CallbackT]:
    return _trigger_action_listener(
        channel,
        pgtrigger.After,
        pgtrigger.Update | pgtrigger.Insert,
        )


def pre_update_listener(
    channel: type[TriggerChannel[Any]] | str,
) -> Callable[[CallbackT], CallbackT]:
    return _trigger_action_listener(
        channel, pgtrigger.Before, pgtrigger.Update)


def post_update_listener(
    channel: type[TriggerChannel[Any]] | str,
) -> Callable[[CallbackT], CallbackT]:
    return _trigger_action_listener(
        channel, pgtrigger.After, pgtrigger.Update)


def pre_insert_listener(
    channel: type[TriggerChannel[Any]] | str,
) -> Callable[[CallbackT], CallbackT]:
    return _trigger_action_listener(
        channel, pgtrigger.Before, pgtrigger.Insert)


def post_insert_listener(
    channel: type[TriggerChannel[Any]] | str,
) -> Callable[[CallbackT], CallbackT]:
    return _trigger_action_listener(
        channel, pgtrigger.After, pgtrigger.Insert)


def pre_delete_listener(
    channel: type[TriggerChannel[Any]] | str,
) -> Callable[[CallbackT], CallbackT]:
    return _trigger_action_listener(
        channel, pgtrigger.Before, pgtrigger.Delete)


def post_delete_listener(
    channel: type[TriggerChannel[Any]] | str,
) -> Callable[[CallbackT], CallbackT]:
    return _trigger_action_listener(
        channel, pgtrigger.After, pgtrigger.Delete)


def _trigger_action_listener(
    channel: type[TriggerChannel[Any]] | str,
    when: Any,
    operation: Any,
) -> Callable[[CallbackT], CallbackT]:
    channel_cls = cast(type[TriggerChannel[Any]], locate_channel(channel))
    if not issubclass(channel_cls, TriggerChannel):
        raise TypeError('Trigger listeners require a TriggerChannel')
    from pgpubsub.triggers import LockableNotify, Notify
    notify_cls = (
        LockableNotify if channel_cls.lock_notifications else Notify)
    return trigger_listener(
        channel_cls,
        trigger=notify_cls(
            name=channel_cls.listen_safe_name(),
            when=when,
            operation=operation,
        ),
    )


def trigger_listener(
    channel: ChannelReference,
    trigger: Trigger,
) -> Callable[[CallbackT], CallbackT]:
    channel_cls = cast(type[TriggerChannel[Any]], locate_channel(channel))
    if not issubclass(channel_cls, TriggerChannel):
        raise TypeError('trigger_listener() requires a TriggerChannel')

    def _trig_listener(callback: CallbackT) -> CallbackT:
        triggers_already_registered = registered()
        model_to_trigger_name = [
            (model, trig.name)
            for model, trig in triggers_already_registered
        ]

        if (channel_cls.model, trigger.name) not in model_to_trigger_name:  # type: ignore[comparison-overlap]
            # This can happen when the same channel/trigger is used
            # for multiple listeners
            pgtrigger.register(trigger)(channel_cls.model)

        channel_cls.register(callback)

        @wraps(callback)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            return callback(*args, **kwargs)
        return wrapper  # type: ignore[return-value]
    return _trig_listener


class ListenerFilterProvider(Protocol):
    def get_filter(self) -> Q:
        ...
