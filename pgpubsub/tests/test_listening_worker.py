from unittest.mock import MagicMock, patch

from pgpubsub.listening.worker import listen_to_channels
from pgpubsub.tests.channels import PostReads


def test_listen_to_channels_uses_supplied_psycopg_connection():
    db_connection = MagicMock()

    with patch('pgpubsub.listening.worker.NotificationReceiver') as receiver_cls:
        receiver = listen_to_channels([PostReads], db_connection=db_connection)

    db_connection.transaction.assert_called_once_with()
    db_connection.cursor.assert_called_once_with()
    cursor = db_connection.cursor.return_value.__enter__.return_value
    cursor.execute.assert_called_once_with(
        f'LISTEN {PostReads.listen_safe_name()};'
    )
    receiver_cls.assert_called_once_with(db_connection)
    assert receiver is receiver_cls.return_value
