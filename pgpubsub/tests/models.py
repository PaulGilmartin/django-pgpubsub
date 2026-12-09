from __future__ import annotations

import datetime

from django.contrib.auth.models import User
from typing import Any

from django.db import models

from pgpubsub.notify import notify


class Media(models.Model):
    key = models.AutoField(primary_key=True)
    name = models.TextField()
    content_type = models.TextField(null=True)
    size = models.BigIntegerField(null=True)
    store_id = models.TextField(null=True)


class Author(models.Model):
    user = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True)
    name = models.TextField()
    age = models.IntegerField(null=True)
    active = models.BooleanField(default=True)
    profile_picture = models.ForeignKey(
        Media,
        null=True,
        on_delete=models.PROTECT,
        db_column='picture',
    )
    alternative_name = models.TextField(db_column='other', null=True)


class Post(models.Model):
    content = models.TextField()
    date = models.DateTimeField()
    author = models.ForeignKey(
        Author, null=True, on_delete=models.SET_NULL, related_name='entries'
    )
    files: models.ManyToManyField[Media, Any] = models.ManyToManyField('Media')
    rating = models.DecimalField(null=True, decimal_places=20, max_digits=40)

    @classmethod
    def fetch(cls, post_id):
        # Imported here because the channels module imports these models.
        from pgpubsub.tests.channels import PostReads, PostReadsPayload

        post = cls.objects.get(pk=post_id)
        notify(
            PostReads,
            PostReadsPayload(model_id=post_id, date=datetime.date.today()),
        )
        return post


class Tag(models.Model):
    # Only consumed by a streaming listener: its channel has a trigger but no
    # processing listener.
    name = models.TextField()


class Parent(models.Model):
    key = models.AutoField(primary_key=True, editable=False)


class Child(Parent):
    pass


class AbstractParent(models.Model):
    key = models.AutoField(primary_key=True, editable=False)

    class Meta:
        abstract = True


class ChildOfAbstract(AbstractParent):
    pass
