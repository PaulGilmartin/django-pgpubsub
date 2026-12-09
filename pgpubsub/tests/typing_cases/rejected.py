"""Channel, payload, and callback mismatches that mypy must reject.

Each line that must fail is marked with ``# error``; test_typing.py checks
that mypy reports exactly those lines.
"""
from pgpubsub import (
    Channel,
    Payload,
    StreamingListener,
    listener,
    notify,
    post_insert_trigger,
)


class AlphaPayload(Payload):
    value: int


class BetaPayload(Payload):
    label: str


class AlphaChannel(Channel[AlphaPayload]):
    payload_type = AlphaPayload


notify(AlphaChannel, BetaPayload(label='x'))  # error


@listener(AlphaChannel)  # error
def handle_beta(payload: BetaPayload) -> None:
    print(payload.label)


@listener(AlphaChannel)
def handle_alpha(payload: AlphaPayload) -> None:
    print(payload.missing)  # error


async def read_alpha_stream(streaming_listener: StreamingListener) -> None:
    async with streaming_listener.stream(AlphaChannel) as notifications:
        async for notification in notifications:
            print(notification.payload.value)
            print(notification.payload.missing)  # error


class BetaChannel(Channel[BetaPayload]):
    payload_type = BetaPayload


async def read_mixed_stream(streaming_listener: StreamingListener) -> None:
    async with streaming_listener.stream(
        [AlphaChannel, BetaChannel]
    ) as notifications:
        async for notification in notifications:
            print(notification.payload.value)  # error
            if isinstance(notification.payload, AlphaPayload):
                print(notification.payload.value)


post_insert_trigger(AlphaChannel)  # error
