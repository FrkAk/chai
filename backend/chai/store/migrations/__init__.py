"""Map each supported source schema to its changes for the current layout."""

from types import SimpleNamespace

OLDEST_SUPPORTED = 1
# SQLite derives both chat keys from the application ids already on file.
# Neither older schema has a pause for the weekly question.
MIGRATIONS = {version: SimpleNamespace(NEW_TABLES=(), FILLS={}) for version in (1, 2)}
