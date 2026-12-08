import json
from collections.abc import AsyncIterator

from django.http import HttpRequest, StreamingHttpResponse

from pgpubsub.channel import TriggerPayload
from pgpubsub.tests.channels import AuthorTriggerChannel
from pgpubsub.tests.streaming import streaming_listener


async def author_notifications(request: HttpRequest) -> StreamingHttpResponse:
    """Stream live Author trigger notifications as server-sent events."""

    async def events() -> AsyncIterator[str]:
        async with streaming_listener.stream(
            [AuthorTriggerChannel]
        ) as notifications:
            async for notification in notifications:
                payload = notification.payload
                assert isinstance(payload, TriggerPayload)
                data = {
                    'old': (
                        None
                        if payload.old is None
                        else {
                            'id': payload.old.pk,
                            'name': payload.old.name,
                        }
                    ),
                    'new': (
                        None
                        if payload.new is None
                        else {
                            'id': payload.new.pk,
                            'name': payload.new.name,
                        }
                    ),
                }
                yield f'event: author\ndata: {json.dumps(data)}\n\n'

    return StreamingHttpResponse(
        events(),
        content_type='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
        },
    )
