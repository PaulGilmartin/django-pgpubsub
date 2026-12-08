.. _listener_modes:

Choosing a Listener Mode
========================

Define channels once. Then process their notifications in background worker
processes, stream them to the web requests which are open right now, or do
both. ``pgpubsub`` has two ways of consuming a channel, and it helps to be
clear about which one we mean whenever we say "listener".

*Processing listeners* are the functions we decorate with ``@listener`` (or
one of the trigger decorators such as ``post_insert_listener``). They are run
by ``./manage.py listen`` worker processes. This is the Celery-like mode and
the one the rest of this guide describes first: ``lock_notifications``,
stored ``Notification`` rows, recovery and competing workers all belong here.

*Streaming listeners* are ``StreamingListener`` objects which live inside an
ASGI process. They do not run our listener functions. They hand live
notifications to open requests, which is what we want for server-sent events.
See :ref:`streaming`.

At a glance
-----------

.. list-table::
   :header-rows: 1
   :widths: 24 38 38

   * -
     - Processing listener
     - Streaming listener
   * - Consumer
     - A registered ``@listener`` function
     - An open request, via ``stream()``
   * - Runs in
     - ``manage.py listen`` worker processes
     - Each ASGI worker process
   * - Delivery
     - Each notification handled once per channel, if ``lock_notifications``
       is enabled; otherwise every listening worker handles it
     - Every open request receives every matching notification
   * - Stored rows, locking and recovery
     - Yes, with ``lock_notifications = True``
     - Never. Stored rows are not read, locked or deleted
   * - Missed notifications
     - Can be replayed with ``--recover`` (if stored)
     - Lost. Streaming is live only
   * - PostgreSQL connections
     - One per worker process
     - One per ASGI process, however many requests
   * - Typical use
     - Update a cache, create a ``Post``, send an email
     - Show new ``Author`` rows on a live page

Which one do we need?
---------------------

* If the work must happen, and happen **once** (updating data, calling another
  service), use a processing listener.
* If we want to **show** what is happening to people who are looking right now,
  use a streaming listener. Nothing is lost if nobody is looking.
* If we want both, use both. They can consume the same channel at the same
  time without affecting each other: the processing listener does the work
  and the streaming listener tells the browser about it.
