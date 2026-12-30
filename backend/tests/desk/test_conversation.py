"""A talk belongs to one application. A form answer outlives the talk."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from chai.actors import OWNER, acting_as
from chai.common import encode
from chai.desk import conversation
from chai.errors import DomainError
from chai.store import chats
from chai.store.operations import restore_database


@pytest.fixture
def talk(app, owner_session):
    """A shortlisted job with an interrupted answer stored before startup."""
    ws = app.state.workspace
    job = ws.ingest_job({"title": "Dispatcher", "posting": "Plan routes."})
    key = ws.set_triage(job["id"], "shortlisted", job["version"])["application"]["id"]
    chats.save_settings(ws.db, key, {"on": True, "chat": "allowed"})
    ws.db.execute(
        "INSERT INTO chat_messages(id,application_id,number,by,text,as_sent,created_at,state,provider,model)"
        " VALUES('a',?,1,'person','Why?','Why?','now','complete','claude','sonnet'),"
        " ('b',?,2,'chai','<draft>37','<draft>37','now','writing','claude','sonnet')",
        (key, key),
    )
    request = SimpleNamespace(cookies={app.state.auth.cookie: owner_session[0]})
    with acting_as(OWNER):
        yield ws, key, request


def test_a_restart_shows_the_partial_answer_and_does_not_resume_it(app, talk):
    """Starting without a helper also ends the run."""
    ws, key, request = talk
    with TestClient(app):
        person, last = conversation.read(ws, key, request)["messages"]
        assert person["delivered"] is None
        assert last["state"] == "stopped"
        assert last["parts"] == [
            {"kind": "draft", "text": "37", "complete": False, "checking": False, "looked": False}
        ]


def test_restart_interrupts_only_the_second_look(app, talk):
    """Local marks and the completed draft survive a restart during the check."""
    ws, key, request = talk
    draft = {
        "kind": "draft",
        "complete": True,
        "text": "37",
        "looked": False,
        "look_reason": "The check stopped.",
        "marks": [{"text": "37"}],
    }
    ws.db.execute(
        "UPDATE chat_messages SET state='complete',checking=0,parts=? WHERE id='b'",
        (encode([draft]),),
    )
    with TestClient(app):
        last = conversation.read(ws, key, request)["messages"][-1]
        assert last["state"] == "complete" and last["parts"] == [draft | {"checking": False}]


def test_export_keeps_the_conversation_without_its_permission(client, talk):
    """The owner can read both sides and the draft marks in the JSON file."""
    ws, key, _ = talk
    span = {"start": 0, "end": 2, "reason": "unsaid", "why": "Check the number."}
    draft = {
        "kind": "draft",
        "text": "37",
        "complete": True,
        "looked": True,
        "marks": [span | {"text": "37"}],
    }
    kept = {"answer": conversation.warning("b", 0, draft)}
    ws.db.execute("UPDATE chats SET kept=?", (encode(kept),))
    ws.db.execute(
        "UPDATE chat_messages SET state='complete',parts=? WHERE id='b'", (encode([draft]),)
    )

    archive = client.get("/api/v1/export").json()
    assert archive["chats"] == [{"application_id": key, "version": 1, "kept": kept}]
    assert archive["chats"][0]["kept"]["answer"]["marks"] == [span]
    person, answer = sorted(archive["chat_messages"], key=lambda row: row["number"])
    assert person["application_id"] == answer["application_id"] == key
    assert person["by"] == "person" and person["text"] == "Why?"
    assert answer["by"] == "chai" and answer["id"] == "b" and answer["parts"] == [draft]


def test_restoring_a_talk_keeps_the_words_but_ends_the_permission(talk, tmp_path):
    """A shortlist with a talk is no longer empty. Only deliberate deletion forgets it."""
    ws, key, _ = talk
    assert not ws.get_application(key)["empty"]
    backup = tmp_path / "talk.sqlite"
    ws.db.backup(backup)
    ws.delete_application(key, 1)
    assert not ws.db.one("SELECT 1 FROM chats") and not ws.db.one("SELECT 1 FROM chat_messages")
    restore_database(ws, backup)
    assert ws.db.one("SELECT state,text FROM chat_messages WHERE id='b'") == {
        "state": "stopped",
        "text": "<draft>37",
    }
    assert ws.db.one("SELECT permission FROM chats") == {"permission": None}


@pytest.mark.parametrize("looked", [True, False])
def test_only_a_finished_draft_can_replace_an_answer_and_undo_restores_the_marks(talk, looked):
    """Use the form's own version and validation for a new question and a replacement."""
    ws, key, request = talk
    keep = SimpleNamespace(
        message_id="b",
        part=0,
        question_id=None,
        label="How many?",
        expected_version=1,
        replace=False,
    )
    with pytest.raises(DomainError, match="finished draft"):
        conversation.keep(ws, key, keep, request)
    marks = [{"start": 0, "end": 2, "text": "37", "reason": "unsaid", "why": "Check the number."}]
    parts = [{"kind": "draft", "text": "37", "complete": True, "looked": looked, "marks": marks}]
    ws.db.execute(
        "UPDATE chat_messages SET state='complete',parts=? WHERE id='b'", (encode(parts),)
    )
    saved = conversation.keep(ws, key, keep, request)
    [question] = saved["questions"]
    qid = question["id"]
    assert saved["answers"] == {qid: "37"} and saved["stage"] == "shortlisted"
    keep.question_id, keep.label, keep.expected_version = qid, None, saved["version"]
    with pytest.raises(DomainError, match="Replace"):
        conversation.keep(ws, key, keep, request)
    changed = ws.update_application(
        key,
        {"expected_version": 2, "answers": {qid: "4"}, "questions": [question | {"max_length": 1}]},
    )
    assert not conversation.read(ws, key, request)["kept"]
    keep.replace = True
    with pytest.raises(DomainError, match="changed"):
        conversation.keep(ws, key, keep, request)
    keep.expected_version = changed["version"]
    with pytest.raises(DomainError, match="limit"):
        conversation.keep(ws, key, keep, request)
    ws.update_application(
        key,
        {
            "expected_version": changed["version"],
            "answers": saved["answers"],
            "questions": saved["questions"],
        },
    )
    conversation.clear(ws, key, 1, request)
    read = conversation.read(ws, key, request)
    assert read["messages"] == [] and read["kept"][qid]["marks"] == marks
    assert read["kept"][qid]["looked"] is looked
    assert ws.get_application(key)["answers"] == saved["answers"]
    with pytest.raises(DomainError, match="changed"):
        conversation.clear(ws, key, 1, request)


