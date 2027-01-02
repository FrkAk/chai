"""One comparison, save and Undo in the owner's conversation."""

import json
from types import SimpleNamespace

import pytest

from chai.actors import OWNER, acting_as, token_actor
from chai.career import EntryUpdate, HighlightUpdate
from chai.career.models import CareerReview, HighlightsSave
from chai.career.profile_changes import checked
from chai.career.profile_chat import preview
from chai.career.profile_decisions import compare, save, undo
from chai.errors import DomainError
from chai.jobs.verdicts import profile_demands
from chai.store import chats
from chai.store.operations import restore_database
from conftest import PASSWORD
from jobs.test_verdicts import LOOKING_FOR, RULED_OUT, add_job, describe, stored
from preparation_fixtures import career_entry, highlight, review

from .test_profile_chat import shown, turn

TEMPLATE = "{marker} profile\n{profile}\n{marker} jobs\n{demands}\n{messages}"


def item(kind, text, **fields):
    """Fill unused fields as the answer form requires."""
    return {
        "kind": kind,
        "text": text,
        "heading": None,
        "organization": None,
        "start": None,
        "end": None,
        "ongoing": None,
        "place": None,
        **fields,
    }


def change(labels, *items, where=None):
    """One proposal to the person."""
    return {"from": labels, "into": list(items), "quotes": [], "where": where}


@pytest.fixture
def owner(app, owner_session):
    """A signed-in dashboard request, with no child process."""
    request = SimpleNamespace(scope={}, cookies={app.state.auth.cookie: owner_session[0]})
    with acting_as(OWNER):
        yield app.state.workspace, request


def propose(ws, *changes, demands=""):
    """Store the same checked answer that a completed turn leaves locally."""
    with ws.db.transaction() as conn:
        material = preview(conn, "Help me.", template=TEMPLATE, demands=demands)
        reply = {"changes": changes, "reply": "Here.", "question": None}
        parts = [material.sources | {"generation": 0}, *checked(reply, material, [])]
        chats.save_settings(conn, None, {"turn": 1})
        chats.reserve(
            conn, None, "a", text="Help me.", as_sent="Help me.", provider="claude", model="sonnet"
        )
        chats.release(conn, None, "a")
        chats.delivered(conn, None, "a")
        chats.save(
            conn, None, "a", state="complete", text="Here.", as_sent="Here.", code=None, parts=parts
        )


def test_type_and_edits_must_be_seen_and_the_whole_decision_succeeds_once(owner):
    """A late invalid line rolls back even the already inserted entry and events."""
    ws, request = owner
    course = item("entry", "Repair workshop", start="2022")
    line = item("fact", "Rebuilt the motor")
    propose(ws, change([], course, line), change([], item("language", "French")))
    original = compare(ws, request, "a", 0)
    assert original["into"][0]["entry_kind"] is None
    with pytest.raises(DomainError, match="kind"):
        save(ws, request, "a", 0, original["digest"])
    edits = [course | {"entry_kind": "course"}, line | {"text": "x" * 5001}]
    shown = compare(ws, request, "a", 0, edits)
    events = ws.db.all("SELECT * FROM events")
    with pytest.raises(DomainError):
        save(ws, request, "a", 0, shown["digest"], edits)
    assert not ws.db.one("SELECT 1 FROM knowledge")
    assert ws.db.all("SELECT * FROM events") == events
    edits[1]["text"] = "Built three motors"
    with pytest.raises(DomainError, match="changed"):
        save(ws, request, "a", 0, shown["digest"], edits)
    shown = compare(ws, request, "a", 0, edits)
    assert save(ws, request, "a", 0, shown["digest"], edits)["saved"]
    with pytest.raises(DomainError, match="changed"):
        save(ws, request, "a", 0, shown["digest"], edits)
    assert ws.db.one("SELECT kind,verified FROM knowledge") == {"kind": "course", "verified": 1}
    assert ws.db.one("SELECT text,approved FROM claims") == {
        "text": "Built three motors",
        "approved": 1,
    }
    other = compare(ws, request, "a", 1)
    save(ws, request, "a", 1, other["digest"])
    assert "motor" not in str(ws.db.all("SELECT payload FROM events"))
    undo(ws, request, "a", 0)
    assert ws.db.all("SELECT title FROM knowledge WHERE visibility='visible'") == [
        {"title": "French"}
    ]


