class NotificationReceiver:
    def __init__(self, conn):
        self.connection = conn
        self.notifies = []
        self.connection.add_notify_handler(self._notify_handler)

    def _notify_handler(self, notification):
        self.notifies.append(notification)

    def poll(self):
        """Dispatch pending notifications from the socket without executing a query."""
        self.connection.pgconn.consume_input()

    def stop(self):
        self.connection.remove_notify_handler(self._notify_handler)
