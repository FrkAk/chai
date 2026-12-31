"""Map each supported source schema to its changes for the current layout."""

from types import SimpleNamespace

OLDEST_SUPPORTED = 1
# SQLite derives both chat keys from the application ids already on file.
MIGRATIONS = {1: SimpleNamespace(NEW_TABLES=(), FILLS={})}
