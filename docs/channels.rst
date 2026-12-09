Channels
========

Channels are the medium through which messages are sent.
A channel declares the type of the notification payload it carries.
A channel must subclass one of the ``pgpubsub.channel.Channel`` or
``pgpubsub.channel.TriggerChannel`` classes, where the latter should be used when a
postgres-trigger is used as the notifying event and the former when it is not.
Channels must be declared in your app's ``channels.py`` file.


The ``Channel`` class
---------------------

For our first example, the data required to update the aforementioned post-reads-per-day cache
is a date and a ``Post`` id. We declare this payload as a subclass of
``pgpubsub.channel.Payload`` (a frozen `Pydantic <https://docs.pydantic.dev/>`__
model), and bind it to a channel by parametrising ``Channel`` with the payload
class and setting ``payload_type``. Since we do not use a trigger here, our
channel should inherit from ``pgpubsub.channel.Channel``:

.. code-block:: python

    # channels.py
    import datetime

    from pgpubsub.channel import Channel, Payload


    class PostReadsPayload(Payload):
        model_id: int
        date: datetime.date


    class PostReads(Channel[PostReadsPayload]):
        payload_type = PostReadsPayload


Payload fields can use any type Pydantic can serialize to JSON, for example
python primitives, ``datetime.date`` objects and lists, tuples or dicts of
those. A ``notify`` call whose payload is not an instance of the channel's
``payload_type`` is rejected by type checkers and raises ``TypeError`` at
runtime.


The ``TriggerChannel`` class
----------------------------

In our second example we wish to have a channel through which
notifications sent whenever a postgres-trigger is invoked by the creation
of an ``Author`` object. To achieve this, we define our channel like so (
also in our apps ``channels.py`` module):

.. code-block:: python

    from pgpubsub.channel import TriggerChannel
    from pgpubsub.tests.models import Author


    class AuthorTriggerChannel(TriggerChannel[Author]):
        model = Author


Note that the key difference between this and the previous example is that
this channel inherits from ``TriggerChannel``, parametrised with the model, and
that we do not declare a payload. The payload of every trigger-based
notification is a ``pgpubsub.channel.TriggerPayload`` whose ``old`` and ``new``
fields are bound to the channel's model:

.. code-block:: python

    class TriggerPayload(Payload, Generic[ModelType]):
        old: ModelType | None
        new: ModelType | None
        context: dict | None = None


Here the ``old`` and ``new`` fields are the (unsaved) versions of what the
trigger invoking instance looked like before and after the trigger was invoked.
These objects are built by passing in the trigger notification payload through
Django's model `deserializers <https://docs.djangoproject.com/en/4.1/topics/serialization/>`__.

In this example, ``old`` would refer to the state of our ``Author`` object
pre-creation (and would hence be ``None``) and ``new`` would refer to a copy of
the newly created ``Author`` instance. This payload is inspired by the ``OLD``
and ``NEW`` values available in the postgres ``CREATE TRIGGER`` statement
(https://www.postgresql.org/docs/9.1/sql-createtrigger.html). The only custom
logic we need to define on a trigger channel is the ``model`` class-level
attribute.


Installing the trigger
----------------------

A ``TriggerChannel`` only describes the notifications. The Postgres trigger
which sends them is installed when we declare it, either directly under the
channel (when the channel is only streamed, or has no listener of its own yet):

.. code-block:: python

    import pgpubsub

    pgpubsub.post_insert_trigger(AuthorTriggerChannel)

or implicitly by declaring a processing listener, since the ``post_insert_listener``
decorator (see :doc:`listeners`) installs the same trigger. We need to run
``makemigrations`` and ``migrate`` after either, and the module which declares
it must be imported in the app's ``AppConfig.ready()``. See :ref:`streaming`
for a channel which is only streamed.


Model Migrations
----------------------------

Note that the payload captures the snapshot of the ``Author`` instance for some
time. Later it will be deserialized (see more about this below in the
Listeners section). It may happen that by that time the ``Author`` model is
migrated in django and this requires careful handling to make sure the payload
can still be deserialized and processed. Special handling is required when the
migration is backward incompatible like making existing field mandatory.

Let's look to the example how to do that and what tooling ``pgpubsub`` provides
to facilitate that. Let's say we want to add a new mandatory text field
``email`` to ``Author``.

This is done in three steps (releases):

1. New optional field is added. Application is modified so that new records
   always get a value in ``email`` field.
2. Values are populated in the existing records.
3. The field is made mandatory.

Note that before release 2 is deployed and the migration that populates the
field is applied modifications to some ``Author`` entities would produce
payloads that do not have value in the ``email`` field.

When release 3 is deployed the application may assume that every ``Author`` has
``email``. The problem is that the notifications produced before release 2 is
deployed may be still not processed (for example the listener process was not
run or there was an issue with the processing of some specific notification and
it was skipped). In order to safely deploy release 3 the deployer needs to know
if there are any notifications that were created before django migrations of
the release 2 were applied.

To facilitate this ``Notification`` entity stores ``db_version`` field which
contains the latest migration identifier for the django app the ``Author`` is
defined in. The deployer may check if there are any notifications with the old
``db_version`` before deploying version that potentially breaks backward
compatibility in terms of the data structure.

In this case deployer should check that there are no ``Notification`` entities
with ``db_version`` before the version that was assigned to the migrations in
release 2.