def test_keep_and_undo_return_their_own_version(talk, monkeypatch):
    """Another window writes as soon as each transaction commits."""
    from contextlib import contextmanager

    ws, key, request = talk
    draft = {"kind": "draft", "text": "37", "complete": True, "looked": True, "marks": []}
    ws.db.execute(
        "UPDATE chat_messages SET state='complete',parts=? WHERE id='b'", (encode([draft]),)
    )
    transaction = ws.db.transaction

    @contextmanager
    def interleave():
        """Advance the version before a reader can open a fresh transaction."""
        with transaction() as conn:
            yield conn
        with transaction() as conn:
            conn.execute("UPDATE applications SET version=version+1 WHERE id=?", (key,))

    monkeypatch.setattr(ws.db, "transaction", interleave)
    body = SimpleNamespace(
        message_id="b",
        part=0,
        question_id=None,
        label="How many?",
        expected_version=1,
        replace=False,
    )
    saved = conversation.keep(ws, key, body, request)
    assert saved["version"] == 2
    undo = {"expected_version": saved["version"], "questions": [], "answers": {}}
    with pytest.raises(DomainError, match="changed"):
        ws.update_application(key, undo)
    assert ws.update_application(key, undo | {"expected_version": 3})["version"] == 4
    assert ws.get_application(key)["version"] == 5


def test_restore_remembers_search_off_but_forgets_both_grants(talk, tmp_path):
    """Restoring an off switch must not restore any authority to send."""
    ws, key, _ = talk
    saved = encode({"on": False, "chat": "old", "web": "old", "turn": 1})
    ws.db.execute("UPDATE chats SET permission=? WHERE application_id=?", (saved, key))
    backup = tmp_path / "talk.sqlite"
    ws.db.backup(backup)
    restore_database(ws, backup)
    with ws.db.connect() as conn:
        setting = conversation.settings(chats.current(conn, key))
    assert not setting["on"] and not setting.get("chat") and not setting.get("web")
