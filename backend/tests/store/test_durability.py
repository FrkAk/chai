"""Every connection syncs on each commit, whatever the SQLite build defaults to."""

import sqlite3

from chai.store import db
from chai.store.db import Database


def test_connections_sync_on_every_commit_even_when_the_build_default_is_weaker(
    tmp_path, monkeypatch
):
    connect = sqlite3.connect

    def weaker_default(*args, **kwargs):
        conn = connect(*args, **kwargs)
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    monkeypatch.setattr(db.sqlite3, "connect", weaker_default)
    with Database(tmp_path / "durable.sqlite").connect() as conn:
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2  # FULL
