import datetime
import json

import pytest

from pgpubsub.channel import Channel, Payload


class PayloadOne(Payload):
    arg1: str
    arg2: dict[int, int]
    default_arg1: float = 0.0


class ChannelOne(Channel[PayloadOne]):
    payload_type = PayloadOne


class PayloadTwo(Payload):
    arg1: dict[str, bool]
    default_arg1: bool = False
    default_arg2: int = 0


class ChannelTwo(Channel[PayloadTwo]):
    payload_type = PayloadTwo


class PayloadThree(Payload):
    arg1: datetime.date
    arg2: dict[datetime.date, bool]
    arg3: dict[str, datetime.datetime]


class ChannelThree(Channel[PayloadThree]):
    payload_type = PayloadThree


class PayloadFour(Payload):
    arg1: list[datetime.date]
    arg2: set[float]
    arg3: tuple[str, ...]


class ChannelFour(Channel[PayloadFour]):
    payload_type = PayloadFour


def test_deserialize_1():
    deserialized = _deserialize(
        ChannelOne, arg1='1', arg2={1: 2}, default_arg1=3.4
    )
    assert {'arg1': '1', 'arg2': {1: 2},
            'default_arg1': 3.4} == deserialized


def test_deserialize_2():
    deserialized = _deserialize(
        ChannelTwo, arg1={'Paul': False}, default_arg1=True)
    assert {'arg1': {'Paul': False},
            'default_arg1': True,
            'default_arg2': 0} == deserialized


def test_deserialize_3():
    deserialized = _deserialize(
        ChannelThree,
        arg1=datetime.date(2021, 1, 1),
        arg2={
            datetime.date(2021, 1, 7): True,
            datetime.date(2021, 1, 17): False,
        },
        arg3={'chosen_date': datetime.datetime(2021, 1, 1, 9, 30)},
    )

    assert {
        'arg1': datetime.date(2021, 1, 1),
        'arg2': {datetime.date(2021, 1, 7): True, datetime.date(2021, 1, 17): False},
        'arg3': {'chosen_date': datetime.datetime(2021, 1, 1, 9, 30)},
    } == deserialized


def test_deserialize_4():
    deserialized = _deserialize(
        ChannelFour,
        arg1=[datetime.date(2021, 1, 1), datetime.date(2021, 1, 2)],
        arg2={1.0, 2.1},
        arg3=('hello', 'world'),
    )
    assert {
        'arg1': [datetime.date(2021, 1, 1), datetime.date(2021, 1, 2)],
        'arg2': {1.0, 2.1},
        'arg3': ('hello', 'world'),
    } == deserialized


def test_regular_channel_preserves_kwargs_envelope():
    serialized = ChannelOne(PayloadOne(arg1='1', arg2={1: 2})).serialize()

    assert json.loads(serialized) == {
        'kwargs': {
            'arg1': '1',
            'arg2': {'1': 2},
            'default_arg1': 0.0,
        },
    }


def test_regular_channel_requires_payload_type():
    with pytest.raises(TypeError, match='payload_type'):
        class InvalidChannel(Channel):
            pass


def _deserialize(channel_cls, **kwargs):
    serialized = channel_cls(channel_cls.payload_type(**kwargs)).serialize()
    return channel_cls.deserialize(serialized).model_dump()
