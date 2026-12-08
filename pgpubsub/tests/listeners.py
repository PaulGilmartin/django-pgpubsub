from __future__ import annotations

import datetime
from collections import defaultdict
from django.db.transaction import atomic

import pgpubsub
from pgpubsub.channel import TriggerPayload
from pgpubsub.tests.channels import (
    AuthorTriggerChannel,
    ChildOfAbstractTriggerChannel,
    ChildTriggerChannel,
    MediaTriggerChannel,
    PostReads,
    PostTriggerChannel,
    ReadsPayload,
)
from pgpubsub.tests.models import Author, Child, ChildOfAbstract, Media, Post

post_reads_per_date_cache: defaultdict[datetime.date | None, dict[int, int]] = (
    defaultdict(dict))
author_reads_cache: dict[int, int] = {}


@pgpubsub.listener(PostReads)
def update_post_reads_per_date_cache(payload: ReadsPayload) -> None:
    print(f'Processing update_post_reads_per_date with '
          f'args {payload.model_id}, {payload.date}')
    print(f'Cache before: {post_reads_per_date_cache}')
    current_count = post_reads_per_date_cache[payload.date].get(
        payload.model_id, 0)
    post_reads_per_date_cache[payload.date][payload.model_id] = (
        current_count + 1)
    print(f'Cache after: {post_reads_per_date_cache}')


@pgpubsub.listener(PostReads)
def notify_post_owner(payload: ReadsPayload) -> None:
    post = Post.objects.get(pk=payload.model_id)
    print(f'Notifying owner of {payload.model_type} {post}')
    print('Someone is reading your post!')


@atomic
@pgpubsub.post_insert_listener(AuthorTriggerChannel)
def create_first_post_for_author(payload: TriggerPayload[Author]) -> None:
    assert payload.new is not None
    print(f'Creating first post for {payload.new.name}')
    content = 'Welcome! This is your first post'
    if payload.context and 'content' in payload.context:
        content = payload.context['content']
    Post.objects.create(
        author_id=payload.new.pk,
        content=content,
        date=datetime.date.today(),
    )


@pgpubsub.post_insert_listener(AuthorTriggerChannel)
def another_author_trigger(payload: TriggerPayload[Author]) -> None:
    print(f'Another author trigger')


@pgpubsub.post_delete_listener(PostTriggerChannel)
def email_author(payload: TriggerPayload[Post]) -> None:
    assert payload.old is not None
    assert payload.old.author_id is not None
    author = Author.objects.get(pk=payload.old.author_id)
    print(f'Emailing {author.name} to inform then post '
          f'{payload.old.pk} has been deleted.')
    email(author)


def email(author: Author) -> None:
    pass


@pgpubsub.post_save_listener(MediaTriggerChannel)
def scan_media(payload: TriggerPayload[Media]) -> None:
    if not payload.old:
        print(f'Perform virus scan on the new media {payload.new}.')
    else:
        print(f'Media updated; scan {payload.new} all over again.')


@pgpubsub.post_save_listener(ChildTriggerChannel)
def post_child_save(payload: TriggerPayload[Child]) -> None:
    print(f'New child created {payload.new}.')


@pgpubsub.post_save_listener(ChildOfAbstractTriggerChannel)
def post_child_of_abstract_save(payload: TriggerPayload[ChildOfAbstract]) -> None:
    print(f'New child of abstract parent created {payload.new}.')
