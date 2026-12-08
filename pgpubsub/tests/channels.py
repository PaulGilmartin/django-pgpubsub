from dataclasses import dataclass
import datetime

from pgpubsub.channel import Channel, Payload, TriggerChannel
from pgpubsub.tests.models import Author, Child, ChildOfAbstract, Media, Post


class ReadsPayload(Payload):
    model_id: int
    model_type: str
    date: datetime.date | None = None


class PostReadsPayload(ReadsPayload):
    model_type: str = 'Post'


class Reads(Channel[ReadsPayload]):
    payload_type = ReadsPayload


class PostReads(Reads):
    payload_type = PostReadsPayload


@dataclass
class MediaTriggerChannel(TriggerChannel):
    model = Media
    lock_notifications = True


@dataclass
class ChildTriggerChannel(TriggerChannel):
    model = Child
    lock_notifications = True


@dataclass
class ChildOfAbstractTriggerChannel(TriggerChannel):
    model = ChildOfAbstract
    lock_notifications = True


@dataclass
class AuthorTriggerChannel(TriggerChannel):
    model = Author
    lock_notifications = True


@dataclass
class PostTriggerChannel(TriggerChannel):
    model = Post
    lock_notifications = True
