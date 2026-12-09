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


# Each pair below installs the same Postgres trigger. The ``*_trigger``
# functions only install it; the ``*_listener`` decorators install it and also
# register the decorated function as a processing listener.

def pre_save_trigger(channel: type[TriggerChannel[Any]] | str) -> None:
    """Install a trigger notifying the channel before an insert or update."""
    _register_action_trigger(
        channel, pgtrigger.Before, pgtrigger.Update | pgtrigger.Insert)


def post_save_trigger(channel: type[TriggerChannel[Any]] | str) -> None:
    """Install a trigger notifying the channel after an insert or update."""
    _register_action_trigger(
        channel, pgtrigger.After, pgtrigger.Update | pgtrigger.Insert)


def pre_insert_trigger(channel: type[TriggerChannel[Any]] | str) -> None:
    """Install a trigger notifying the channel before an insert."""
    _register_action_trigger(channel, pgtrigger.Before, pgtrigger.Insert)


def post_insert_trigger(channel: type[TriggerChannel[Any]] | str) -> None:
    """Install a trigger notifying the channel after an insert."""
    _register_action_trigger(channel, pgtrigger.After, pgtrigger.Insert)


def pre_update_trigger(channel: type[TriggerChannel[Any]] | str) -> None:
    """Install a trigger notifying the channel before an update."""
    _register_action_trigger(channel, pgtrigger.Before, pgtrigger.Update)


def post_update_trigger(channel: type[TriggerChannel[Any]] | str) -> None:
    """Install a trigger notifying the channel after an update."""
    _register_action_trigger(channel, pgtrigger.After, pgtrigger.Update)


def pre_delete_trigger(channel: type[TriggerChannel[Any]] | str) -> None:
    """Install a trigger notifying the channel before a delete."""
    _register_action_trigger(channel, pgtrigger.Before, pgtrigger.Delete)


def post_delete_trigger(channel: type[TriggerChannel[Any]] | str) -> None:
    """Install a trigger notifying the channel after a delete."""
    _register_action_trigger(channel, pgtrigger.After, pgtrigger.Delete)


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


def _trigger_channel(
    channel: ChannelReference, caller: str
) -> type[TriggerChannel[Any]]:
    channel_cls = cast(type[TriggerChannel[Any]], locate_channel(channel))
    if not issubclass(channel_cls, TriggerChannel):
        raise TypeError(f'{caller} requires a TriggerChannel')
    return channel_cls


def _register_action_trigger(
    channel: ChannelReference,
    when: Any,
    operation: Any,
) -> type[TriggerChannel[Any]]:
    channel_cls = _trigger_channel(channel, 'Trigger functions')
    from pgpubsub.triggers import LockableNotify, Notify
    notify_cls = (
        LockableNotify if channel_cls.lock_notifications else Notify)
    _register_trigger(
        channel_cls,
        notify_cls(
            name=channel_cls.listen_safe_name(),
            when=when,
            operation=operation,
        ),
    )
    return channel_cls


def _trigger_action_listener(
    channel: ChannelReference,
    when: Any,
    operation: Any,
) -> Callable[[CallbackT], CallbackT]:
    # Same checks and registration as the *_trigger functions, plus a callback.
    channel_cls = _trigger_channel(channel, 'Trigger listeners')
    _register_action_trigger(channel_cls, when, operation)
    return _register_callback(channel_cls)


def register_trigger(channel: ChannelReference, trigger: Trigger) -> None:
    """Install a custom trigger which notifies a trigger channel.

    This installs the trigger without registering a processing listener, which
    is all a channel needs if it is only consumed by a streaming listener.
    Registering the same trigger more than once has no further effect.
    """
    _register_trigger(_trigger_channel(channel, 'register_trigger()'), trigger)


def trigger_listener(
    channel: ChannelReference,
    trigger: Trigger,
) -> Callable[[CallbackT], CallbackT]:
    channel_cls = _trigger_channel(channel, 'trigger_listener()')
    _register_trigger(channel_cls, trigger)
    return _register_callback(channel_cls)


def _register_trigger(
    channel_cls: type[TriggerChannel[Any]], trigger: Trigger
) -> None:
    registered_triggers = [
        (model, trig.name) for model, trig in registered()
    ]
    # The same channel and trigger may be used by several listeners.
    if (channel_cls.model, trigger.name) not in registered_triggers:  # type: ignore[comparison-overlap]
        pgtrigger.register(trigger)(channel_cls.model)


def _register_callback(
    channel_cls: type[TriggerChannel[Any]],
) -> Callable[[CallbackT], CallbackT]:
    def _trig_listener(callback: CallbackT) -> CallbackT:
        channel_cls.register(callback)

        @wraps(callback)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            return callback(*args, **kwargs)
        return wrapper  # type: ignore[return-value]
    return _trig_listener


class ListenerFilterProvider(Protocol):
    def get_filter(self) -> Q:
        ...