def test_a_rewrite_keeps_the_star_position_and_selection_settings(owner):
    """The new wording keeps its place ahead of an unrelated fact."""
    ws, request = owner
    entry = career_entry(ws.career, "Developer")
    settings = {"selection": ["data"]}
    old = highlight(ws.career, entry, "Used SQL", always_include=True, metadata=settings)
    highlight(ws.career, entry, "Used Python")
    propose(ws, change(["F1"], item("fact", "Worked with SQL")))
    plan = compare(ws, request, "a", 0)
    assert plan["before"]["entries"][entry]["facts"][old]["always_include"]
    assert plan["into"][0]["always_include"]
    save(ws, request, "a", 0, plan["digest"])
    first, second = ws.db.all(
        "SELECT * FROM claims WHERE visibility='visible' ORDER BY position,created_at,id"
    )
    assert first["text"] == "Worked with SQL" and second["text"] == "Used Python"
    assert first["always_include"] and first["position"] == 0
    assert json.loads(first["metadata"]) == settings


@pytest.mark.parametrize(
    ("label", "replacement", "old"),
    [
        ("E1", [], "Developer"),
        ("F1", [], "Maintained maps"),
        ("S1", [], "Ruby"),
        ("S1", [item("skill", "Python")], "Ruby"),
        ("W1", [], "Shift work"),
        ("W1", [item("wish", "Day work")], "Shift work"),
    ],
)
def test_taking_something_back_in_chat_keeps_the_talk(app, owner, label, replacement, old):
    """Keep the conversation while the profile shows only what the owner kept."""
    ws, request = owner
    job = career_entry(ws.career, "Developer", skills=["Ruby"])
    highlight(ws.career, job, "Maintained maps")
    ws.preferences.update_preferences(
        "looking_for", {"expected_version": 0, "items": [{"text": "Shift work"}]}
    )
    propose(ws, change([label], *replacement))
    plan = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, plan["digest"])
    sent = shown(app).sent
    assert old not in sent
    if replacement:
        assert replacement[0]["text"] in sent
    assert "1 Person: Help me.\n2 Chai: Here." in sent


@pytest.mark.parametrize("action", ["hide", "uncheck", "unapprove", "batch", "edit", "show_parent"])
def test_withdrawing_a_fact_after_hiding_its_entry_in_chat(app, owner, action):
    """An outside withdrawal must reach the earlier dialogue even without a visible parent."""
    ws, request = owner
    career = ws.career
    job = career_entry(career, "Developer")
    words = "Maintained maps"
    line = highlight(career, job, words)
    turn(app, words)
    propose(ws, change(["E1"]))
    plan = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, plan["digest"])
    assert "Answer Maintained maps" in shown(app).sent
    if action in ("hide", "uncheck", "show_parent"):
        update = {"verified": False} if action == "uncheck" else {"visibility": "hidden"}
        items = [{"type": "highlight", "id": line, "expected_version": 2, **update}]
        if action == "show_parent":
            parent = {"type": "entry", "id": job, "expected_version": 3, "visibility": "visible"}
            items.insert(0, parent)
        career.review_facts(CareerReview(items=items))
    elif action == "batch":
        update = {"highlight_id": line, "expected_version": 2, "approved": False}
        result = career.save_highlights(HighlightsSave(items=[update]))
        assert result["succeeded"] == 1
    else:
        edit = {"text": "Drew maps"} if action == "edit" else {"approved": False}
        career.update_highlight(line, HighlightUpdate(expected_version=2, **edit))
    turn(app, "later")
    sent = shown(app).sent
    assert (words in sent) == (action == "edit")
    assert "Answer later" in sent


