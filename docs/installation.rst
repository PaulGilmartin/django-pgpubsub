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

Version 2.0.0 contains the following breaking support changes:

* Python 3.7 through 3.9 are no longer supported.
* Django versions before 4.2 are no longer supported.
* Psycopg 2 support has been removed.
* ``PGPUBSUB_USE_PSYCOPG_V3`` has been removed.
* django-pgtrigger 4.17.0 or later is required.
* Channels use typed payloads: see :doc:`typed_payloads_upgrade`.

Upgrade with::

    pip uninstall psycopg2 psycopg2-binary
    pip install --upgrade "django-pgpubsub==2.0.0" "psycopg[binary]>=3.3.9"
    python manage.py migrate

Applications already using Psycopg 3 on a supported Python and Django
combination do not need changes for the dependency upgrade itself. Remove
``PGPUBSUB_USE_PSYCOPG_V3`` from deployment configuration before restarting
listener processes.

Version 2.0.0 also introduces typed channel payloads, which **do** require
code changes to channels, ``notify`` calls and listener functions. See
:doc:`typed_payloads_upgrade` and upgrade everything in one deployment.
