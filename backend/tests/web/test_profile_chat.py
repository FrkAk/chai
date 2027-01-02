"""Profile chat over loopback HTTP with a stand-in for the answering program."""

import json

import httpx
import pytest

from assistant.test_helper import native, until
from cli.test_match import claude, clis  # noqa: F401
from desk.test_profile_chat import CHANGE, ITEM, REPLY
from preparation_fixtures import career_entry, highlight

CHAT = "/api/v1/career/chat"
STREAM = {"accept": "application/x-ndjson"}
QUESTION = {"provider": "claude", "text": "I use SQL.", "expected_version": 0}


@pytest.fixture
def http(app, owner_token, clis):  # noqa: F811
    """A local owner script and the same server as the dashboard."""
    with (
        native(app) as url,
        httpx.Client(base_url=url, headers=owner_token["headers"], timeout=10) as client,
    ):
        yield client


def allow(http):
    """The owner's yes for Claude Code with the account that chai shows."""
    login = http.get("/api/v1/ai").json()["claude"]
    yes = {"provider": "claude", "allowed": True} | {
        key: login[key] for key in ("account", "login_version")
    }
    return http.patch("/api/v1/ai", json=yes).raise_for_status().json()


def ask(http):
    """Allow the harness with the account it shows, then send the same message."""
    assert http.get(CHAT).json() == {"messages": [], "version": 0, "new_talk": None}
    seen = http.post(CHAT + "/preview", json=QUESTION).raise_for_status().json()
    assert not seen["allowed"] and QUESTION["text"] in seen["sent"]
    body = QUESTION | {"digest": seen["digest"], "account": seen["account"]}
    assert http.post(CHAT, json=body).json()["error"]["code"] == "permission"
    found = allow(http)
    assert found["claude"]["permission"]["current"] and not found["codex"]["permission"]
    started = http.post(CHAT, json=body)
    assert started.status_code == 202, started.text
    return CHAT + "/" + started.json()["message_id"]


def test_a_follow_up_after_saving_a_rewrite_still_answers_the_question(app, http, clis):  # noqa: F811
    """Check the second prompt received by the program, including the new fact."""
    career = app.state.career
    highlight(career, career_entry(career, "Developer"), "Used SQL")
    rewrite = CHANGE | {"from": ["F1"], "into": [ITEM | {"kind": "fact", "text": "Wrote SQL"}]}
    question = "Which project used the database?"
    clis("claude", claude({"reply": "I see.", "question": question, "changes": [rewrite]}))
    path = ask(http)
    http.get(path, headers=STREAM).raise_for_status()
    plan = http.post(path + "/compare", json={"index": 0}).raise_for_status().json()
    http.post(path + "/save", json={"index": 0, "digest": plan["digest"]}).raise_for_status()
    follow = QUESTION | {"text": "I don't understand this question", "expected_version": 3}
    seen = http.post(CHAT + "/preview", json=follow).raise_for_status().json()
    assert seen["allowed"]
    body = follow | {"digest": seen["digest"], "account": seen["account"]}
    sent = http.post(CHAT, json=body).raise_for_status().json()
    http.get(CHAT + "/" + sent["message_id"], headers=STREAM).raise_for_status()
    prompt = clis.runs("claude")[1]["prompt"]
    assert prompt == seen["sent"] and seen["continues"] and "Wrote SQL" in prompt
    assert f"2 Person: {follow['text']}" in prompt and question not in prompt
    start, later, _ = (run["argv"] for run in clis.runs("claude"))
    assert later[later.index("--resume") + 1] == start[start.index("--session-id") + 1]
    assert http.get(CHAT).json()["new_talk"] is None