@pytest.mark.parametrize("kind", ["entry", "fact", "skill"])
def test_deleting_after_a_chat_hide_keeps_the_earlier_talk_local(app, owner, kind):
    """A chat hide has already removed the deleted record from the shared sources."""
    ws, request = owner
    job = career_entry(ws.career, "Developer", skills=["Ruby"])
    line = highlight(ws.career, job, "Maintained maps")
    turn(app, "earlier")
    propose(ws, change(["F1" if kind == "fact" else "E1"]))
    plan = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, plan["digest"])
    assert "Answer earlier" in shown(app).sent
    if kind == "entry":
        ws.career.delete_entry(job, ws.career.get_entry(job)["version"])
    elif kind == "fact":
        ws.career.delete_highlight(line, ws.career.get_highlight(line)["version"])
    else:
        version = ws.career.get_entry(job)["version"]
        ws.career.update_entry(job, EntryUpdate(expected_version=version, skills=["Python"]))
    turn(app, "recent")
    sent = shown(app).sent
    assert "earlier" not in sent and "Here." not in sent and "Help me." not in sent
    assert "Answer recent" in sent
    assert len(ws.db.all("SELECT id FROM chat_messages")) == 6


@pytest.mark.parametrize("section", ["looking_for", "ruled_out"])
def test_an_outside_deletion_still_cuts_the_talk_after_save_and_undo(app, owner, section):
    """A removed wish can be absent from every earlier turn's source list."""
    ws, request = owner
    propose(ws, change([], item("language", "French")))
    describe(ws.preferences, section, 0, ["Days"])
    describe(ws.preferences, section, 1, ["Weekends"])
    turn(app, "recent")
    plan = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, plan["digest"])
    undo(ws, request, "a", 0)
    sent = shown(app).sent
    assert "Here." not in sent and "Help me." not in sent
    assert "Answer recent" in sent and "Weekends" in sent


def test_a_chat_save_cannot_bring_back_a_turn_cut_by_an_outside_hide(app, owner):
    """The owner can still save a pending proposal after hiding an unrelated entry."""
    ws, request = owner
    job = career_entry(ws.career, "Developer")
    highlight(ws.career, job, "Maintained maps")
    other = career_entry(ws.career, "Mechanic")
    propose(ws, change(["F1"]))
    review(ws.career, "entry", ws.career.get_entry(other), "hidden", True)
    turn(app, "recent")
    plan = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, plan["digest"])
    sent = shown(app).sent
    assert "Here." not in sent and "Help me." not in sent
    assert "Answer recent" in sent


def test_saving_the_same_wish_again_cannot_restore_a_private_turn(app, owner):
    """Adding a deleted list item back in chat must not recover older messages."""
    ws, request = owner
    ws.preferences.update_preferences(
        "looking_for", {"expected_version": 0, "items": [{"text": "Shift work"}]}
    )
    turn(app, "private")
    ws.preferences.update_preferences("looking_for", {"expected_version": 1, "items": []})
    propose(ws, change([], item("wish", "Shift work")))
    assert "private" not in shown(app).sent
    plan = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, plan["digest"])
    sent = shown(app).sent
    assert "Shift work" in sent and "Here." in sent
    assert "private" not in sent


def test_saving_a_change_keeps_older_turns_with_current_job_requirements(app, owner):
    """The same older reply that went in the preview can follow an in-chat removal."""
    ws, request = owner
    describe(ws.preferences, "looking_for", 0, LOOKING_FOR)
    describe(ws.preferences, "ruled_out", 0, RULED_OUT)
    stored(ws, add_job(ws, "Nurse"), "maybe")
    with ws.db.connect() as conn:
        demands = profile_demands(conn)
    assert demands
    turn(app, "older", demands=demands, legacy=True)
    propose(ws, change(["W1"]), demands=demands)
    plan = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, plan["digest"])
    assert "Answer older" in shown(app).sent


