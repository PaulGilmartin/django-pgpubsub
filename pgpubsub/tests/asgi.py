import os

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'settings')

from django.core.asgi import get_asgi_application

from pgpubsub import StreamingListenerApplication

django_application = get_asgi_application()

from pgpubsub.tests.streaming import streaming_listener

application = StreamingListenerApplication(
    django_application,
    streaming_listener,
)
