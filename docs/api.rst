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


Notifiers
---------

.. autofunction:: pgpubsub.notify


.. autofunction:: pgpubsub.process_stored_notifications