def test_a_merge_and_undo_follow_only_the_talk_still_shared(app, owner, tmp_path):
    """Keep both sides across a replacement, without reviving an earlier private turn."""
    ws, request = owner
    job = career_entry(ws.career, "Developer")
    highlight(ws.career, job, "Maintained maps")
    highlight(ws.career, job, "Designed routes")
    other = career_entry(ws.career, "Mechanic")
    turn(app, "private")
    review(ws.career, "entry", ws.career.get_entry(other), "ask", True)
    turn(app, "recent")
    propose(ws, change(["F1", "F2"], item("fact", "Designed maps and routes")))
    plan = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, plan["digest"])
    sent = shown(app).sent
    assert "private" not in sent and "Answer recent" in sent and "Here." in sent
    turn(app, "merged")
    undo(ws, request, "a", 0)
    sent = shown(app).sent
    assert "private" not in sent and "Answer recent" in sent and "Answer merged" in sent
    backup = tmp_path / "chat.sqlite"
    ws.db.backup(backup)
    restore_database(ws, backup)
    sent = shown(app).sent
    assert "private" not in sent and "Answer merged" in sent
    ws.career.delete_entry(job, 2)
    assert "Answer merged" not in shown(app).sent


def test_a_skill_list_cannot_be_the_parent_of_a_new_fact(owner):
    """A visible group of skills has an entry label but cannot hold a fact."""
    ws, _ = owner
    career_entry(ws.career, "Skills", kind="skill", skills=["SQL"])
    with pytest.raises(ValueError):
        propose(ws, change(["S1"], item("fact", "Used SQL"), where="E1"))


def test_a_skill_can_become_a_fact_on_the_named_entry(owner):
    """A skill carries no fact destination of its own."""
    ws, request = owner
    parent = career_entry(ws.career, "Developer", skills=["SQL"])
    propose(ws, change(["S1"], item("fact", "Used SQL"), where="E1"))
    plan = compare(ws, request, "a", 0)
    assert plan["into"][0]["destination"] == parent
    save(ws, request, "a", 0, plan["digest"])
    assert ws.career.get_entry(parent)["skills"] == []
    assert ws.db.one("SELECT knowledge_id,text FROM claims") == {
        "knowledge_id": parent,
        "text": "Used SQL",
    }


@pytest.mark.parametrize("split", [False, True])
def test_old_papers_keep_their_evidence_when_facts_are_joined_or_split(owner, split):
    """New approved rows take the place of hidden evidence, and Undo swaps visibility back."""
    ws, request = owner
    entry = career_entry(ws.career, "Mechanic")
    words = ["Both"] if split else ["Once", "Twice"]
    old = [highlight(ws.career, entry, text, always_include=text == words[-1]) for text in words]
    job = ws.ingest_job({"title": "Dispatcher", "posting": "Plan routes."})
    app = ws.set_triage(job["id"], "shortlisted", job["version"])["application"]
    doc = ws.documents.create_document(
        {"application_id": app["id"], "kind": "other", "highlight_ids": old, "career_ids": [entry]}
    )
    before = ws.db.one("SELECT * FROM documents WHERE id=?", (doc["id"],))
    words = ["One", "Two"] if split else ["Together"]
    propose(ws, change(["F1"] if split else ["F1", "F2"], *(item("fact", w) for w in words)))
    plan = compare(ws, request, "a", 0)
    assert all(line["always_include"] for line in plan["into"])
    save(ws, request, "a", 0, plan["digest"])
    assert not ws.db.one("SELECT 1 FROM claims WHERE visibility='visible' AND NOT always_include")
    if not split:
        assert ws.db.one("SELECT position FROM claims WHERE visibility='visible'")["position"] == 0
    assert ws.db.one("SELECT * FROM documents WHERE id=?", (doc["id"],)) == before
    assert {r["id"] for r in ws.db.all("SELECT id FROM claims WHERE visibility='hidden'")} == set(
        old
    )
    assert [
        r["text"]
        for r in ws.db.all(
            "SELECT text FROM claims WHERE approved AND visibility='visible' ORDER BY rowid"
        )
    ] == words
    undo(ws, request, "a", 0)
    assert {r["id"] for r in ws.db.all("SELECT id FROM claims WHERE visibility='visible'")} == set(
        old
    )


