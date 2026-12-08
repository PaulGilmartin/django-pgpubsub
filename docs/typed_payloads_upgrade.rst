.. _typed_payloads_upgrade:

Upgrading to Typed Payloads
===========================

Channels and listeners now use typed payloads. This is a breaking change to
the Python API, but not to the data: channel module and class names, the JSON
sent through ``pg_notify`` and stored ``Notification`` rows are unchanged.


Regular Channels
----------------

Fields move from the channel dataclass into a ``Payload`` subclass, ``notify``
takes a payload instance and listeners receive it as their single argument.

.. code-block:: python

    # Before
    @dataclass
    class PostReads(Channel):
        model_id: int
        date: datetime.date

    notify(PostReads, model_id=1, date=datetime.date.today())

    @listener(PostReads)
    def update_cache(model_id: int, date: datetime.date): ...

    # After
    class PostReadsPayload(Payload):
        model_id: int
        date: datetime.date

    class PostReads(Channel[PostReadsPayload]):
        payload_type = PostReadsPayload

    notify(PostReads, PostReadsPayload(model_id=1, date=datetime.date.today()))

    @listener(PostReads)
    def update_cache(payload: PostReadsPayload) -> None: ...


Trigger Channels
----------------

Drop ``@dataclass``, parametrise ``TriggerChannel`` with the model and take one
``TriggerPayload`` instead of the ``old``, ``new`` and ``context`` arguments.

.. code-block:: python

    # Before
    @dataclass
    class AuthorTriggerChannel(TriggerChannel):
        model = Author

    @pgpubsub.post_insert_listener(AuthorTriggerChannel)
    def create_first_post(old: Author, new: Author): ...

    # After
    class AuthorTriggerChannel(TriggerChannel[Author]):
        model = Author

    @pgpubsub.post_insert_listener(AuthorTriggerChannel)
    def create_first_post(payload: TriggerPayload[Author]) -> None: ...

``payload.old`` and ``payload.new`` are ``None`` when the event has no such row
(``old`` on insert, ``new`` on delete). ``payload.context`` replaces the
``context`` listener argument.


Deploying
---------

Listener callbacks that still take keyword arguments do not work with the new
library, so upgrade publishers, listeners and callbacks together and restart
all ``listen`` processes in the same deployment.

Because the JSON format is unchanged, notifications already stored in the
``Notification`` table, or in flight during the restart, are processed by the
new code. This includes ``--recover`` and
``pgpubsub.process_stored_notifications``. Trigger channels need no migration
beyond the usual ``migrate``.


Type Checking
-------------

The library is annotated and checked with strict ``mypy``. ``mypy`` on your own
code flags a ``notify()`` call whose payload does not match the channel, and a
listener whose parameter does not match the channel's payload type.
