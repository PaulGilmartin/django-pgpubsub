.. _api:

API
===

Below are the core classes and functions of the ``pgpubsub`` module.


Channels
--------

.. autoclass:: pgpubsub.Payload


.. autoclass:: pgpubsub.Channel


.. autoclass:: pgpubsub.TriggerPayload


.. autoclass:: pgpubsub.TriggerChannel


Streaming Listeners
-------------------

.. autoclass:: pgpubsub.StreamingListener
   :members: start, stop, stream


.. autoclass:: pgpubsub.StreamingListenerApplication


Listeners
---------

.. autoclass:: pgpubsub.ListenerFilterProvider


.. autofunction:: pgpubsub.listener


.. autofunction:: pgpubsub.pre_save_listener


.. autofunction:: pgpubsub.post_save_listener


.. autofunction:: pgpubsub.pre_insert_listener


.. autofunction:: pgpubsub.post_insert_listener


.. autofunction:: pgpubsub.pre_update_listener


.. autofunction:: pgpubsub.post_update_listener


.. autofunction:: pgpubsub.pre_delete_listener


.. autofunction:: pgpubsub.post_delete_listener


.. autofunction:: pgpubsub.trigger_listener


.. autofunction:: pgpubsub.set_notification_context


Triggers
--------

These install the Postgres trigger of a ``TriggerChannel`` without registering
a processing listener, for example for a channel which is only streamed.

.. autofunction:: pgpubsub.register_trigger


.. autofunction:: pgpubsub.pre_save_trigger


.. autofunction:: pgpubsub.post_save_trigger


.. autofunction:: pgpubsub.pre_insert_trigger


.. autofunction:: pgpubsub.post_insert_trigger


.. autofunction:: pgpubsub.pre_update_trigger


.. autofunction:: pgpubsub.post_update_trigger


.. autofunction:: pgpubsub.pre_delete_trigger


.. autofunction:: pgpubsub.post_delete_trigger


Notifiers
---------

.. autofunction:: pgpubsub.notify


.. autofunction:: pgpubsub.process_stored_notifications
