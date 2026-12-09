django-pgpubsub
===============

``django-pgpubsub`` builds on Postgres'
`LISTEN/NOTIFY <https://www.postgresql.org/docs/current/sql-notify.html>`__
protocol so that a Django application can react to changes in its database,
with no extra infrastructure. It gives us:

- **Live updates from the database straight to the browser.** We can stream
  notifications to open web requests as server-sent events, with no background
  worker, polling or message broker in between.

- **An asynchronous, distributed message processing network.** We can run our
  python callbacks in background worker processes, with exactly-once processing
  and recovery. The simple user-friendly interface, minimal infrastructural
  requirements and the ability to leverage Postgres' transactional behaviour
  make this a solid, lightweight alternative to AMQP messaging services, such as
  `Celery <https://docs.celeryq.dev/en/stable/search.html?q=amqp>`__.

Define a channel once and use it either way, or both at the same time.
See :ref:`listener_modes`.


Primary Authors
---------------
* `Paul Gilmartin <https://github.com/PaulGilmartin>`__
* `Wesley Kendall <https://github.com/wesleykendall>`__



Highlights
----------

- **Stream Live Updates to the Browser**: an ASGI process holds one database
  connection which ``LISTEN``\ s for notifications and pushes each one to every
  open browser, for example as server-sent events. There is no background
  worker to run and no polling: a row is inserted and the page updates.
  Adding another browser never opens another database connection.
  See :ref:`streaming`.

- **Minimal Operational Infrastructure**: If you're already running a Django application
  on top of a Postgres database, the installation of this library is the sum total
  of the operational work required to stream live updates or to implement a
  distributed message processing framework. No additional frameworks or
  technologies are required.

- **Integration with Postgres Triggers (via django-pgtrigger)**:
  To quote the `official <https://www.postgresql.org/docs/current/sql-notify.html>`__
  Postgres docs:

  *"When NOTIFY is used to signal the occurrence of changes to a particular table,
  a useful programming technique is to put the NOTIFY in a statement trigger that is triggered
  by table updates.
  In this way, notification happens automatically when the table is changed,
  and the application programmer cannot accidentally forget to do it."*

  By making use of the ``django-pgtrigger``
  `library <https://pypi.org/project/django-pgtrigger/>`__, ``django-pgpubsub``
  offers a Django application layer abstraction of the trigger-notify Postgres
  pattern. This allows developers to easily write python-callbacks which will
  be invoked (asynchronously) whenever a custom ``django-pgtrigger`` is invoked.
  Utilising a Postgres-trigger as the ground-zero for emitting a
  message based on a database table event is far more robust than relying
  on something at the application layer (for example, a ``post_save`` signal,
  which could easily be missed if the ``bulk_create`` method was used).

- **Lightweight Polling**: in both modes, we make use of the Postgres ``LISTEN/NOTIFY``
  protocol to achieve notification polling without database queries while
  waiting for messages. Version 2.0 consumes pending protocol input directly
  from Psycopg 3 instead of executing a dummy ``SELECT 1`` query.

- **Two ways to consume a channel**: *processing listeners* run our python
  callbacks in ``listen`` worker processes (the Celery-like mode), while
  *streaming listeners* push live notifications to open ASGI requests, for
  example as server-sent events, using a single database connection per
  process. Both can consume the same channel at the same time.
  See :ref:`listener_modes`.

- **Typed payloads**: every channel declares the type of its payload, so
  ``notify`` calls and listener functions are checked by ``mypy`` and callbacks
  receive validated objects instead of loose keyword arguments.

- **Exactly-once notification processing** (processing listeners): ``django-pgpubsub`` can be configured so
  that notifications are processed exactly once. This is achieved by storing
  a copy of each new notification in the database and mandating that a notification
  processor must obtain a postgres lock on that message before processing it.
  This allows us to have concurrent processes listening to the same message channel
  with the guarantee that no two listeners will act on the same notification. Moreover,
  the use of Django's ``.select_for_update(skip_locked=True)`` method allows
  concurrent listeners to continue processing incoming messages without waiting
  for lock-release events from other listening processes.

- **Durability and Recovery** (processing listeners): ``django-pgpubsub`` can be configured so that
  notifications are stored in the database before they're sent to be processed.
  This allows us to replay any notification which may have been missed by listening
  processes, for example in the event a notification was sent whilst the listening
  processes were down.

- **Atomicity**: The Postgres ``NOTIFY`` protocol respects the atomicity
  of the transaction in which it is invoked. The result of this is that
  any notifications sent using ``django-pgpubsub`` will be sent if and only if
  the transaction in which it sent is successfully committed to the database.



