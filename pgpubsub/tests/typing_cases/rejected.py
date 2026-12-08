"""Channel, payload, and callback mismatches that mypy must reject.

Each line that must fail is marked with ``# error``; test_typing.py checks
that mypy reports exactly those lines.
"""
from pgpubsub import Channel, Payload, listener, notify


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
