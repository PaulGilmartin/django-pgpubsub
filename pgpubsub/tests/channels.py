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


class MediaTriggerChannel(TriggerChannel[Media]):
    model = Media
    lock_notifications = True


class ChildTriggerChannel(TriggerChannel[Child]):
    model = Child
    lock_notifications = True


class ChildOfAbstractTriggerChannel(TriggerChannel[ChildOfAbstract]):
    model = ChildOfAbstract
    lock_notifications = True


class AuthorTriggerChannel(TriggerChannel[Author]):
    model = Author
    lock_notifications = True


class PostTriggerChannel(TriggerChannel[Post]):
    model = Post
    lock_notifications = True