def test_edit_keeps_the_entry_children_and_files_and_hide_requires_a_fresh_comparison(owner):
    """A new child or a changed date invalidates a prior yes. Hiding leaves the records intact."""
    ws, request = owner
    key = career_entry(
        ws.career, "Engineer", organization="Fir", metadata={"location": "Bonn", "other": "kept"}
    )
    first = highlight(ws.career, key, "Used SQL")
    ws.db.execute("INSERT INTO blobs VALUES ('sample',x'00',1)")
    ws.db.execute(
        "INSERT INTO files(id,sha256,name,size,knowledge_id,created_at) VALUES ('f','sample','course.pdf',1,?,'now')",
        (key,),
    )
    propose(
        ws,
        change(
            ["E1"],
            item(
                "entry",
                "Developer",
                organization="Fir",
                place="Berlin",
                start="2022-05",
                ongoing=True,
            ),
        ),
    )
    seen = compare(ws, request, "a", 0)
    ws.career.update_entry(key, EntryUpdate(expected_version=2, title="New title"))
    with pytest.raises(DomainError, match="changed"):
        save(ws, request, "a", 0, seen["digest"])
    fresh = compare(ws, request, "a", 0)
    assert fresh["before"]["entries"][key]["title"] == "New title"
    save(ws, request, "a", 0, fresh["digest"])
    entry = ws.career.get_entry(key)
    assert entry["title"] == "Developer" and entry["dates"]["start"] == "2022-05"
    assert entry["metadata"] == {"location": "Berlin", "other": "kept"}
    assert ws.career.get_highlight(first)["career_id"] == key
    assert ws.db.one("SELECT knowledge_id FROM files WHERE id='f'")["knowledge_id"] == key
    with ws.db.transaction() as conn:
        chats.clear(conn, None, 3)
    propose(ws, change(["E1"]))
    seen = compare(ws, request, "a", 0)
    second = highlight(ws.career, key, "New evidence")
    with pytest.raises(DomainError, match="changed"):
        save(ws, request, "a", 0, seen["digest"])
    fresh = compare(ws, request, "a", 0)
    parent = fresh["before"]["entries"][key]
    assert set(parent["facts"]) == {first, second} and parent["files"] == {"f": "course.pdf"}
    save(ws, request, "a", 0, fresh["digest"])
    assert ws.career.get_entry(key)["visibility"] == "hidden"
    assert ws.career.get_highlight(first)["text"] == "Used SQL"


def test_list_replacements_keep_their_place_and_undo_respects_later_edits(owner):
    """A nearby skill or wish cannot become the target of an outdated list index."""
    ws, request = owner
    key = career_entry(ws.career, "Developer", skills=["SQL", "Python", "Go"])
    ws.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Nights"}, {"text": "Sundays"}]}
    )
    propose(
        ws, change(["S1", "S2", "W1"], item("skill", "SQL databases"), item("wish", "Late nights"))
    )
    plan = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, plan["digest"])
    assert ws.career.get_entry(key)["skills"] == ["SQL databases", "Go"]
    section = "SELECT items FROM preference_sections WHERE section='ruled_out'"
    assert json.loads(ws.db.one(section)["items"]) == [{"text": "Late nights"}, {"text": "Sundays"}]
    ws.preferences.update_preferences(
        "ruled_out", {"expected_version": 2, "items": [{"text": "New request"}]}
    )
    with pytest.raises(DomainError, match="changed"):
        undo(ws, request, "a", 0)
    assert ws.career.get_entry(key)["skills"] == ["SQL databases", "Go"]


def test_a_removed_skill_and_wish_can_be_put_back_together(owner):
    """Removed words live locally with the decision and never in the log."""
    ws, request = owner
    key = career_entry(ws.career, "Developer", skills=["Ruby"])
    ws.preferences.update_preferences(
        "looking_for", {"expected_version": 0, "items": [{"text": "Shift work"}]}
    )
    propose(ws, change(["S1", "W1"]))
    plan = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, plan["digest"])
    assert ws.career.get_entry(key)["skills"] == []
    undo(ws, request, "a", 0)
    assert ws.career.get_entry(key)["skills"] == ["Ruby"]
    assert (
        ws.db.one("SELECT items FROM preference_sections WHERE section='looking_for'")["items"]
        == '[{"text":"Shift work"}]'
    )


