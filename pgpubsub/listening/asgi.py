from asgiref.typing import (
    ASGI3Application,
    ASGIReceiveCallable,
    ASGISendCallable,
    Scope,
)

from pgpubsub.listening.streaming_listener import StreamingListener


class StreamingListenerApplication:
    """Add listener startup and shutdown using the ASGI lifespan specification."""

    def __init__(
        self,
        application: ASGI3Application,
        listener: StreamingListener,
    ):
        self.application = application
        self.listener = listener

    async def __call__(
        self,
        scope: Scope,
        receive: ASGIReceiveCallable,
        send: ASGISendCallable,
    ) -> None:
        """Handle one invocation from an ASGI server.

        The server supplies ``scope``, ``receive``, and ``send`` according to
        the ASGI specification. ``receive`` asynchronously yields lifecycle
        events here; non-lifespan invocations are passed unchanged to Django.

        A lifespan invocation represents the worker process starting or
        stopping. This wrapper handles it to start or stop the shared
        StreamingListener:
        ASGI server (e.g. Uvicorn) -> this wrapper -> listener.

        An HTTP invocation represents one request, including an SSE request.
        This wrapper passes it through to the application's normal request
        handling:
        ASGI server (e.g. Uvicorn) -> this wrapper -> Django ->
        router/view (e.g. Ninja).
        """
        if scope['type'] != 'lifespan':
            await self.application(scope, receive, send)
            return

        while True:
            message = await receive()
            message_type = message['type']

            if message_type == 'lifespan.startup':
                try:
                    await self.listener.start()
                except BaseException as exc:
                    await send(
                        {
                            'type': 'lifespan.startup.failed',
                            'message': str(exc),
                        }
                    )
                    return
                await send({'type': 'lifespan.startup.complete'})
            elif message_type == 'lifespan.shutdown':
                try:
                    await self.listener.stop()
                except BaseException as exc:
                    await send(
                        {
                            'type': 'lifespan.shutdown.failed',
                            'message': str(exc),
                        }
                    )
                    return
                await send({'type': 'lifespan.shutdown.complete'})
                return
