"""A profile has one conversation alongside the applications' conversations."""

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from chai.errors import DomainError
from chai.store import chats
from chai.store.operations import restore_database
from chai.store.snapshots import export_records


def test_each_chat_has_its_own_numbers_and_one_writer(workspace):
    """A missing application identifies the profile, even for constraints and cascades."""
    job = workspace.ingest_job({"title": "Dispatcher", "posting": "Plan routes."})
    key = workspace.set_triage(job["id"], "shortlisted", job["version"])["application"]["id"]
    db = workspace.db
    insert = """INSERT INTO chat_messages
        (id,application_id,number,by,text,as_sent,created_at,state,provider,model)
        VALUES(?,?,?,'chai','Draft','','now',?,'claude','sonnet')"""
    with db.transaction() as conn:
        conn.execute("INSERT INTO chats(application_id) VALUES(?)", (key,))
        conn.execute(insert, ("desk", key, 1, "writing"))
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            conn.execute(insert, ("profile", None, 1, "writing"))
        conn.execute("INSERT INTO chats DEFAULT VALUES")
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            conn.execute("INSERT INTO chats DEFAULT VALUES")
        conn.execute(insert, ("profile", None, 1, "writing"))
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            conn.execute(insert, ("duplicate", None, 1, "complete"))
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            conn.execute(insert, ("second", None, 2, "writing"))
        conn.execute("DELETE FROM applications WHERE id=?", (key,))
    assert db.all("SELECT chat_key FROM chat_messages") == [{"chat_key": "profile"}]
    db.execute("DELETE FROM chats WHERE chat_key='profile'")
    assert not db.one("SELECT 1 FROM chat_messages")


def test_export_and_restore_keep_profile_words_without_permission(workspace, tmp_path):
    """An interrupted reply stops and the next send needs permission again."""
    db = workspace.db
    db.execute("""INSERT INTO chats(permission) VALUES('{"on":false,"chat":"allowed"}')""")
    db.execute("""INSERT INTO chat_messages
        (id,number,by,text,as_sent,created_at,state,provider,model)
        VALUES('reply',1,'chai','Draft','','now','writing','claude','sonnet')""")
    records = json.loads("".join(export_records(db)))
    assert records["chats"] == [{"application_id": None, "version": 1, "kept": {}}]
    assert records["chat_messages"][0]["text"] == "Draft"
    backup = tmp_path / "talk.sqlite"
    db.backup(backup)
    restore_database(workspace, backup)
    assert db.one("SELECT permission FROM chats") == {"permission": None}
    assert db.one("SELECT state,text FROM chat_messages") == {"state": "stopped", "text": "Draft"}


@pytest.fixture
def writing(app):
    """Two active chats with matching version and message numbers."""
    ws = app.state.workspace
    job = ws.ingest_job({"title": "Dispatcher", "posting": "Plan routes."})
    key = ws.set_triage(job["id"], "shortlisted", job["version"])["application"]["id"]
    with ws.db.transaction() as conn:
        for target, reply in ((key, "desk"), (None, "profile")):
            chats.save_settings(conn, target, {"turn": 1, "chat": reply})
            chats.reserve(
                conn, target, reply, text="Why?", as_sent="Why?", provider="claude", model="sonnet"
            )
    return ws.db, key


def test_a_profile_deletion_stops_only_the_pending_profile_reply(app, writing):
    """A late reply cannot put a turn from before the deletion back into the talk."""
    from preparation_fixtures import career_entry

    db, key = writing
    career = app.state.career
    job = career_entry(career, "Mechanic", visibility="hidden")
    career.delete_entry(job, career.get_entry(job)["version"])
    with db.connect() as conn:
        chats.check_active(conn, key, "desk", 1)
        with pytest.raises(InterruptedError):
            chats.check_active(conn, None, "profile", 1)


def test_a_restart_stops_both_chats_without_guessing_delivery(app, writing):
    """One message went out without a receipt. The other never left."""
    db, key = writing
    with db.transaction() as conn:
        chats.release(conn, None, "profile")
    with TestClient(app), db.connect() as conn:
        for target, reply, delivered in ((key, "desk", False), (None, "profile", None)):
            person, answer = chats.messages(conn, target)
            assert chats.delivery(person) is delivered
            assert answer["id"] == reply and answer["state"] == "stopped"
            with pytest.raises(InterruptedError):
                chats.check_active(conn, target, reply, 1)


def test_stop_retry_and_clear_only_change_the_named_talk(writing):
    """An old answer or receipt cannot replace a retry, even at the same message number."""
    db, key = writing
    message = {"text": "Why?", "as_sent": "Why?", "provider": "claude", "model": "sonnet"}
    with db.transaction() as conn:
        person, _ = chats.messages(conn, None)
        with pytest.raises(DomainError, match="not found"):
            chats.snapshot(conn, key, "profile", stop_version=1)
        with pytest.raises(DomainError, match="unsent"):
            chats.reserve(conn, key, "other", retry_id=person["id"], **message)
        chats.check_active(conn, None, "profile", 1)
        assert chats.snapshot(conn, None, "profile", stop_version=1)["state"] == "stopped"
        chats.save(
            conn,
            None,
            "profile",
            state="complete",
            code=None,
            text="Late",
            as_sent="Late",
            parts=[],
        )
        assert chats.snapshot(conn, None, "profile")["state"] == "stopped"
        assert chats.current(conn, None)["version"] == 2
        chats.save_settings(conn, None, {"turn": 3})
        chats.reserve(conn, None, "retry", retry_id=person["id"], **message)
        with pytest.raises(InterruptedError):
            chats.check_active(conn, None, "retry", 1)
        chats.check_active(conn, None, "retry", 3)
        chats.release(conn, None, "retry")
    chats.delivered(db, None, "profile")
    with db.connect() as conn:
        retried, answer = chats.messages(conn, None)
        assert retried["id"] == person["id"] and answer["id"] == "retry"
        assert chats.delivery(retried) is None
    chats.delivered(db, None, "retry")
    with db.transaction() as conn:
        assert chats.delivery(chats.messages(conn, None)[0]) is True
        chats.save(
            conn, None, "retry", state="complete", code=None, text="Done", as_sent="Done", parts=[]
        )
        assert chats.snapshot(conn, None, "retry")["text"] == "Done"
        with pytest.raises(DomainError, match="changed"):
            chats.clear(conn, None, 1)
        with pytest.raises(DomainError, match="changed"):
            chats.clear(conn, None, 3)
        chats.clear(conn, None, 4)
        assert not chats.messages(conn, None)
        assert chats.current(conn, None)["version"] == 5
        assert chats.current(conn, None)["permission"] is None
        chats.check_active(conn, key, "desk", 1)
        assert chats.delivery(chats.messages(conn, key)[0]) is False
    assert [
        row["kind"]
        for row in db.all(
            "SELECT kind FROM events WHERE subject_type='profile' AND kind LIKE 'chat_%' ORDER BY rowid"
        )
    ] == ["chat_started", "chat_stopped", "chat_started", "chat_complete", "chat_cleared"]
