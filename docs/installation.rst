Installation
============

Supported versions
------------------

``django-pgpubsub`` 2.0.0 supports Python 3.10 through 3.14, Psycopg 3.3.9
or later, django-pgtrigger 4.17.0 or later, and these Django/Python
combinations:

* Django 4.2 and 5.2 on Python 3.10 through 3.13.
* Django 6.0 on Python 3.12 through 3.14.
* Django 6.1 on Python 3.14.

PostgreSQL 16 is covered by the project's automated tests.

Install django-pgpubsub with::

    pip3 install "django-pgpubsub==2.0.0"

After this, add ``pgpubsub`` to the ``INSTALLED_APPS``
setting of your Django project.

``django-pgpubsub`` ships with a ``Notification`` model. This table must
be added to the app's database via the usual django ``migrate`` command.
We should also add ``pgpubsub`` and ``pgtrigger`` into ``INSTALLED_APPS``.
If we wish to run the ``pgpubsub`` tests, we need to add
``pgpubsub.tests`` into ``INSTALLED_APPS`` too.

Streaming listeners (see :ref:`streaming`) run inside an ASGI server, such as
``uvicorn``, so they need an ASGI deployment of our Django project. Processing
listeners have no such requirement.

Psycopg 3
---------

Version 2.0.0 requires Psycopg 3.3.9 or later. Psycopg 2 is not supported.
Psycopg 3 is installed by the package with its binary extra.

The listener consumes pending protocol input directly from Psycopg's
connection socket. Unlike the Psycopg 3 implementation in version 1.3.1,
polling does not execute a dummy ``SELECT 1`` query and does not create a
database transaction merely to receive notifications.

Upgrading from 1.3.1
--------------------

Version 2.0.0 contains breaking changes. See :doc:`upgrading` for what changed
and what to do about each change.
