"""Map each supported source schema to its changes for the current layout."""

from types import SimpleNamespace

OLDEST_SUPPORTED = 1
# SQLite derives both chat keys from the application ids already on file.
# Schemas 1 and 2 have no weekly pause. Before 4, titles group by date
# and projects begin without a parent. All four predate CV photos.
MIGRATIONS = {
    version: SimpleNamespace(NEW_TABLES=("cv_photos",), FILLS={}) for version in (1, 2, 3, 4)
}