@pytest.mark.parametrize("place", [None, "Berlin", "Hamburg, DE"])
def test_a_title_edit_keeps_a_structured_place_unless_its_replacement_is_shown(
    app,
    http,
    clis,  # noqa: F811
    place,
):
    """Only an explicit replacement displaces free-form data, and Undo restores it exactly."""
    career = app.state.career
    location = {"city": "Hamburg", "country": "DE"}
    metadata = {"location": location, "job_level": "senior"}
    key = career_entry(career, "Developer", metadata=metadata)
    entry = ITEM | {"kind": "entry", "text": "Engineer", "place": place}
    clis("claude", claude(REPLY | {"changes": [CHANGE | {"from": ["E1"], "into": [entry]}]}))
    path = ask(http)
    assert "Hamburg" not in http.get(path, headers=STREAM).raise_for_status().text
    assert "Hamburg" not in clis.runs("claude")[0]["prompt"]
    plan = http.post(path + "/compare", json={"index": 0}).raise_for_status().json()
    before = plan["before"]["entries"][key]
    assert before["title"] == "Developer" and plan["into"][0]["text"] == "Engineer"
    if place:
        assert before["place"] == "Hamburg, DE"
    else:
        assert before["place"] is None
    assert http.post(path + "/save", json={"index": 0, "digest": plan["digest"]}).is_success
    saved = career.get_entry(key)
    assert saved["title"] == "Engineer"
    assert saved["metadata"] == metadata | {"location": "Berlin" if place == "Berlin" else location}
    assert http.post(path + "/undo", json={"index": 0}).is_success
    assert career.get_entry(key)["metadata"] == metadata


def test_another_window_cannot_clear_a_newer_decision_or_its_undo(
    http,
    owner_token,
    clis,  # noqa: F811
):
    """Each press names a state read before the other client changed the talk."""
    clis("claude", claude(REPLY))
    path = ask(http)
    http.get(path, headers=STREAM).raise_for_status()
    with httpx.Client(base_url=http.base_url, headers=owner_token["headers"], timeout=5) as other:
        version = other.get(CHAT).json()["version"]
        plan = http.post(path + "/compare", json={"index": 0}).json()
        assert http.post(path + "/save", json={"index": 0, "digest": plan["digest"]}).is_success
        assert other.delete(CHAT, params={"expected_version": version}).status_code == 409
        version = other.get(CHAT).json()["version"]
        assert http.post(path + "/undo", json={"index": 0}).is_success
        assert other.delete(CHAT, params={"expected_version": version}).status_code == 409


