django-pgpubsub
===============

``django-pgpubsub`` turns Postgres' [LISTEN/NOTIFY](https://www.postgresql.org/docs/current/sql-notify.html)
protocol into two things for a Django application, with no extra infrastructure:

- **Live updates from the database straight to the browser.** Stream
  notifications to open web requests as server-sent events, with no background
  worker, polling or message broker in between.
- **An asynchronous, distributed message processing network.** Run your python
  callbacks in background worker processes, with exactly-once processing and
  recovery, as a lightweight alternative to AMPQ messaging services such as
  [Celery](https://docs.celeryq.dev/en/stable/search.html?q=ampq).

Define a channel once and use it either way, or both at the same time.


Documentation
-------------

https://django-pgpubsub.readthedocs.io/en/latest/


Primary Authors
---------------
* [Paul Gilmartin](https://github.com/PaulGilmartin)
* [Wesley Kendall](https://github.com/wesleykendall)


Highlights
==========

- **Stream Live Updates to the Browser**: an ASGI process holds one database
  connection which ``LISTEN``s for notifications and pushes each one to every
  open browser, for example as server-sent events. There is no background
  worker to run and no polling: a row is inserted and the page updates.
  Adding another browser never opens another database connection.

- **Minimal Operational Infrastructure**: If you're already running a Django application
  on top of a Postgres database, the installation of this library is the sum total
  of the operational work required to implement a framework for a distributed
  message processing framework. No additional frameworks or technologies
  are required.

- **Integration with Postgres Triggers (via django-pgtrigger)**:
  To quote the [official](https://www.postgresql.org/docs/current/sql-notify.html)
  Postgres docs:

  *"When NOTIFY is used to signal the occurrence of changes to a particular table,
  a useful programming technique is to put the NOTIFY in a statement trigger that is triggered
  by table updates.
  In this way, notification happens automatically when the table is changed,
  and the application programmer cannot accidentally forget to do it."*

  By making use of the ``django-pgtrigger``
  [library](https://pypi.org/project/django-pgtrigger/), ``django-pgpubsub``
  offers a Django application layer abstraction of the trigger-notify Postgres
  pattern. This allows developers to easily write python-callbacks which will
  be invoked (asynchronously) whenever a custom ``django-pgtrigger`` is invoked.
  Utilising a Postgres-trigger as the ground-zero for emitting a
  message based on a database table event is far more robust than relying
  on something at the application layer (for example, a ``post_save`` signal,
  which could easily be missed if the ``bulk_create`` method was used).

- **Lightweight Polling**: we make use of the Postgres ``LISTEN/NOTIFY``
  protocol to achieve notification polling without database queries while
  waiting for messages.

- **Two ways to listen**: *streaming listeners* push live notifications to
  open requests, while *processing listeners* run your python callbacks in
  ``listen`` worker processes (the Celery-like mode). Both can consume the same
  channel at the same time. See [Two ways to listen](#two-ways-to-listen).

- **Typed payloads**: every channel declares the type of its payload, so
  ``notify`` calls and listener functions are checked by ``mypy`` and callbacks
  receive validated objects instead of loose keyword arguments.

- **Exactly-once notification processing** (processing listeners): ``django-pgpubsub`` can be configured so
  that notifications are processed exactly once. This is achieved by storing
  a copy of each new notification in the database and mandating that a notification
  processor must obtain a postgres lock on that message before processing it.
  This allows us to have concurrent processes listening to the same message channel
  with the guarantee that no two channels will act on the same notification. Moreover,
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

Quick start
===========

Supported versions
------------------

``django-pgpubsub`` 2.0.0 supports:

- Python 3.10 through 3.14.
- Django 4.2, 5.2, 6.0, and 6.1, subject to Django's Python compatibility.
- Psycopg 3.3.9 or later; Psycopg 2 is not supported.
- django-pgtrigger 4.17.0 or later.
- PostgreSQL 16 is covered by the project's automated tests.

The tested combinations are:

- Django 4.2 and 5.2 on Python 3.10 through 3.13.
- Django 6.0 on Python 3.12 through 3.14.
- Django 6.1 on Python 3.14.

Version 2.0 reads notifications directly from Psycopg 3's connection socket.
Polling no longer executes the dummy ``SELECT 1`` query used by version 1.3.1's
Psycopg 3 integration.

Prerequisites
-------------

Before using this library, install a supported Python and Django combination
and connect Django to PostgreSQL using Psycopg 3.


Installing
----------

    pip install "django-pgpubsub==2.0.0"

``django-pgpubsub`` ships with a ``Notification`` model. This table must
be added to the app's database via the usual django ``migrate`` command.
We should also add `pgpubsub` and `pgtrigger` into `INSTALLED_APPS`.
Additionally, if we wish to run the `pgpubsub` tests, we need to add
`pgpubsub.tests` into `INSTALLED_APPS` too.

Upgrading from 1.3.1 to 2.0.0
-----------------------------

Version 2.0.0 is a major release with breaking changes: new minimum Python,
Django and Psycopg versions, and typed channel payloads. See
[Installation](https://django-pgpubsub.readthedocs.io/en/latest/installation.html#upgrading-from-1-3-1)
and [Upgrading to Typed Payloads](https://django-pgpubsub.readthedocs.io/en/latest/typed_payloads_upgrade.html)
before upgrading.

Two ways to listen
------------------

Channels are how ``pgpubsub`` sends notifications. There are two ways to
consume them, and the same channel can be used with either, or both:

|                | Streaming listener                           | Processing listener                                |
|----------------|----------------------------------------------|----------------------------------------------------|
| **Use it to**  | show live updates to people looking right now | do work: update data, send an email                |
| **Runs in**    | your ASGI processes, no worker needed        | ``./manage.py listen`` worker processes            |
| **Delivery**   | every open request gets every notification   | handled once (with ``lock_notifications``)         |
| **If missed**  | lost: streaming is live only                 | can be stored and replayed with ``--recover``      |
| **Connections**| one per ASGI process, however many browsers  | one per worker process                             |

Let's look at each in turn, using the same ``Author`` channel. The first example
streams every new ``Author`` to the browser. The second creates a ``Post`` for
each new ``Author`` in a background worker.

Streaming live updates to the browser
-------------------------------------

Suppose we want a page which shows new ``Author`` rows the moment they're
inserted. For this example, our notifying event will come from a postgres
trigger, but this is not a requirement. With a *streaming listener*, our ASGI
server keeps a single database connection ``LISTEN``ing to the channel and
pushes each notification to every browser that has the page open. No background
worker is involved.

**Define a Channel**

Channels are the medium through which we send notifications. We define ours
in our app's ``channels.py`` file by subclassing ``TriggerChannel`` for our model:

```python
from pgpubsub.channel import TriggerChannel
from pgpubsub.tests.models import Author


class AuthorTriggerChannel(TriggerChannel[Author]):
    model = Author
```

**Define a Streaming Listener and Start it with the ASGI Server**

We create one ``StreamingListener`` and wrap our ASGI application with
``StreamingListenerApplication``, which starts the listener when the server
starts and stops it when the server shuts down:

```python
# streaming.py
from pgpubsub import StreamingListener
from pgpubsub.tests.channels import AuthorTriggerChannel

streaming_listener = StreamingListener(channels=[AuthorTriggerChannel])
```

```python
# asgi.py
from django.core.asgi import get_asgi_application

from pgpubsub import StreamingListenerApplication
from streaming import streaming_listener

application = StreamingListenerApplication(
    get_asgi_application(),
    streaming_listener,
)
```

**Stream from a View**

A view subscribes with ``stream()``. When we stream a single channel, the
payload is fully typed, so ``payload.new`` is an ``Author``:

```python
import json
from collections.abc import AsyncIterator

from django.http import HttpRequest, StreamingHttpResponse

from pgpubsub.tests.channels import AuthorTriggerChannel
from streaming import streaming_listener


async def author_notifications(request: HttpRequest) -> StreamingHttpResponse:
    async def events() -> AsyncIterator[str]:
        async with streaming_listener.stream(AuthorTriggerChannel) as notifications:
            async for notification in notifications:
                payload = notification.payload
                data = {'id': payload.new.pk, 'name': payload.new.name} if payload.new else None
                yield f'event: author\ndata: {json.dumps(data)}\n\n'

    return StreamingHttpResponse(
        events(),
        content_type='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
    )
```

Route it in ``urls.py`` as ``path('events/authors/', author_notifications)``, and in the browser:

```javascript
const events = new EventSource('/events/authors/');
events.addEventListener('author', (event) => console.log(JSON.parse(event.data)));
```

Run the ASGI application with any ASGI server (for example
``uvicorn asgi:application``) and now whenever an ``Author`` is inserted into
our database, every open page receives it straight away.

**Note that since ``AuthorTriggerChannel`` is a trigger-based channel, the trigger
which sends the notification is installed by declaring a trigger listener on it
(see the next section) followed by a ``migrate`` command. Streaming never runs
that listener: only a ``listen`` worker does. So an app which only streams can
declare a listener which does nothing.**

A few things to be aware of:

- Streaming is **live only**: a notification sent while nobody is listening
  isn't replayed. Use a processing listener for work which must happen.
- Each request has its own bounded queue, so one slow browser is disconnected
  rather than slowing down the rest.
- ``pgpubsub`` doesn't know who may see a notification, so the view must
  check permissions itself.

See [the streaming docs](https://django-pgpubsub.readthedocs.io/en/latest/streaming.html)
for slow clients, reconnecting and process topology.

Processing notifications in the background
------------------------------------------

Now let's use ``pgpubsub`` to asynchronously create a ``Post`` row whenever an
``Author`` row is inserted into the database, using the same
``AuthorTriggerChannel`` as above. A more detailed version of this example, and
an example which does not use a postgres trigger, can be found in the
[documentation](https://django-pgpubsub.readthedocs.io/en/latest/example_app.html).

**Define a Listener**

A processing *listener* is the function which processes notifications sent through a channel.
We define our listener in our app's ``listeners.py`` file as follows:

```python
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
```

A trigger listener receives a single ``TriggerPayload`` with the ``old`` and
``new`` model instances (either may be ``None``, depending on the event) and
the optional ``context``.

**Note that since ``AuthorTriggerChannel`` is a trigger-based channel, we need
to perform a ``migrate`` command after first defining the above listener
so as to install the underlying trigger in the database.**

Finally, we must also ensure  that this listeners.py module is imported into the app's config
class. In this example, our app is calls "tests":

```python
# tests/apps.py
from django.apps import AppConfig


class TestsConfig(AppConfig):
    name = 'tests'

    def ready(self):
        import pgpubsub.tests.listeners
```


**Start Listening**

To have our listener function listen for notifications on the ``AuthorTriggerChannel``,
we use the ``listen`` management command:


    ./manage.py listen


Now whenever an ``Author`` is inserted into our database, our listener process creates
a ``Post`` object referencing that ``Author``:

https://user-images.githubusercontent.com/18212082/165683416-b5cbeca1-ea94-4cd4-a5a1-81751e1b0feb.mov


More documentation
------------------

The full documentation covers
[choosing between processing and streaming listeners](https://django-pgpubsub.readthedocs.io/en/latest/listener_modes.html),
[streaming to open requests](https://django-pgpubsub.readthedocs.io/en/latest/streaming.html),
[regular channels](https://django-pgpubsub.readthedocs.io/en/latest/channels.html)
and [upgrading to typed payloads](https://django-pgpubsub.readthedocs.io/en/latest/typed_payloads_upgrade.html).

Testing
=======

This repository includes a Docker-backed smoke test that exercises the trigger
notification path end to end against PostgreSQL, through both a processing
listener and a streaming listener.

```shell
./smoke_test/run.sh
```

The ``smoke_test`` directory contains:

- ``docker-compose.yml``: a disposable PostgreSQL 16 service.
- ``run.sh``: starts PostgreSQL, waits until it is healthy, runs migrations,
  executes the smoke test, and tears the database down.
- ``smoke_test.py``: creates an ``Author``, lets the Postgres trigger notify
  ``AuthorTriggerChannel``, processes the notification, and asserts that the
  welcome ``Post`` is created. It then checks that a streaming listener
  receives a new ``Author`` notification.

For the full unit suite against a local PostgreSQL database:

```shell
export DATABASE_URL=postgres://postgres:postgres@127.0.0.1:55432/django_pgpubsub
docker compose --project-name django-pgpubsub-tests -f smoke_test/docker-compose.yml up --detach --wait
poetry run pytest
docker compose --project-name django-pgpubsub-tests -f smoke_test/docker-compose.yml down --volumes
```

To exercise the supported Python and Django matrix:

```shell
export DATABASE_URL=postgres://postgres:postgres@127.0.0.1:55432/django_pgpubsub
docker compose --project-name django-pgpubsub-tox -f smoke_test/docker-compose.yml up --detach --wait
poetry run tox
docker compose --project-name django-pgpubsub-tox -f smoke_test/docker-compose.yml down --volumes
```

Live Demos
==========

`bulk_create` over several processes
------------------------------------

In the below example we show how `pgpubsub` handles a bulk creation
of ``Author`` objects when several processes are listening to the
``AuthorTriggerChannel`` channel. For the sake of the below demonstration,
we added a `time.sleep(3)` statement into the `create_first_post_for_author`
listener function. Note how only one processes is able to process any given
notification:

https://user-images.githubusercontent.com/18212082/165823588-df91e84a-47f2-4220-8999-8556665e3de3.mov
