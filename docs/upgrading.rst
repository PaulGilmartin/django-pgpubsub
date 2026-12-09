.. _upgrading:

Migrating to 2.0.0
==================

Version 2.0.0 is a major release. This page lists every breaking change from
1.3.1 and what to do about each one. If we already use Psycopg 3 on a supported
Python and Django, only the typed payloads (step 3) need code changes.

1. Check the supported versions
-------------------------------

* Python 3.7 through 3.9 are no longer supported: we need Python 3.10 or later.
* Django versions before 4.2 are no longer supported.
* django-pgtrigger 4.17.0 or later is required.

See :doc:`installation` for the tested combinations of Python and Django.

2. Move to Psycopg 3
--------------------

Psycopg 2 support has been removed, and Psycopg 3.3.9 or later is required.
The ``PGPUBSUB_USE_PSYCOPG_V3`` environment variable has also been removed, so
we should delete it from our deployment configuration before restarting any
``listen`` processes.

.. code-block::

    pip uninstall psycopg2 psycopg2-binary
    pip install --upgrade "django-pgpubsub==2.0.0" "psycopg[binary]>=3.3.9"
    python manage.py migrate

Note that we need no other changes for the dependency upgrade itself if we
already use Psycopg 3. Listener polling now reads pending notifications
directly from Psycopg 3 instead of executing a dummy ``SELECT 1`` query, which
needs no action from us.

3. Use typed payloads
---------------------

Every channel now declares the type of its payload. This changes our code, but
not our data: the JSON sent through ``pg_notify`` and the stored
``Notification`` rows are unchanged. We need to:

* Move the fields of each regular channel into a ``Payload`` subclass, and
  declare it with ``Channel[MyPayload]``.
* Pass a payload instance to ``notify`` instead of keyword arguments.
* Change each listener function so that it takes a single payload argument.
* Drop ``@dataclass`` from trigger channels and parametrise them with the model
  (``TriggerChannel[Author]``). Their listeners receive one
  ``TriggerPayload[Author]`` instead of ``old``, ``new`` and ``context``
  arguments.

:doc:`typed_payloads_upgrade` has before and after code for each of these.

4. Update imports of internals
------------------------------

If we imported anything from the listening internals, note that they have moved
into the ``pgpubsub.listening`` package. ``pgpubsub.listen`` still re-exports
the same names, but the internal ``pgpubsub.compatibility`` module has been
removed. The public API (``pgpubsub.listener``, ``pgpubsub.notify`` and so on)
is unchanged apart from the payload changes above.

5. Deploy everything together
-----------------------------

Callbacks which still take keyword arguments do not work with the new library.
So we should upgrade publishers, listeners and callbacks in one deployment, and
restart all ``listen`` processes. Notifications which are stored or in flight
during the restart are processed by the new code, including with ``--recover``.
See :ref:`typed_payloads_upgrade` for the details.

New in 2.0.0
------------

Nothing here is required, but we may want to use:

* :doc:`streaming` to push live notifications to open browser requests, with no
  worker.
* ``post_insert_trigger`` and the other ``*_trigger`` functions, to install a
  channel's trigger without declaring a listener.
* Type checking: the library is annotated, and ``mypy`` checks our ``notify``
  calls and listener functions against the channel's payload.
