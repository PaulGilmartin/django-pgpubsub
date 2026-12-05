from django.urls import path

from pgpubsub.tests.views import author_notifications


urlpatterns = [
    path('events/authors/', author_notifications, name='author-notifications'),
]