def test_the_owner_can_edit_save_skip_and_undo_one_change_at_a_time(app, http, clis):  # noqa: F811
    """A stale comparison or a repeated press cannot write. Only the comparison names records."""
    career = app.state.career
    parent = career_entry(
        career, "Developer", dates={"kind": "single", "start": "2021"}, metadata={"location": []}
    )
    old = highlight(career, parent, "Used SQL", always_include=True)
    line = ITEM | {"kind": "fact", "text": "Wrote SQL queries"}
    rewrite = CHANGE | {"from": ["F1"], "into": [line]}
    wish = CHANGE | {"into": [ITEM | {"kind": "wish", "text": "Day shifts"}]}
    clis("claude", claude(REPLY | {"changes": [rewrite, wish, CHANGE]}))
    path = ask(http)
    stream = http.get(path, headers=STREAM).raise_for_status()
    assert stream.headers["content-type"] == "application/x-ndjson"
    last = json.loads(stream.text.splitlines()[-1])
    person, reply = http.get(CHAT).json()["messages"]
    assert last == reply == http.get(path).json()
    assert http.delete(CHAT, params={"expected_version": 1}).status_code == 409
    assert person["delivered"] and reply["state"] == "complete"
    assert reply["changes"] == [{"status": "pending", "quotes": CHANGE["quotes"]}] * 3
    assert "parts" not in reply and parent not in stream.text and old not in stream.text

    shown = http.post(path + "/compare", json={"index": 0}).raise_for_status().json()
    entry = shown["before"]["entries"][parent]
    assert entry["dates"]["start"] == "2021" and entry["place"] is None
    assert entry["facts"][old]["always_include"] and shown["into"][0]["always_include"]
    assert shown["from"] == ["F1"] and shown["into"][0]["destination"] == parent
    edit = {"index": 0, "edits": [line | {"text": "Used SQL daily"}]}
    assert http.post(path + "/save", json=edit | {"digest": shown["digest"]}).status_code == 409
    updated = http.post(path + "/compare", json=edit).raise_for_status().json()
    decision = edit | {"digest": updated["digest"]}
    assert http.post(path + "/save", json=decision).json() == {"saved": True}
    assert http.post(path + "/save", json=decision).status_code == 409
    assert http.post(path + "/skip", json={"index": 1}).json() == {"skipped": True}
    assert http.delete(CHAT, params={"expected_version": 3}).status_code == 409
    assert http.post(path + "/compare", json={"index": 1}).status_code == 409
    assert http.post(path + "/undo", json={"index": 0}).json() == {"undone": True}
    result = http.get(path).json()
    assert [c["status"] for c in result["changes"]] == ["undone", "skipped", "pending"]
    assert "Used SQL daily" not in json.dumps(result)

    skill = http.post(path + "/compare", json={"index": 2}).json()
    assert http.post(path + "/save", json={"index": 2, "digest": skill["digest"]}).is_success
    assert http.delete(CHAT, params={"expected_version": 0}).status_code == 409
    assert http.delete(CHAT, params={"expected_version": 6}).json()["deleted"]
    assert http.get(path).status_code == 404
    assert http.get(CHAT).json() == {"messages": [], "version": 7, "new_talk": None}
    assert app.state.workspace.db.one("SELECT skills FROM knowledge WHERE kind='skill'") == {
        "skills": '["SQL"]'
    }
    assert http.post(CHAT + "/preview", json=QUESTION | {"expected_version": 7}).json()["allowed"]


def test_signing_out_closes_a_live_stream_before_the_next_snapshot(
    app,
    owner_session,
    http,
    clis,  # noqa: F811
):
    """The owner script can still stop the answer after a browser loses access."""
    clis("claude", {"hang": True})
    path = ask(http)
    cookie = {app.state.auth.cookie: owner_session[0]}
    with httpx.Client(base_url=http.base_url, cookies=cookie, timeout=5) as browser:
        with browser.stream("GET", path, headers=STREAM) as response:
            lines = response.raise_for_status().iter_lines()
            assert json.loads(next(lines))["state"] == "writing"
            app.state.auth.logout()
            assert list(lines) == []
        assert browser.get(path).status_code == 401
    assert http.post(path + "/stop", params={"expected_version": 0}).status_code == 409
    assert http.post(path + "/stop", params={"expected_version": 1}).json()["state"] == "stopped"
    assert http.delete(CHAT, params={"expected_version": 1}).status_code == 409
    until(lambda: not app.state.workspace.helper.answers)


def test_profile_accepts_twenty_thousand_characters_without_cutting_the_talk(app, http, clis):  # noqa: F811
    """A full Profile does not trim the message, and a later one goes without either."""
    clis("claude", claude(REPLY))
    career_entry(app.state.career, "Developer", narrative="Worked on APIs. " * 1600)
    message = "SQL work. " * 1999 + "Last line."
    assert len(message) == 20_000
    body = QUESTION | {"text": message}
    for path in (CHAT, CHAT + "/preview"):
        invalid = (
            body | {"text": message + "x", "account": "test", "digest": "0" * 64}
            if path == CHAT
            else body | {"text": message + "x"}
        )
        assert http.post(path, json=invalid).status_code == 422
    seen = http.post(CHAT + "/preview", json=body).raise_for_status().json()
    assert message in seen["sent"]
    allow(http)
    sent = (
        http.post(CHAT, json=body | {"account": seen["account"], "digest": seen["digest"]})
        .raise_for_status()
        .json()
    )
    http.get(CHAT + "/" + sent["message_id"], headers=STREAM).raise_for_status()
    again = (
        http.post(CHAT + "/preview", json=body | {"expected_version": 2}).raise_for_status().json()
    )
    assert again["sent"].count(message) == 1 and "Worked on APIs" not in again["sent"]


