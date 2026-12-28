---
paths:
  - "backend/chai/store/**"
  - "backend/tests/store/**"
---

# The database

A workspace is one SQLite file, opened with Python's own `sqlite3`: no extension and no
second database, so that a person can copy, back up and move it.

## Reading and writing

- Open connections with `Database.connect()`, write inside `Database.transaction()`. Keep a
  transaction short and make no network call in it: other writers wait for it.
- A rule that must hold whatever code runs is also in `schema.sql`, as a `CHECK` or a unique
  index.
- A query of a list or a deletion uses an index. Add it to `test_query_indexes.py`.
- Never write text of an ad, a CV or a note into the change log.
- Never copy the file of a workspace in use by itself: SQLite keeps the newest changes beside it
  for a while. Use `Database.backup()`, or `write_verified_copy` for a kept backup.
- One server uses a workspace folder at a time. `locked_workspace` refuses a second one.

## Changing the layout

- `schema.sql` is the whole layout. A new workspace is made from it, and an upgrade copies
  the data into a file made from it, so both end up the same.
- `application_id` in `schema.sql` never changes. chai knows its own files by it.
- While a layout has not been released, change `schema.sql` in place, and the migration that
  leads to it if there is one.
- Once a layout is released, every change to a table raises the schema number: `PRAGMA
  user_version` in `schema.sql` and `SCHEMA_VERSION` together. Even a changed comment inside
  a table counts, because a restore compares the text of the tables.
- A migration uses only the standard library, so that later changes to chai cannot change
  what an old upgrade does. It keeps the original file.
- Test the upgrade and the restore of an older backup with invented data, and say in the
  pull request what the change means for both.

Checked by `test_migration_policy.py`, `test_upgrade.py` and `test_backups.py`.

## Stops and restores

What chai has confirmed as saved survives a crash and a power loss, so do not weaken the
settings in `Database.connect()` (`test_durability.py`). After a restore, earlier sign-ins,
tokens and permissions are gone, and nothing contacts a job site until the owner says so
(`test_backups.py`, `test_continuity.py`, `test_access.py`).
