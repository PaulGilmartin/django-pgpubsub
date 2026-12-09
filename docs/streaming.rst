.. _streaming:

Streaming Listeners
===================

So far we have used *processing listeners*: ``listen`` worker processes which
run our listener functions whenever a notification arrives. A *streaming
listener* is for a different job. Instead of running a function in the
background, it hands each live notification to the web requests that are
currently open, so that we can push it straight to a browser, for example as
server-sent events (SSE).

Staying with our example, suppose we want a page which shows new ``Author``
rows the moment they are inserted. Creating the first ``Post`` for an author is
background work for a processing listener. Showing the author on a live page
is a streaming listener's job. We can do both from the same
``AuthorTriggerChannel``: see :ref:`listener_modes`.

.. note::

    Streaming is for ASGI applications. Each ASGI process needs a running
    event loop, which is why a streaming listener is started by the ASGI server
    and not from ``AppConfig.ready()``.


How it works
------------

Every ASGI worker process owns exactly one ``StreamingListener``. It opens
**one** asynchronous PostgreSQL connection which ``LISTEN``\ s to our channels.
Each open request which wants notifications registers its own small, bounded
queue with that listener, and the listener copies every matching notification
into each registered queue:

.. code-block:: text

    PostgreSQL NOTIFY
          |
          v
    ASGI worker process
      StreamingListener  (one connection per process)
          |-- queue --> request 1 --> browser 1
          |-- queue --> request 2 --> browser 2
          '-- queue --> request 3 --> browser 3

Note that:

* Adding a request never opens another database connection. A thousand open
  browsers cost one connection per ASGI worker, not a thousand.
* Postgres delivers each ``NOTIFY`` to every process listening on the channel,
  so with several ASGI workers each one receives the notification and serves
  its own clients.
* Every request gets its own queue, so every request receives every matching
  notification. This is a broadcast, which is the opposite of the
  competing-consumers behaviour of ``lock_notifications`` on a processing
  listener.


Install the Trigger
-------------------

Our example channel is a ``TriggerChannel``, so something has to install the
Postgres trigger which sends its notifications. We declare it under the
channel, in the app's ``channels.py``:

.. code-block:: python

    # channels.py
    import pgpubsub
    from pgpubsub.channel import TriggerChannel
    from pgpubsub.tests.models import Author


    class AuthorTriggerChannel(TriggerChannel[Author]):
        model = Author


    pgpubsub.post_insert_trigger(AuthorTriggerChannel)

There is one function for each event, such as ``post_insert_trigger``,
``post_update_trigger`` and ``post_delete_trigger`` (and the ``pre_`` and
``*_save_`` variants), and ``register_trigger`` for a custom ``pgtrigger``
trigger. Note that:

* A streaming listener does not need a processing listener, or a ``listen``
  worker. This is all the setup the trigger needs.
* As with any ``django-pgtrigger`` trigger, we need to run ``makemigrations``
  and ``migrate`` after declaring it.
* The module must be imported at startup, so import ``channels`` in the app's
  ``AppConfig.ready()``, in the same way as we import ``listeners``.
* If the same channel also has a processing listener such as
  ``post_insert_listener``, that decorator installs the same trigger, so
  declaring both is harmless.
* Leave ``lock_notifications`` off for a channel which is only streamed. With it
  on, the trigger stores a ``Notification`` row for every change, and no worker
  would ever process and remove them.

A channel which is notified with ``pgpubsub.notify`` rather than a trigger needs
none of this.


Define the Listener
-------------------

We create the listener once, in a module our views and ASGI file can both
import, and tell it which channels it should listen to:

.. code-block:: python

    # streaming.py
    from pgpubsub import StreamingListener
    from pgpubsub.tests.channels import AuthorTriggerChannel

    streaming_listener = StreamingListener(channels=[AuthorTriggerChannel])

The channels are the same channel classes we use everywhere else in
``pgpubsub``, so the payload sent through them is the same typed payload a
processing listener would receive.


Start and Stop it with the ASGI Server
--------------------------------------

``StreamingListenerApplication`` wraps our normal ASGI application. When the
ASGI server starts a worker process it starts the listener, and when the worker
shuts down it stops it. Every other request is passed to Django unchanged:

.. code-block:: python

    # asgi.py
    import os

    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'settings')

    from django.core.asgi import get_asgi_application

    from pgpubsub import StreamingListenerApplication

    django_application = get_asgi_application()

    from streaming import streaming_listener

    application = StreamingListenerApplication(
        django_application,
        streaming_listener,
    )

Run it with any ASGI server, for example ``uvicorn asgi:application``. If the
listener cannot connect when the worker starts, the ASGI lifespan startup is
reported as failed so that a broken worker does not appear healthy.


Subscribe from a View
---------------------

A view subscribes with ``stream()``. It is an async context manager which
yields an async iterator of notifications. Here is a Django view which sends
each new or changed ``Author`` to the browser as a server-sent event:

.. code-block:: python

    # views.py
    import json
    from collections.abc import AsyncIterator

    from django.http import HttpRequest, StreamingHttpResponse

    from pgpubsub.tests.channels import AuthorTriggerChannel
    from streaming import streaming_listener


    async def author_notifications(request: HttpRequest) -> StreamingHttpResponse:
        async def events() -> AsyncIterator[str]:
            async with streaming_listener.stream(
                AuthorTriggerChannel
            ) as notifications:
                async for notification in notifications:
                    payload = notification.payload
                    data = {
                        'old': payload.old and {'id': payload.old.pk},
                        'new': payload.new and {'id': payload.new.pk},
                    }
                    yield f'event: author\ndata: {json.dumps(data)}\n\n'

        return StreamingHttpResponse(
            events(),
            content_type='text/event-stream',
            headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
        )

A few notes on the above:

* Each item is a ``ChannelNotification``. Its ``payload`` is the same typed
  payload a processing listener receives, so for ``AuthorTriggerChannel``
  ``payload.new`` is an ``Author`` (or ``None``).
* When we pass a **single channel** to ``stream()``, as above, type checkers
  know the exact payload type, which is why ``payload.new.pk`` needs no cast.
* When we pass **several channels**, or none, the payload is typed as the
  base ``Payload`` and we narrow it with ``isinstance``:

  .. code-block:: python

      async with streaming_listener.stream([PostReads, AuthorTriggerChannel]) as notifications:
          async for notification in notifications:
              if isinstance(notification.payload, PostReadsPayload):
                  ...

* ``stream()`` can only select channels which were given to the
  ``StreamingListener`` itself, and it raises ``StreamingListenerNotRunning``
  if the listener has not been started.
* When the browser disconnects, Django cancels the response, the ``async with``
  block exits and the request's queue is removed. We do not need any cleanup
  code of our own.
* Streaming runs in the view's own event loop. The view never opens a
  PostgreSQL connection, and it should not call blocking Django ORM code
  without ``sync_to_async``.

.. warning::

    ``pgpubsub`` has no idea who is allowed to see a notification. Being
    subscribed to a channel is not an access-control boundary, so the view must
    check permissions itself and only send the client what it may see.


Slow Clients
------------

A browser on a bad connection must not be able to slow everybody else down, or
make the server's memory grow without limit. Each request queue is therefore
bounded:

.. code-block:: python

    StreamingListener(channels=[AuthorTriggerChannel], max_queue_size=100)

``max_queue_size`` is the default for every request, and a single call can
override it with ``stream(..., max_queue_size=10)``. If a request's queue fills
up, only that request is disconnected: its iterator raises
``StreamingSubscriberOverflow`` the next time it is read, and every other
request carries on as normal. We can catch that exception in the view to end
the response (or tell the client to reconnect).


Failures and Reconnecting
-------------------------

If the listener's connection to PostgreSQL drops, the listener reconnects with
exponential backoff and keeps all the currently open requests subscribed:

.. code-block:: python

    StreamingListener(
        channels=[AuthorTriggerChannel],
        reconnect_attempts=5,       # 0 disables reconnecting
        reconnect_delay=0.1,        # seconds before the first retry
        max_reconnect_delay=5.0,    # the delay doubles up to this limit
    )

If it cannot reconnect, the listener moves to a ``failed`` state and every
waiting request is woken with ``StreamingListenerFailed`` (with
``StreamingListenerStopped`` if the listener was stopped instead), so that no
request is ever left hanging on a dead connection. The original error is
available as ``streaming_listener.failure``.

When the worker shuts down, any request still streaming is woken with
``StreamingListenerStopped``. A view which wants to end its response quietly
can catch it (all four exceptions can be imported from ``pgpubsub``):

.. code-block:: python

    from pgpubsub import StreamingListenerStopped

    async def events():
        try:
            async with streaming_listener.stream(AuthorTriggerChannel) as notifications:
                async for notification in notifications:
                    yield ...
        except StreamingListenerStopped:
            return

.. note::

    Streaming is **live only**. A notification sent while the listener was
    disconnected, or before a client connected, is not replayed. If a client
    must not miss anything, have it fetch the current state from the database
    when it (re)connects and use the stream for updates.


What Streaming Does Not Do
--------------------------

A streaming listener never runs ``@listener`` callbacks and never reads,
locks or deletes stored ``Notification`` rows. In particular:

* ``lock_notifications`` has no effect on streaming. A channel with
  ``lock_notifications = True`` still broadcasts every live notification to all
  streaming requests, and the stored rows are left for a processing listener.
* ``--recover`` and ``process_stored_notifications`` are for processing
  listeners only.
* Streaming and processing listeners can use the same channel at the same time.
  Use a processing listener for work which must happen exactly once, and a
  streaming listener to show people what is happening.


Trying it out
-------------

``pgpubsub.tests`` contains a runnable version of everything above: the
listener in ``tests/streaming.py``, the ASGI application in ``tests/asgi.py``,
the view in ``tests/views.py`` and the URL ``events/authors/`` in
``tests/urls.py``. With ``DATABASE_URL`` set and migrations applied, run the
ASGI application with an ASGI server, open ``/events/authors/`` and create an
``Author``:

.. code-block:: text

    # shell 1
    uvicorn pgpubsub.tests.asgi:application

    # shell 2
    curl -N localhost:8000/events/authors/

    # shell 3 (python manage.py shell)
    from pgpubsub.tests.models import Author
    Author.objects.create(name='Billy')

The ``curl`` window prints an ``event: author`` message as soon as the row is
inserted.