def test_a_restored_decision_and_an_agent_cannot_write(owner, tmp_path):
    """A restored proposal has no authority even after a new conversation permission."""
    ws, request = owner
    propose(ws, change([], item("skill", "SQL")))
    seen = compare(ws, request, "a", 0)
    with (
        acting_as(token_actor("a", "helper", "agent", "interactive")),
        pytest.raises(DomainError) as error,
    ):
        save(ws, request, "a", 0, seen["digest"])
    assert error.value.status == 403
    backup = tmp_path / "old.sqlite"
    ws.db.backup(backup)
    restore_database(ws, backup)
    request.cookies = {ws.auth.cookie: ws.auth.login(PASSWORD)[0]}
    with pytest.raises(DomainError, match="changed"):
        save(ws, request, "a", 0, seen["digest"])
    assert not ws.db.one("SELECT 1 FROM knowledge")


def test_a_merge_between_two_entries_needs_a_destination(owner):
    """No entry is guessed and choosing a destination changes the comparison."""
    ws, request = owner
    entries = sorted(
        (career_entry(ws.career, "Mechanic", organization="Fir") for _ in range(2)), reverse=True
    )
    # Put the two jobs in the opposite order to their ids.
    for i, key in enumerate(entries):
        ws.career.update_entry(
            key,
            EntryUpdate(
                expected_version=2, position=i, dates={"kind": "single", "start": str(2018 + 6 * i)}
            ),
        )
    for parent in entries:
        highlight(ws.career, parent, "Repaired bikes")
    fact = item("fact", "Repaired bikes in two jobs")
    propose(ws, change(["F1", "F2"], fact))
    shown = compare(ws, request, "a", 0)
    assert shown["into"][0]["options"] == entries
    with pytest.raises(DomainError, match="where"):
        save(ws, request, "a", 0, shown["digest"])
    edits = [fact | {"destination": entries[1]}]
    other = compare(ws, request, "a", 0, edits)
    assert shown["digest"] != other["digest"]
    save(ws, request, "a", 0, other["digest"], edits)
    assert ws.db.all("SELECT knowledge_id FROM claims WHERE visibility='visible'") == [
        {"knowledge_id": entries[1]}
    ]


def test_an_independent_decision_follows_its_skill_to_another_position(owner):
    """Changing the index invalidates a press, but a fresh comparison still finds its word."""
    ws, request = owner
    key = career_entry(ws.career, "Mechanic", skills=["SQL", "Python", "Go"])
    propose(ws, change(["S1"]), change(["S2"], item("skill", "Python testing")))
    second = compare(ws, request, "a", 1)
    save(ws, request, "a", 0, compare(ws, request, "a", 0)["digest"])
    with pytest.raises(DomainError) as error:
        save(ws, request, "a", 1, second["digest"])
    fresh = error.value.details["comparison"]
    assert fresh["targets"]["S2"]["index"] == 0
    save(ws, request, "a", 1, fresh["digest"])
    assert ws.career.get_entry(key)["skills"] == ["Python testing", "Go"]


def test_a_standalone_skill_correction_keeps_the_entry_and_its_other_fields(owner):
    """A skill can be the entry itself, without a position in a list."""
    ws, request = owner
    key = career_entry(ws.career, "SQL", kind="skill", narrative="Data work", metadata={"x": 1})
    propose(ws, change(["S1"], item("skill", "SQL databases")))
    plan = compare(ws, request, "a", 0)
    assert plan["into"][0]["destination"] == key
    save(ws, request, "a", 0, plan["digest"])
    saved = ws.career.get_entry(key)
    assert saved["title"] == "SQL databases" and saved["visibility"] == "visible"
    assert saved["metadata"] == {"x": 1} and saved["narrative"] == "Data work"
    undo(ws, request, "a", 0)
    assert ws.career.get_entry(key)["title"] == "SQL"


def test_a_language_correction_keeps_the_record_and_undo_restores_the_level(owner):
    """Keep the original id, without an old level contradicting the new text."""
    ws, request = owner
    key = career_entry(ws.career, "French", kind="language", narrative="B1")
    propose(ws, change(["L1"], item("language", "French B2")))
    save(ws, request, "a", 0, compare(ws, request, "a", 0)["digest"])
    assert ws.career.get_entry(key)["title"] == "French B2"
    assert not ws.career.get_entry(key)["narrative"]
    undo(ws, request, "a", 0)
    assert ws.career.get_entry(key)["narrative"] == "B1"


