import pgtrigger
import pytest
from pgtrigger import registered

import pgpubsub
from pgpubsub.channel import ChannelNotFound, resolve_channels
from pgpubsub.tests.channels import (
    AuthorTriggerChannel,
    PostReads,
    StreamOnlyReads,
    TagTriggerChannel,
)
from pgpubsub.tests.models import Tag


def _triggers_on(model):
    return [trigger.name for m, trigger in registered() if m is model]


def test_a_trigger_function_installs_the_trigger_without_a_listener():
    assert _triggers_on(Tag) == [TagTriggerChannel.listen_safe_name()]
    # No processing listener was registered by declaring the trigger.
    assert TagTriggerChannel.name() not in {
        channel.name()
        for channel, callbacks in pgpubsub.channel.registry.items()
        if callbacks
    }


def test_declaring_a_trigger_and_a_listener_registers_one_trigger():
    def callback(payload):
        pass

    before = _triggers_on(Tag)
    pgpubsub.post_insert_trigger(TagTriggerChannel)
    pgpubsub.post_insert_listener(TagTriggerChannel)(callback)
    try:
        assert _triggers_on(Tag) == before
    finally:
        # Leave no trace: a registry entry would make workers listen to it.
        del pgpubsub.channel.registry[TagTriggerChannel]


def test_trigger_functions_reject_regular_channels():
    with pytest.raises(TypeError):
        pgpubsub.post_insert_trigger(PostReads)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        pgpubsub.register_trigger(PostReads, pgtrigger.Trigger(
                name='x', when=pgtrigger.After, operation=pgtrigger.Insert
            ))


def test_trigger_functions_accept_a_channel_path():
    pgpubsub.post_insert_trigger(AuthorTriggerChannel.name())


def test_processing_workers_ignore_channels_without_listeners():
    # Workers must not claim notifications (or stored rows) of channels which
    # are only streamed, since they have nothing to run for them.
    assert TagTriggerChannel not in resolve_channels()
    assert StreamOnlyReads not in resolve_channels()
    with pytest.raises(ChannelNotFound):
        resolve_channels([TagTriggerChannel])