Limitations
-----------

- A database-based queue will not be capable of the same volume of throughput as a dedicated
  AMQP queue.

- If a message is sent using Postgres' ``NOTIFY`` and no process is listening at that time,
  the message is lost forever. As explained in the **Durability and Recovery** section above,
  pgpubsub can easily be configured so that we can replay "lost" messages, but this comes at the
  performance penalty of inserting a row into a table before sending each notification. This is the same
  penalty we must pay if we wish to have concurrent processes listening to the same channel without
  duplicate notification processing, as explained in the **Exactly-once notification processing** section above.

- Streaming listeners are live only: they never replay a notification which
  was sent before a request started listening, and the stored notifications
  above do not apply to them.


Alternatives
------------

- `Celery <https://docs.celeryq.dev/en/stable/search.html?q=amqp>`__: The canonical distributed message processing library for django based applications. This can handle large volumes of throughput and is well tested in production.
  It is however operationally quite heavy to maintain and set-up.

- `Procrastinate <https://procrastinate.readthedocs.io/>`__: This was a library we discovered whilst developing ``pgpubsub`` which also implements a distributed message processing library using the Postgres ``LISTEN/NOTIFY`` protocol. Whilst ``Procrastinate`` is well tested and offers several features which are not currently offered by ``pgpubsub``, we believe that the interface of ``pgpubsub`` coupled with the integration with django and Postgres triggers make our library a good alternative for certain use cases.



Quickstart
==========


Prerequisites
-------------

Version 2.0.0 requires Python 3.10 or later, Django 4.2 or later, Psycopg
3.3.9 or later, and django-pgtrigger 4.17.0 or later. See
:doc:`installation` for the precise tested compatibility matrix.


Installing
----------

.. code-block::

    pip install "django-pgpubsub==2.0.0"

``django-pgpubsub`` ships with a ``Notification`` model. This table must
be added to the app's database via the usual django ``migrate`` command.
We should also add ``pgpubsub`` and ``pgtrigger`` into ``INSTALLED_APPS``.
Additionally, if we wish to run the ``pgpubsub`` tests, we need to add
``pgpubsub.tests`` into ``INSTALLED_APPS`` too.


Minimal Example
===============

Let's get a brief overview of how to use ``pgpubsub`` with a single channel.
There are two ways to consume it, which we describe in turn: streaming every
new ``Author`` to the browser, and asynchronously creating a ``Post`` row in a
background worker whenever an ``Author`` row is inserted into the database.
For these examples, our notifying event will come from a postgres trigger,
but this is not a requirement for all notifying events. A more detailed
version of the second example, and an example which does not use a postgres
trigger, can be found in the :ref:`example_app` section.


Streaming Live Updates to the Browser
-------------------------------------

Suppose we want a page which shows new ``Author`` rows the moment they're
inserted. With a *streaming listener*, our ASGI server keeps a single database
connection ``LISTEN``\ ing to a channel and pushes each notification to every
open browser, for example as server-sent events. No background worker is
involved.

Define a Channel
~~~~~~~~~~~~~~~~

Channels are the medium through which we send notifications.
We define our channel in our app's ``channels.py`` file by subclassing
``TriggerChannel`` for our model, and we declare the trigger which sends the
notifications under it:

.. code-block:: python

    import pgpubsub
    from pgpubsub.channel import TriggerChannel
    from pgpubsub.tests.models import Author


    class AuthorTriggerChannel(TriggerChannel[Author]):
        model = Author


    pgpubsub.post_insert_trigger(AuthorTriggerChannel)

As with ``django-pgtrigger``, we need to run ``makemigrations`` and ``migrate``
after declaring a trigger, and ``channels`` must be imported in our app's
``AppConfig.ready()`` so that the trigger is registered at startup.

Start the Streaming Listener
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

We create one ``StreamingListener`` and wrap our ASGI application with
``StreamingListenerApplication``, which starts the listener when the server
starts and stops it when the server shuts down:

.. code-block:: python

    # streaming.py
    from pgpubsub import StreamingListener
    from pgpubsub.tests.channels import AuthorTriggerChannel

    streaming_listener = StreamingListener(channels=[AuthorTriggerChannel])


    # asgi.py
    from django.core.asgi import get_asgi_application
    from pgpubsub import StreamingListenerApplication

    application = StreamingListenerApplication(
        get_asgi_application(),
        streaming_listener,
    )

