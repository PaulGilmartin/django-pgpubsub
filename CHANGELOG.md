# Changelog

## 2.0.0

### Breaking changes

- Require Python 3.10 or later and Django 4.2 or later.
- Require Psycopg 3.3.9 or later; Psycopg 2 is no longer supported.
- Remove the `PGPUBSUB_USE_PSYCOPG_V3` environment variable.
- Require django-pgtrigger 4.17.0 or later.

### Improvements

- Consume PostgreSQL notifications directly from Psycopg 3 protocol input.
  Listener polling no longer executes a dummy `SELECT 1` query.
- Test supported Python and Django combinations against PostgreSQL 16.
- Add a Docker-backed trigger smoke test under ``smoke_test/`` for local verification.