def test_compare_organization_is_one_owner_decision(app, http, clis, agent_token):  # noqa: F811
    """A fresh comparison is required after another window changes an entry."""
    from chai.career import EntryUpdate

    career = app.state.career
    job = career_entry(career, "Developer")
    fact = highlight(career, job, "Maintained maps.")
    other = career_entry(career, "School", kind="education")
    proposal = {
        "quotes": [],
        "entries": [
            {"ref": "E1", "title": "Engineer"},
            {"ref": "new:maps", "kind": "project", "title": "Maps", "job_id": "E1"},
            {"ref": "E2", "title": "College"},
        ],
        "facts": [{"source": "F1", "to": "new:maps"}],
        "skills": [],
        "hide": [],
    }
    clis("claude", claude(REPLY | {"organization": proposal}))
    path = ask(http)
    last = http.get(path, headers=STREAM).raise_for_status().text
    answer = http.get(path).json()
    assert job not in last and answer["organization"]["status"] == "pending"
    assert len(answer["changes"]) == 1
    url = path + "/organization"
    assert http.post(url, headers=agent_token["headers"]).status_code == 403
    plan = http.post(url).raise_for_status().json()
    assert set(plan) == {"rows", "digest", "cv", "pages"}
    assert plan["cv"] is False and plan["pages"] == []
    assert len(plan["rows"]) == 3
    assert {row["key"] for row in plan["rows"] if not row["linked"]} == {other}
    assert career.get_entry(job)["title"] == "Developer"
    save = {"digest": plan["digest"], "omit": [job]}
    assert http.post(url + "/save", json=save).status_code == 422
    career.update_entry(job, EntryUpdate(expected_version=2, title="Designer"))
    save["omit"] = [other]
    assert http.post(url + "/save", json=save).status_code == 409
    fresh = http.post(url).raise_for_status().json()
    assert fresh["rows"][0]["before"]["title"] == "Designer"
    save["digest"] = fresh["digest"]
    assert http.post(url + "/save", json=save, headers=agent_token["headers"]).status_code == 403
    http.post(url + "/save", json=save).raise_for_status()
    assert career.get_entry(other)["title"] == "School"
    assert career.get_entry(job)["title"] == "Engineer"
    assert career.get_highlight(fact)["career_id"] != job
    assert http.get(path).json()["organization"]["status"] == "saved"
    career.update_entry(other, EntryUpdate(expected_version=2, title="Academy"))
    assert http.post(url + "/save", json=save).status_code == 409
    assert http.post(url + "/undo", headers=agent_token["headers"]).status_code == 403
    http.post(url + "/undo").raise_for_status()
    assert career.get_entry(job)["title"] == "Designer"
    assert career.get_highlight(fact)["career_id"] == job
    assert http.get(path).json()["organization"]["status"] == "undone"
    assert career.get_entry(other)["title"] == "Academy"


def test_skip_organization_leaves_the_small_change_open(http, clis):  # noqa: F811
    """A proposal can be declined without affecting the reply's other decisions."""
    block = {
        "quotes": [],
        "entries": [{"ref": "new:work", "kind": "experience", "title": "Pilot"}],
        "facts": [],
        "skills": [],
        "hide": [],
    }
    clis("claude", claude(REPLY | {"organization": block}))
    path = ask(http)
    http.get(path, headers=STREAM).raise_for_status()
    http.post(path + "/organization/skip").raise_for_status()
    reply = http.get(path).json()
    assert reply["organization"]["status"] == "skipped"
    assert reply["changes"][0]["status"] == "pending"
    assert http.post(path + "/organization").status_code == 409
