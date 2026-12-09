# Changelog

## 2.0.0

### Breaking changes

- Require Python 3.10 or later and Django 4.2 or later.
- Require Psycopg 3.3.9 or later; Psycopg 2 is no longer supported.
- Remove the `PGPUBSUB_USE_PSYCOPG_V3` environment variable.
- Require django-pgtrigger 4.17.0 or later.
- Channels and listeners use typed payloads. Regular channels declare a
  `Payload` subclass (`Channel[MyPayload]`), `notify()` takes a payload
  instance, and listener callbacks receive a single payload object. Trigger
  channels are `TriggerChannel[Model]` and their listeners receive a
  `TriggerPayload[Model]` instead of `old`/`new`/`context` arguments. The JSON
  format and stored notifications are unchanged; see "Upgrading to Typed
  Payloads" in the documentation.

### Improvements

- Add `StreamingListener` and `StreamingListenerApplication` for streaming
  live notifications from ASGI processes to open requests, for example as
  server-sent events. A single-channel `stream(Channel)` yields typed payloads.
  See "Streaming Listeners" in the documentation.
- Add `post_insert_trigger` and the other `*_trigger` functions, and
  `register_trigger`, to install a trigger channel's Postgres trigger without
  declaring a processing listener, so a channel which is only streamed needs no
  `listen` worker or placeholder listener function. Channels with no processing
  listener can be passed to `StreamingListener`, whose `channels` argument is
  now required.
- Add type annotations, checked with strict `mypy`.
- Consume PostgreSQL notifications directly from Psycopg 3 protocol input.
  Listener polling no longer executes a dummy `SELECT 1` query.
- Test supported Python and Django combinations against PostgreSQL 16.
- Add a Docker-backed trigger smoke test under ``smoke_test/`` for local verification.