def skill_lists(ws):
    """The visible skill lists in creation order, including empty ones."""
    return [
        (r["title"], json.loads(r["skills"]))
        for r in ws.db.all(
            "SELECT title,skills FROM knowledge WHERE kind='skill' AND visibility='visible' ORDER BY rowid"
        )
    ]


def test_one_press_groups_skills_in_order_without_taking_them_off_a_job(owner):
    """A heading can reuse a visible list. Hidden lists and job skills stay intact."""
    ws, request = owner
    job = career_entry(ws.career, "Developer", skills=["SQL", "Go", "Linux", "On-call"])
    hidden = career_entry(ws.career, "Backend", kind="skill", skills=["PHP"], visibility="hidden")
    career_entry(ws.career, "Operations", kind="skill", skills=["Git", "Linux"])
    propose(
        ws,
        change(
            ["S1", "S2", "S3"],
            *[
                item("skill", name, heading=heading)
                for heading, name in (
                    ("Backend", "SQL"),
                    ("Operations", "Linux"),
                    ("Backend", "Go"),
                    ("Backend", "sql"),
                    ("Operations", "Docker"),
                    ("Operations", "Grafana"),
                )
            ],
        ),
    )
    seen = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, seen["digest"])
    assert skill_lists(ws) == [
        ("Operations", ["Git", "Linux", "Docker", "Grafana"]),
        ("Backend", ["SQL", "Go"]),
    ]
    assert ws.career.get_entry(job)["skills"] == ["SQL", "Go", "Linux", "On-call"]
    assert ws.career.get_entry(hidden)["skills"] == ["PHP"]
    undo(ws, request, "a", 0)
    assert skill_lists(ws) == [("Operations", ["Git", "Linux"])]


@pytest.mark.parametrize("existing", [[], ["Go"]])
def test_unheaded_skills_in_an_older_answer_share_one_default_list(owner, existing):
    """The saved form before headings did not have that key at all."""
    ws, request = owner
    if existing:
        career_entry(ws.career, "Skills", kind="skill", skills=existing)
    original = skill_lists(ws)
    propose(ws, change([], item("skill", "Rust"), item("skill", "SQL")))
    parts = json.loads(ws.db.one("SELECT parts FROM chat_messages WHERE id='a'")["parts"])
    for value in parts[1]["into"]:
        value.pop("heading", None)
    ws.db.execute("UPDATE chat_messages SET parts=? WHERE id='a'", (json.dumps(parts),))
    save(ws, request, "a", 0, compare(ws, request, "a", 0)["digest"])
    assert skill_lists(ws) == [("Skills", [*existing, "Rust", "SQL"])]
    undo(ws, request, "a", 0)
    assert skill_lists(ws) == original


def test_an_edited_heading_moves_only_the_selected_skills_and_detects_a_changed_destination(owner):
    """Both the source and the actual destination are part of comparison and Undo."""
    ws, request = owner
    career_entry(ws.career, "Tools", kind="skill", skills=["Go", "SQL", "Git"])
    key = career_entry(ws.career, "Databases", kind="skill", skills=["SQLite"])
    propose(ws, change(["S2"], item("skill", "SQL", heading="Data")))
    edits = [item("skill", "SQL", heading="Databases")]
    plan = compare(ws, request, "a", 0, edits)
    assert plan["before"]["entries"][key]["skills"] == ["SQLite"]
    ws.career.update_entry(key, EntryUpdate(expected_version=2, skills=["PostgreSQL"]))
    with pytest.raises(DomainError, match="changed"):
        save(ws, request, "a", 0, plan["digest"], edits)
    fresh = compare(ws, request, "a", 0, edits)
    save(ws, request, "a", 0, fresh["digest"], edits)
    assert skill_lists(ws) == [("Tools", ["Go", "Git"]), ("Databases", ["PostgreSQL", "SQL"])]
    undo(ws, request, "a", 0)
    assert skill_lists(ws) == [("Tools", ["Go", "SQL", "Git"]), ("Databases", ["PostgreSQL"])]