Subscribe from a View
~~~~~~~~~~~~~~~~~~~~~

Finally, a view subscribes with ``stream()``. The payload of every trigger
notification has an ``old`` and a ``new`` field, which are the row before and
after the change (so for an insert, ``old`` is ``None``). Streaming a single
channel gives us a fully typed payload, so ``payload.new`` is an ``Author``:

.. code-block:: python

    async def author_notifications(request: HttpRequest) -> StreamingHttpResponse:
        async def events() -> AsyncIterator[str]:
            async with streaming_listener.stream(AuthorTriggerChannel) as notifications:
                async for notification in notifications:
                    author = notification.payload.new
                    yield f'event: author\ndata: {json.dumps({"id": author.pk})}\n\n'

        return StreamingHttpResponse(events(), content_type='text/event-stream')

Now whenever an ``Author`` is inserted into our database, every open page
receives it straight away. See :ref:`streaming` for the full guide.


Running Background Tasks from the Database
------------------------------------------

Now let's use the same ``AuthorTriggerChannel`` to asynchronously create a
``Post`` row whenever an ``Author`` row is inserted into the database.

Define a Listener
~~~~~~~~~~~~~~~~~

A *processing listener* is the function which processes notifications sent through a channel.
We define our listener in our app's ``listeners.py`` file as follows:

.. code-block:: python

    import datetime

    import pgpubsub
    from pgpubsub.channel import TriggerPayload
    from pgpubsub.tests.channels import AuthorTriggerChannel
    from pgpubsub.tests.models import Author, Post


    @pgpubsub.post_insert_listener(AuthorTriggerChannel)
    def create_first_post_for_author(payload: TriggerPayload[Author]) -> None:
        assert payload.new is not None
        print(f'Creating first post for {payload.new.name}')
        Post.objects.create(
            author_id=payload.new.pk,
            content='Welcome! This is your first post',
            date=datetime.date.today(),
        )


.. note::

    Since ``AuthorTriggerChannel`` is a trigger-based channel, we need
    to perform a ``migrate`` command after first defining the above listener
    so as to install the underlying trigger in the database. The listener
    decorator installs the same trigger as ``post_insert_trigger``, so if we
    already declared that for streaming above, there is nothing more to add.

Finally, we must also ensure that this ``listeners.py`` module is imported into the app's config
class. In this example, our app is called "tests":

.. code-block:: python

    # tests/apps.py
    from django.apps import AppConfig


    class TestsConfig(AppConfig):
        name = 'tests'

        def ready(self) -> None:
            import pgpubsub.tests.listeners

Start Listening
~~~~~~~~~~~~~~~

To have our listener function listen for notifications on the ``AuthorTriggerChannel``,
we use the ``listen`` management command:

.. code-block::

    ./manage.py listen

Now whenever an ``Author`` is inserted into our database, our listener process creates
a ``Post`` object referencing that ``Author``.


Developing and Contributing
===========================

For a quick end-to-end check against disposable PostgreSQL 16:

.. code-block::

    ./smoke_test/run.sh

That script starts PostgreSQL, runs migrations, and exercises both the
processing and the streaming path for ``AuthorTriggerChannel``, before tearing
the database down.

The ``smoke_test`` directory contains:

* ``docker-compose.yml``: a disposable PostgreSQL 16 service.
* ``run.sh``: starts PostgreSQL, waits until it is healthy, runs migrations,
  executes the smoke test, and tears the database down.
* ``smoke_test.py``: creates an ``Author``, lets the Postgres trigger notify
  ``AuthorTriggerChannel``, processes the notification, and asserts that the
  welcome ``Post`` is created. It then checks that a streaming listener
  receives a new ``Author`` notification.

For the unit suite:

.. code-block::

    export DATABASE_URL=postgres://postgres:postgres@127.0.0.1:55432/django_pgpubsub
    docker compose --project-name django-pgpubsub-tests -f smoke_test/docker-compose.yml up --detach --wait
    poetry run pytest
    docker compose --project-name django-pgpubsub-tests -f smoke_test/docker-compose.yml down --volumes

To exercise the supported Python and Django matrix:

.. code-block::

    export DATABASE_URL=postgres://postgres:postgres@127.0.0.1:55432/django_pgpubsub
    docker compose --project-name django-pgpubsub-tox -f smoke_test/docker-compose.yml up --detach --wait
    poetry run tox
    docker compose --project-name django-pgpubsub-tox -f smoke_test/docker-compose.yml down --volumes

The legacy ``docker compose up`` workflow remains available for interactive
listener development with the application container.