@pytest.mark.parametrize("move", [False, True])
def test_taking_the_last_skill_out_hides_the_heading_until_undo(owner, move):
    """A heading must never become a standalone skill in the next message."""
    ws, request = owner
    skills = ["Go", "SQL"] if move else ["Go"]
    key = career_entry(ws.career, "Tools", kind="skill", skills=skills)
    line = highlight(ws.career, key, "Used Go on the reporting team")
    into = [item("skill", word, heading="Backend") for word in skills] if move else []
    propose(ws, change(["S1", "S2"] if move else ["S1"], *into))
    plan = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, plan["digest"])
    assert ws.career.get_entry(key)["visibility"] == "hidden"
    assert skill_lists(ws) == ([("Backend", skills)] if move else [])
    with ws.db.connect() as conn:
        assert "Tools" not in preview(conn, "Next?", template=TEMPLATE, demands="").sent
    assert plan["from"] == ["S1"] and plan["targets"]["S1"]["index"] is None
    assert line in plan["before"]["entries"][key]["facts"]
    undo(ws, request, "a", 0)
    assert skill_lists(ws) == [("Tools", skills)]


def test_two_additions_to_an_unchecked_heading_share_a_separate_checked_list(owner):
    """The second comparison must pick up the first decision without approving other words."""
    ws, request = owner
    key = career_entry(ws.career, "Tools", kind="skill", skills=["Rust"], verified=False)
    propose(ws, *(change([], item("skill", word, heading="Tools")) for word in ("SQL", "Go")))
    stale = compare(ws, request, "a", 1)
    first = compare(ws, request, "a", 0)
    save(ws, request, "a", 0, first["digest"])
    assert ws.career.get_entry(key)["skills"] == ["Rust"]
    assert not ws.career.get_entry(key)["verified"]
    with pytest.raises(DomainError, match="changed"):
        save(ws, request, "a", 1, stale["digest"])
    second = compare(ws, request, "a", 1)
    save(ws, request, "a", 1, second["digest"])
    assert skill_lists(ws) == [("Tools", ["Rust"]), ("Tools", ["SQL", "Go"])]
    with ws.db.connect() as conn:
        sent = preview(conn, "Next?", template=TEMPLATE, demands="").sent
    assert "SQL" in sent and "Go" in sent and "Rust" not in sent


def test_adding_a_heading_does_not_turn_a_standalone_skill_into_a_list(owner):
    """A skill with no members is itself a fact, even if its title matches."""
    ws, request = owner
    career_entry(ws.career, "Python", kind="skill")
    propose(ws, change([], item("skill", "Pandas", heading="Python")))
    save(ws, request, "a", 0, compare(ws, request, "a", 0)["digest"])
    assert skill_lists(ws) == [("Python", []), ("Python", ["Pandas"])]


@pytest.mark.parametrize("heading", ["Tools", "Backend"])
def test_renaming_a_list_and_adding_to_it_in_one_change_needs_a_new_answer(owner, heading):
    """Neither the old nor the proposed name identifies an unambiguous destination."""
    ws, request = owner
    career_entry(ws.career, "Tools", kind="skill", skills=["Go"])
    rename = item("entry", "Backend")
    edits = [rename, item("skill", "SQL", heading=heading)]
    with pytest.raises(ValueError):
        propose(ws, change(["E1"], *edits))
    propose(ws, change(["E1"], rename))
    with pytest.raises(DomainError, match="separately"):
        compare(ws, request, "a", 0, edits)


def test_a_separate_addition_cannot_create_a_second_copy_of_a_proposed_heading(owner):
    """Saving the addition first would leave two lists after the rename."""
    ws, _ = owner
    career_entry(ws.career, "Tools", kind="skill", skills=["Go"])
    add = change([], item("skill", "SQL", heading="Backend"))
    rename = change(["E1"], item("entry", "Backend"))
    with pytest.raises(ValueError):
        propose(ws, add, rename)
