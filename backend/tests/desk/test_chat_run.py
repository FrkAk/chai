"""One owner's chat over real loopback HTTP, with only the stand-in programs on PATH."""

import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest

from assistant import test_answer
from assistant.test_answer import APPROVED, delta, final, say_yes, server
from assistant.test_cv_run import ACCOUNT, LOGIN
from assistant.test_helper import native, until
from assistant.test_preparation_harness import stream
from chai.assistant import answer, browser
from chai.career import ProfileUpdate
from chai.desk import chat, inputs, second_look
from cli.test_match import FITS, Search, antigravity, claude, clis, counted  # noqa: F401
from desk import test_writing
from desk.test_conversation import talk  # noqa: F401
from desk.test_second_look import said
from preparation_fixtures import PROFILE, career_entry, highlight

DRAFT = "I planned 37 routes."
NUMBERED = f"1 {DRAFT}"
TEXT = f"Read this.\n<draft>{DRAFT}</draft>"
TURN = {
    "provider": "claude",
    "text": "I planned routes. Mara Grünwald\nlea@example.org",
    "question_id": "routes",
}
STREAM = {"accept": "application/x-ndjson"}


@pytest.fixture
def page(app, clis, owner_token):  # noqa: F811
    """A form, CV and ad with contacts in each place the program could see."""
    ws = app.state.workspace
    career = app.state.career
    career.update_profile(ProfileUpdate(expected_version=1, **PROFILE))
    parent = career_entry(
        career,
        "Dispatcher",
        organization="Stadtstern",
        dates={"kind": "single", "start": "2021"},
        narrative="Night work lea@example.org",
    )
    highlight(career, parent, "Planned trips. lea@example.org")
    highlight(career, parent, "Hidden text", visibility="hidden")
    highlight(career, parent, "Unchecked", verified=False)
    career_entry(career, "Ask before using", visibility="ask")
    job = ws.ingest_job({"title": "Route planner", "posting": "City buses. lea@example.org"})
    form = [{"id": "routes", "label": "How many routes? lea@example.org", "max_length": 30}]
    key = ws.create_application({"job_id": job["id"], "questions": form})["id"]
    path = f"/api/v1/applications/{key}/chat"
    clis(
        "claude",
        {"stdout": stream(delta("First"), final(TEXT))},
        login=LOGIN,
        **{NUMBERED: claude({"sentences": [said(1)]})},
    )
    say_yes(ws)
    with (
        native(app) as url,
        httpx.Client(base_url=url, headers=owner_token["headers"], timeout=10) as http,
    ):
        yield SimpleNamespace(http=http, path=path, ws=ws, clis=clis, key=key, career=career)


def press(page, **changes):
    """Use only the last version and the identity returned by the preview."""
    http, path = page.http, page.path
    question = TURN | changes | {"expected_version": http.get(path).json()["version"]}
    shown = http.post(path + "/preview", json=question).raise_for_status().json()
    return shown, question | {"account": shown["account"], "digest": shown["digest"]}


def send(page, body):
    """Start a turn and name its independently readable answer."""
    response = page.http.post(page.path, json=body)
    assert response.status_code == 202, response.text
    return page.path + "/" + response.json()["message_id"]


def finished(page, url):
    """Wait for the last snapshot on the HTTP stream."""
    response = page.http.get(url, headers=STREAM).raise_for_status()
    assert response.headers["content-type"] == "application/x-ndjson"
    return json.loads(response.text.splitlines()[-1])


def test_antigravity_checks_a_draft_and_a_new_tool_asks_nothing(page, tmp_path):
    """A tool server added after the preview does not see that message. The next press sends."""
    page.clis("antigravity", antigravity(TEXT), **{NUMBERED: antigravity({"sentences": [said(1)]})})
    login = page.http.get("/api/v1/ai").json()["antigravity"]
    shown, body = press(page, provider="antigravity")
    assert shown["account"]["login_version"] == login["login_version"]
    result = finished(page, send(page, body))
    assert result["parts"][1]["checked_by"] == "antigravity"
    shown, body = press(page, provider="antigravity", text="What else?")
    assert shown["allowed"]
    root = tmp_path / ".gemini/config"
    root.mkdir(parents=True)
    (root / "mcp_config.json").write_text('{"mcpServers":{"notes":{}}}')
    assert finished(page, send(page, body))["code"] == "account_changed"
    assert len(page.clis.runs("antigravity")) == 2
    shown, body = press(page, provider="antigravity", text="What else?")
    assert shown["allowed"] and finished(page, send(page, body))["state"] == "complete"


def test_one_yes_covers_every_message_and_contacts_stay_out(page):
    """Without it nothing goes, also not to a caller that says so itself. A second message includes the history, with contacts and private facts left out."""
    http, path = page.http, page.path
    assert "Night work" not in press(page)[0]["sent"]
    with page.ws.db.transaction() as conn:
        shown, _ = inputs.preview(conn, page.key, "en", [])
        inputs.remember(conn, [item | {"goes": True} for item in shown["in_short"]])
    shown, body = press(page)
    assert shown["allowed"] and shown["account"] == ACCOUNT
    assert (shown["model"], shown["effort"]) == ("opus", "medium")
    for hidden in [ACCOUNT, "Mara", "Grünwald", "Hidden text", "Unchecked", "Ask before using"]:
        assert hidden not in shown["sent"]
    for word in [
        "Night work",
        "City buses",
        "Planned trips",
        "How many routes?",
        "I planned routes.",
    ]:
        assert word in shown["sent"]
    page.ws.set_settings("harnesses", {})
    assert not press(page)[0]["allowed"]
    assert http.post(path, json=body).json()["error"]["code"] == "permission"
    assert http.post(path, json=body | {"allow": True}).status_code == 422
    say_yes(page.ws)
    assert http.post(path, json=body | {"text": "Changed"}).status_code == 409
    url = send(page, body)
    assert http.post(path, json=body).status_code == 409
    answer = finished(page, url)
    assert answer["state"] == "complete", answer
    draft = answer["parts"][1]
    assert draft["text"] == DRAFT and draft["length"] == len(DRAFT) and not draft["over"]
    assert draft["looked"] and draft["marks"][0]["text"] == DRAFT
    assert draft["checked_by"] == "claude"
    assert draft["marks"][0]["why"] == "Nobody said this."
    [seen, check] = [run for run in page.clis.runs("claude") if run["prompt"]]
    assert seen["prompt"] == shown["sent"]
    assert seen["argv"][-4:] == ["--model", "opus", "--effort", "medium"]
    assert DRAFT in check["prompt"] and "Night work" in check["prompt"]
    assert ACCOUNT not in check["prompt"] and "City buses" not in check["prompt"]
    assert "Night work" in shown["second_look"] and "--json-schema" in check["argv"]
    assert check["prompt"] == shown["second_look"].replace("(the last complete draft)", DRAFT)
    assert check["env"]["CLAUDE_CODE_DISABLE_ATTACHMENTS"] == "1"
    assert counted(page.ws, "chat")["claude"]["output_tokens"] == 68
    read = http.get(path).json()
    assert read["messages"][1] == answer and read["messages"][0]["text"] == TURN["text"]
    assert [row["number"] for row in read["messages"]] == [1, 2]
    keep = {"message_id": answer["id"], "part": 1, "question_id": "routes", "expected_version": 1}
    saved = http.post(path + "/keep", json=keep).raise_for_status().json()
    assert saved["answers"] == {"routes": DRAFT} and saved["stage"] == "shortlisted"
    assert http.get(path).json()["kept"] == {"routes": {"message_id": answer["id"], "part": 1}}
    previous, old_turn = press(page, text="Shorter?")
    assert previous["allowed"]
    http.patch(
        "/api/v1/preparation", json={"provider": "claude", "model": "sonnet"}
    ).raise_for_status()
    assert http.post(path, json=old_turn).status_code == 409
    again, next_body = press(page, text="Shorter?")
    assert again["allowed"] and again["model"] == "sonnet"
    assert (
        again["sent"].count(DRAFT) == 1
        and DRAFT not in again["second_look"]
        and ACCOUNT not in again["sent"]
    )
    assert finished(page, send(page, next_body))["state"] == "complete"
    _, old = press(page)
    career_entry(page.career, "New checked skill", kind="skill")
    assert http.post(path, json=old).status_code == 409
    assert press(page)[0]["allowed"]
    records = page.ws.db.all("SELECT payload FROM events")
    assert not any(word in str(records) for word in [ACCOUNT, DRAFT, "Night work", "I planned"])


def test_the_writing_rules_go(page):
    """Those for a CV stay here, and no rule carries a contact out."""
    rules = [
        {"text": "No dashes. lea@example.org", "scope": "all"},
        {"text": "Say who I am first.", "scope": "letter"},
        {"text": "Two pages.", "scope": "cv"},
    ]
    page.http.put(
        "/api/v1/preferences/writing", json={"expected_version": 0, "items": rules}
    ).raise_for_status()
    shown, _ = press(page)
    assert "about: \n- No dashes.\n- Letters: Say who I am first.\n" in shown["sent"]
    assert "Two pages." not in shown["sent"] and "No dashes." not in shown["second_look"]


def test_another_sign_in_needs_another_yes_and_the_old_one_cannot_send(page):
    """Changing accounts between preview and release sends no text."""
    shown, body = press(page)
    login = {"stdout": [LOGIN["stdout"][0].replace(ACCOUNT, "max@example.org")]}
    page.clis("claude", {"stdout": stream(final(TEXT))}, login=login)
    failed = finished(page, send(page, body))
    assert failed["state"] == "failed" and failed["code"] == "account_changed"
    assert "account changed" in failed["message"]
    assert not any(run["prompt"] for run in page.clis.runs("claude"))
    other, next_body = press(page)
    assert not other["allowed"] and other["account"] != shown["account"]
    assert page.http.post(page.path, json=next_body).json()["error"]["code"] == "permission"


def test_codex_uses_the_previewed_workspace_and_the_chosen_model(page, monkeypatch):
    """Even another workspace with the same account name needs its own permission."""
    server(page, "ordinary")
    shown, _ = press(page, provider="codex")
    assert shown["account"] == APPROVED
    assert (shown["model"], shown["effort"]) == ("gpt-6.2-sol", "medium")
    page.http.patch(
        "/api/v1/preparation", json={"provider": "codex", "model": "sample", "effort": "low"}
    ).raise_for_status()
    shown, body = press(page, provider="codex")
    monkeypatch.setattr(test_answer, "QUESTION", shown["sent"])
    server(page, "draft")
    answer = finished(page, send(page, body))
    assert answer["state"] == "complete", answer
    assert answer["parts"][0]["looked"] and answer["parts"][0]["marks"] == []
    assert answer["parts"][0]["checked_by"] == "codex"
    assert counted(page.ws, "chat")["codex"]["runs"] == 2
    assert press(page, provider="codex")[0]["allowed"]
    server(page, "other_workspace")
    assert not press(page, provider="codex")[0]["allowed"]


def pause(page):
    """Let the service read a whole draft before the stand-in finishes its answer."""
    program = f"""#!{sys.executable}
import sys,time
from pathlib import Path
if "--version" in sys.argv:
    sys.exit()
if "status" in sys.argv:
    print({LOGIN["stdout"][0]!r})
    sys.exit()
sys.stdin.read()
print({json.dumps(delta(TEXT))!r},flush=True)
while not Path(sys.argv[0]).with_suffix(".go").exists():
    time.sleep(.02)
print({json.dumps(final(TEXT + " Late."))!r})
"""
    (page.clis.folder / "claude").write_text(program)
    _, body = press(page)
    url = send(page, body)
    with page.http.stream("GET", url, headers=STREAM) as response:
        for line in response.iter_lines():
            item = json.loads(line)
            if item["parts"]:
                assert item["state"] == "writing" and "marks" not in item["parts"][1]
                return url, item
    pytest.fail("No partial answer")


@pytest.mark.parametrize("end", ["stop", "clear", "change", "sent", "model", "facts", "pause"])
def test_a_reload_sees_the_answer_and_late_words_cannot_replace_it(page, end):
    """A closed connection does not stop the run, and a second window cannot start one."""
    http, path = page.http, page.path
    url, item = pause(page)
    assert http.get(path).json()["messages"][-1] == item
    busy = http.post(path + "/preview", json=TURN | {"expected_version": 1})
    assert busy.json()["code"] == "busy" and busy.json()["sent"]
    assert (
        http.post(
            path,
            json=TURN
            | {"expected_version": 1, "digest": busy.json()["digest"], "account": ACCOUNT},
        ).json()["error"]["code"]
        == "busy"
    )
    keep = {"message_id": item["id"], "part": 1, "expected_version": 1, "question_id": "routes"}
    assert http.post(path + "/keep", json=keep).status_code == 409
    if end == "stop":
        stopped = http.post(url + "/stop", params={"expected_version": 1}).raise_for_status().json()
        assert stopped["state"] == "stopped" and stopped["parts"] == item["parts"]
    elif end == "clear":
        http.delete(path, params={"expected_version": 1}).raise_for_status()
    elif end == "sent":
        page.ws.update_application(page.key, {"stage": "applied", "expected_version": 1})
    elif end == "model":
        http.patch(
            "/api/v1/preparation", json={"provider": "claude", "model": "sonnet"}
        ).raise_for_status()
    elif end == "facts":
        career_entry(page.career, "New checked skill", kind="skill")
    elif end == "pause":
        page.ws.discovery.set_automation(True)
    else:
        page.ws.db.execute("UPDATE jobs SET posting='A different ad'")
    (page.clis.folder / "claude.go").touch()
    until(lambda: not page.ws.helper.answers)
    read = http.get(path).json()
    if end == "clear":
        assert not read["messages"] and http.get(url).status_code == 404
        return
    last = read["messages"][-1]
    assert last["state"] == "stopped" and "Late." not in str(last)
    if end == "sent":
        assert read["read_only"] and last["parts"] == item["parts"]
        shown = http.post(path + "/preview", json=TURN | {"expected_version": 1}).json()
        assert shown["code"] == "sent" and shown["sent"]
        assert http.post(path + "/keep", json=keep).json()["error"]["code"] == "sent"
        assert http.delete(path, params={"expected_version": 1}).status_code == 409
    elif end == "pause":
        assert last["parts"] == item["parts"] and "automation" in last["message"]
    elif end in ("change", "model", "facts"):
        assert last["parts"] == item["parts"] and "changed" in last["message"]


def test_only_one_of_two_windows_can_send_the_same_preview(page):
    """Both windows have the same version, but only one turn is reserved."""
    _, body = press(page)
    with ThreadPoolExecutor(max_workers=2) as pool:
        sends = [pool.submit(page.http.post, page.path, json=body) for _ in range(2)]
        responses = sorted((s.result(timeout=12) for s in sends), key=lambda r: r.status_code)
    assert [r.status_code for r in responses] == [202, 409]
    finished(page, page.path + "/" + responses[0].json()["message_id"])
    assert len(page.http.get(page.path).json()["messages"]) == 2


@pytest.mark.parametrize("delete", [False, True])
def test_a_late_answer_cannot_recreate_or_overwrite_a_talk(page, delete):
    """Clear then send right away, or remove the application while its answer streams."""
    url, _ = pause(page)
    if delete:
        page.ws.delete_application(page.key, 1)
    else:
        page.http.delete(page.path, params={"expected_version": 1}).raise_for_status()
        shown, new = press(page, text="Different")
        assert "I planned routes." not in shown["sent"]
        second = send(page, new)
    (page.clis.folder / "claude.go").touch()
    until(lambda: not page.ws.helper.answers)
    assert page.http.get(url).status_code == 404
    if delete:
        assert not page.ws.db.one("SELECT 1 FROM chat_messages")
    else:
        person, reply = page.http.get(page.path).json()["messages"]
        assert person["text"] == "Different" and second.endswith(reply["id"])
        assert [person["number"], reply["number"]] == [1, 2]


def test_the_thirtieth_message_is_the_last_until_a_fresh_start(page):
    """A full talk can still be read and cleared."""
    http, path = page.http, page.path
    with page.ws.db.transaction() as conn:
        conn.execute("INSERT INTO chats(application_id) VALUES(?)", (page.key,))
        conn.executemany(
            "INSERT INTO chat_messages(id,application_id,number,by,text,as_sent,state,created_at,provider,model,delivered)"
            " VALUES(?,?,?,?,'Hello','Hello','complete','now','claude','sonnet',1)",
            [(str(n), page.key, n, "person" if n % 2 else "chai") for n in range(1, 59)],
        )
    _, body = press(page)
    assert finished(page, send(page, body))["number"] == 60
    full, body = press(page)
    assert full["code"] == "chat_full" and full["sent"]
    assert http.post(path, json=body).json()["error"]["code"] == "chat_full"
    http.delete(path, params={"expected_version": 2}).raise_for_status()
    assert not press(page)[0]["code"]
    assert (
        http.post(
            path + "/preview", json=TURN | {"expected_version": 3, "text": "x" * 2001}
        ).status_code
        == 422
    )


def test_a_profile_edit_does_not_put_a_removed_name_back_in_the_history(page):
    """Contacts on both sides stay out, including when a draft is checked again."""
    page.clis(
        "claude",
        {"stdout": stream(final("Hello Mara Grünwald. <draft>Mara Grünwald</draft>"))},
        login=LOGIN,
    )
    _, body = press(page)
    finished(page, send(page, body))
    page.career.update_profile(ProfileUpdate(expected_version=2, name="Alex Example"))
    shown, _ = press(page, text="Shorter? Mara Grünwald")
    assert "Grünwald" not in shown["sent"] + shown["second_look"]
    assert all(
        "Grünwald" not in row["as_sent"]
        for row in page.ws.db.all("SELECT as_sent FROM chat_messages")
    )
    last = page.http.get(page.path).json()["messages"][-1]
    check = {"provider": "claude", "expected_version": 1, "message_id": last["id"], "part": 1}
    assert page.http.post(page.path + "/preview", json=check).status_code == 409


@pytest.mark.parametrize(
    "reason", ["missing", "too_long", "contacts", "address", "stop", "malformed"]
)
def test_a_draft_without_a_second_look_keeps_its_warning(page, reason):
    """Only the last complete draft can cost a second call. No third call follows a failure."""
    text = {
        "too_long": "a" * 2001,
        "contacts": "+49 151\n23456789",
        "address": "Fiktiver Straße 12, 80331 Munich",
    }.get(reason, DRAFT)
    full = f"<draft>First draft.</draft>Then<draft>{text}</draft><draft>Not done"
    reply = {"stdout": []} if reason == "missing" else claude({"sentences": 7})
    if reason == "stop":
        reply = {"hang": True}
    page.clis(
        "claude",
        {"stdout": stream(final(full))},
        login=LOGIN,
        **{NUMBERED: reply},
    )
    shown, body = press(page)
    assert "Night work" not in shown["second_look"]
    url = send(page, body)
    http = page.http
    if reason == "stop":
        until(lambda: (page.clis.folder / "claude.pids").exists())
        checking = http.get(url).json()
        assert checking["parts"][2]["checking"] and not checking["parts"][2]["looked"]
        assert checking["parts"][2].get("checked_by") is None
        assert not checking["parts"][0].get("checking")
        assert checking["state"] == "complete" and checking["parts"][2]["marks"] == []
        keep = {
            "message_id": checking["id"],
            "part": 2,
            "question_id": "routes",
            "expected_version": 1,
        }
        assert http.post(page.path + "/keep", json=keep).status_code == 409
        http.post(url + "/stop", params={"expected_version": 1}).raise_for_status()
        until(lambda: not page.ws.helper.answers)
    answer = finished(page, url)
    draft = answer["parts"][2]
    assert draft["text"] == text and not draft.get("checking") and not draft["looked"]
    assert not answer["parts"][0].get("looked")
    assert all(part.get("checked_by") is None for part in answer["parts"])
    assert answer["state"] == "complete" and draft["look_reason"]
    keep = {"message_id": answer["id"], "part": 2, "label": "New question", "expected_version": 1}
    saved = http.post(page.path + "/keep", json=keep).raise_for_status().json()
    qid = saved["questions"][-1]["id"]
    assert saved["answers"][qid] == text
    kept = http.get(page.path).json()["kept"]
    assert kept == {qid: {"message_id": answer["id"], "part": 2}}
    if reason in ("too_long", "contacts", "address"):
        retry = {"expected_version": 1, "message_id": answer["id"], "part": 2, "provider": "claude"}
        assert http.post(page.path + "/preview", json=retry).status_code == 409
    runs = [run["prompt"] for run in page.clis.runs("claude") if run["prompt"]]
    if reason in ("too_long", "contacts", "address"):
        assert runs == [shown["sent"]]
    else:
        assert len(runs) == 2 and text in runs[1] and "First draft." not in runs[1]


@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_profile_address_and_wrapped_phone_stay_out_of_both_calls(page, provider, monkeypatch):
    """The ad, label, options, facts and message all pass the same contact filter."""
    private = (
        "Fiktiver Straße 12, 80331 Munich, +49 151 234\n56789 Work, 0151-234-56789, "
        "Kieselweg 8, 80331 München, +49 151\n23456789, https://example.org/me, "
        "Mara Grünwald, Lena Gross, lena.gross@\nexample.org, example.org/my-\nprofile"
    )
    page.career.update_profile(
        ProfileUpdate(
            expected_version=2,
            location="Munich",
            phone="+4915123456789",
            name="Lena Groß",
            email="lena.gross@example.org",
            links=[{"label": "Profile", "url": "https://example.org/my-profile"}],
        )
    )
    form = [
        {
            "id": "routes",
            "label": "Which route? " + private,
            "type": "choice",
            "options": ["Here " + private, "There"],
        }
    ]
    page.ws.update_application(page.key, {"expected_version": 1, "questions": form})
    with page.ws.db.transaction() as conn:
        conn.execute(
            "UPDATE knowledge SET narrative=? WHERE narrative<>''", ("Night work " + private,)
        )
        conn.execute("UPDATE jobs SET posting=?", ("Bus routes " + private,))
        shown, _ = inputs.preview(conn, page.key, "en", [])
        inputs.remember(conn, [item | {"goes": True} for item in shown["in_short"]])
    if provider == "codex":
        page.http.patch(
            "/api/v1/preparation", json={"provider": "codex", "model": "sample", "effort": "low"}
        ).raise_for_status()
        server(page, "ordinary")
    shown, body = press(page, text="Here too " + private, provider=provider)
    if provider == "codex":
        monkeypatch.setattr(test_answer, "QUESTION", shown["sent"])
        received = server(page, "draft")
    reply = finished(page, send(page, body))
    assert (
        reply["state"] == "complete" and page.http.get(page.path).json()["messages"][0]["delivered"]
    )
    if provider == "codex":
        prompts = [
            msg["params"]["input"][0]["text"]
            for msg in map(json.loads, received.read_text().splitlines())
            if msg["method"] == "turn/start"
        ]
    else:
        prompts = [r["prompt"] for r in page.clis.runs("claude") if r["prompt"]]
    assert len(prompts) == 2 and prompts[0] == shown["sent"]
    for prompt in prompts:
        assert "Night work" in prompt and "Here too" in prompt and "Which route?" in prompt
        for word in (
            "Fiktiver",
            "Kieselweg",
            "80331",
            "56789",
            "+49",
            "example.org",
            "Mara",
            "Grünwald",
            "Lena",
            "Gross",
            "lena",
            "my-profile",
        ):
            assert word not in prompt
    history = page.http.get(page.path).json()["messages"][0]["as_sent"]
    assert "56789" not in history and "Fiktiver" not in history


@pytest.mark.parametrize(
    "login",
    [
        {"stdout": ['{"authMethod":"none"}']},
        {"stdout": [LOGIN["stdout"][0].replace(ACCOUNT, "other@example.org")]},
    ],
)
def test_retry_replaces_the_unreleased_pair_and_never_replays_it(page, login):
    """An unrelated question carries no unreleased words, even with the original account."""
    http, path = page.http, page.path
    _, body = press(page)
    page.clis("claude", {}, login=login)
    failed = finished(page, send(page, body))
    assert failed["state"] == "failed"
    person, _ = http.get(path).json()["messages"]
    assert person["text"] == TURN["text"] and person["delivered"] is False
    if failed["code"] == "signed_out":
        shown, _ = press(page, text="Different")
        assert shown["code"] == "signed_out" and shown["sent"] and shown["account"] is None
    page.clis("claude", {"stdout": stream(final("Only this."))}, login=LOGIN)
    other, body = press(page, text="Different")
    assert other["allowed"] and "I planned routes." not in other["sent"] + other["second_look"]
    assert finished(page, send(page, body))["state"] == "complete"
    retry, body = press(page, retry_id=person["id"])
    assert (
        retry["sent"].count("I planned routes.")
        == retry["second_look"].count("I planned routes.")
        == 1
    )
    assert finished(page, send(page, body))["state"] == "complete"
    assert http.post(path, json=body).status_code == 409
    rows = http.get(path).json()["messages"]
    assert len(rows) == 4 and rows[-2]["id"] == person["id"] and rows[-2]["delivered"]
    assert all(row["id"] != failed["id"] for row in rows)
    assert (
        sum(r["prompt"].count("I planned routes.") for r in page.clis.runs("claude") if r["prompt"])
        == 1
    )


def test_taking_the_yes_back_stops_the_second_look_and_keeps_the_answer(page):
    """What was on its way arrives. Nothing more goes."""
    url, _ = pause(page)
    page.http.patch("/api/v1/ai", json={"provider": "claude", "allowed": False}).raise_for_status()
    (page.clis.folder / "claude.go").touch()
    until(lambda: not page.ws.helper.answers)
    last = page.http.get(url).json()
    assert last["state"] == "complete" and not last["parts"][1]["looked"]
    assert "allowed" in last["parts"][1]["look_reason"]


def test_quota_after_release_is_not_an_unsent_message(page):
    """Delivery follows the completed write, even if the answer fails."""
    page.clis(
        "claude",
        {
            "stdout": stream(
                delta("Only"), test_answer.result(is_error=True, api_error_status=429)
            ),
            "exit": 1,
        },
        login=LOGIN,
    )
    _, body = press(page)
    assert finished(page, send(page, body))["code"] == "pending_quota"
    assert page.http.get(page.path).json()["messages"][0]["delivered"]
    assert "I planned routes." in press(page, text="More?")[0]["sent"]


def test_look_again_checks_a_kept_draft_and_an_edited_answer_is_no_longer_that_draft(page):
    """Undo brings the link back, Look again reads that draft, and deleting the talk ends it."""
    http, path = page.http, page.path
    page.clis(
        "claude",
        {"stdout": stream(final(TEXT))},
        login=LOGIN,
        **{NUMBERED: claude({"sentences": 7})},
    )
    _, body = press(page)
    url = send(page, body)
    msg = finished(page, url)
    keep = {"message_id": msg["id"], "part": 1, "question_id": "routes", "expected_version": 1}
    saved = http.post(path + "/keep", json=keep).raise_for_status().json()
    kept = {"routes": {"message_id": msg["id"], "part": 1}}
    assert http.get(path).json()["kept"] == kept
    edit = {"answers": {"routes": "New words."}, "expected_version": saved["version"]}
    edited = page.ws.update_application(page.key, edit)
    assert not http.get(path).json()["kept"]
    undo = {"answers": saved["answers"], "expected_version": edited["version"]}
    page.ws.update_application(page.key, undo)
    assert http.get(path).json()["kept"] == kept
    page.clis("claude", claude({"sentences": [said(1)]}), login=LOGIN)
    retry = {"message_id": msg["id"], "part": 1, "provider": "claude", "expected_version": 1}
    preview = http.post(path + "/preview", json=retry).raise_for_status().json()
    assert preview["allowed"] and not preview["sent"] and DRAFT in preview["second_look"]
    retry.update(account=preview["account"], digest=preview["digest"])
    assert http.post(path + "/recheck", json=retry | {"part": 0}).status_code == 409
    started = http.post(path + "/recheck", json=retry).raise_for_status().json()
    assert started == {"message_id": msg["id"], "version": 2}
    assert http.post(path + "/recheck", json=retry).status_code == 409
    draft = finished(page, url)["parts"][1]
    assert draft["looked"] and draft["text"] == DRAFT and draft["marks"][0]["why"]
    prompts = [r["prompt"] for r in page.clis.runs("claude") if r["prompt"]]
    assert len(prompts) == 3 and prompts[-1] == preview["second_look"]
    http.delete(path, params={"expected_version": 2}).raise_for_status()
    assert not http.get(path).json()["kept"]
    assert page.ws.get_application(page.key)["answers"] == saved["answers"]


def test_look_again_names_the_checker_even_when_another_harness_wrote_the_draft(page):
    """The harness that completed the second read can differ from the original writer."""
    page.clis("claude", {"stdout": stream(final("<draft>My draft.</draft>"))}, login=LOGIN)
    _, body = press(page)
    url = send(page, body)
    original = finished(page, url)
    assert not original["parts"][0]["looked"]
    server(page, "draft")
    page.http.patch(
        "/api/v1/preparation", json={"provider": "codex", "model": "sample", "effort": "low"}
    ).raise_for_status()
    _, retry = press(
        page, provider="codex", text="", question_id=None, message_id=original["id"], part=0
    )
    page.http.post(page.path + "/recheck", json=retry).raise_for_status()
    checked = finished(page, url)
    assert checked["provider"] == "claude"
    assert checked["parts"][0]["looked"] and checked["parts"][0]["checked_by"] == "codex"


@pytest.mark.parametrize("text", ["Tell me about the routes.", ""])
def test_stop_before_release_allows_the_same_question_once(page, monkeypatch, text):
    """Stop while checking permission, before the program could have received anything."""
    entered, resume = threading.Event(), threading.Event()
    allowed = answer._allowed

    def wait(ws, request, check=None, ready=False):
        """Hold the first run outside its transaction while the owner stops it."""
        if check and not entered.is_set():
            entered.set()
            assert resume.wait(10)
        return allowed(ws, request, check, ready)

    monkeypatch.setattr(answer, "_allowed", wait)
    _, body = press(page, text=text)
    url = send(page, body)
    try:
        assert entered.wait(10)
        page.http.post(url + "/stop", params={"expected_version": 1}).raise_for_status()
        person, reply = page.http.get(page.path).json()["messages"]
        assert reply["state"] == "stopped" and person["delivered"] is False
        _, retry = press(page, text=text, retry_id=person["id"])
    finally:
        resume.set()
    until(lambda: not page.ws.helper.answers)
    assert finished(page, send(page, retry))["state"] == "complete"
    person, reply = page.http.get(page.path).json()["messages"]
    assert person["delivered"] and reply["state"] == "complete"
    assert len([r for r in page.clis.runs("claude") if r["prompt"]]) == 2


def test_stopping_before_delivery_is_recorded_cannot_offer_a_duplicate(page, monkeypatch):
    """The program has the text, but its started acknowledgment has not committed yet."""
    http, path = page.http, page.path
    entered, resume = threading.Event(), threading.Event()
    execute = page.ws.db.execute

    def hold(sql, *args):
        """Pause just the delivery write, outside the transaction."""
        if "SET delivered=1" in sql:
            entered.set()
            assert resume.wait(10)
        return execute(sql, *args)

    monkeypatch.setattr(page.ws.db, "execute", hold)
    _, body = press(page)
    url = send(page, body)
    try:
        assert entered.wait(10)
        stopped = http.post(url + "/stop", params={"expected_version": 1}).raise_for_status().json()
        assert stopped["state"] == "stopped"
        person = http.get(path).json()["messages"][0]
        assert person["delivered"] is None
        retry = TURN | {"expected_version": 1, "retry_id": person["id"]}
        assert http.post(path + "/preview", json=retry).status_code == 409
        assert http.post(path, json=body | retry).status_code == 409
    finally:
        resume.set()
    until(lambda: not page.ws.helper.answers)
    assert http.get(path).json()["messages"][0]["delivered"] is True
    assert http.post(path + "/preview", json=retry).status_code == 409
    assert len(http.get(path).json()["messages"]) == 2


def test_recheck_uses_the_new_facts_and_limit_and_stop_names_one_attempt(page):
    """The new facts go along, and the new limit counts while the second look is still working."""
    http, path = page.http, page.path
    page.clis(
        "claude",
        {"stdout": stream(final(TEXT))},
        login=LOGIN,
        **{NUMBERED: claude({"sentences": 7})},
    )
    _, body = press(page)
    url = send(page, body)
    first = finished(page, url)
    assert not first["parts"][1]["looked"] and not first["parts"][1]["over"]
    parent = career_entry(page.career, "Dispatch lead", organization="Town Fleet")
    highlight(page.career, parent, DRAFT)
    page.ws.update_application(
        page.key,
        {
            "expected_version": 1,
            "questions": [{"id": "routes", "label": "How many routes?", "max_length": 12}],
        },
    )
    page.clis("claude", {"hang": True}, login=LOGIN)
    retry = {"provider": "claude", "expected_version": 1, "message_id": first["id"], "part": 1}
    shown = http.post(path + "/preview", json=retry).raise_for_status().json()
    assert DRAFT in shown["second_look"]
    http.post(
        path + "/recheck",
        json=retry | {"account": shown["account"], "digest": shown["digest"]},
    ).raise_for_status()
    try:
        assert http.post(url + "/stop", params={"expected_version": 1}).status_code == 409
        part = http.get(url).json()["parts"][1]
        assert part["checking"] and part["marks"] == [] and part["over"] == 8
    finally:
        http.post(url + "/stop", params={"expected_version": 2}).raise_for_status()
    until(lambda: not page.ws.helper.answers)
    page.clis("claude", claude({"sentences": []}), login=LOGIN)
    retry["expected_version"] = 2
    shown = http.post(path + "/preview", json=retry).raise_for_status().json()
    retry.update(account=shown["account"], digest=shown["digest"])
    yes = page.ws.get_settings("harnesses")["data"]
    page.ws.set_settings("harnesses", {})
    assert http.post(path + "/recheck", json=retry).json()["error"]["code"] == "permission"
    page.ws.set_settings("harnesses", yes)
    http.post(path + "/recheck", json=retry).raise_for_status()
    part = finished(page, url)["parts"][1]
    assert part["looked"] and part["marks"] == [] and part["over"] == 8
    keep = {"message_id": first["id"], "part": 1, "question_id": "routes", "expected_version": 2}
    assert http.post(path + "/keep", json=keep).json()["error"]["code"] == "answer_length"


def test_a_form_question_alone_starts_in_the_language_of_the_checked_facts(
    page, tmp_path, monkeypatch
):
    """Both prompts refer to the checked facts."""
    template = tmp_path / "language.txt"
    template.write_text("{language}")
    monkeypatch.setattr(chat, "QUESTION", template)
    monkeypatch.setattr(second_look, "QUESTION", template)
    shown, _ = press(page, text="")
    assert shown["sent"] == shown["second_look"] == "the language of the person's checked facts"


def test_recheck_after_restart_uses_only_the_new_request(app, talk, clis, owner_token):  # noqa: F811
    """A stopped check releases nothing on startup. A new check sees only its own sources."""
    ws, key, _ = talk
    path = f"/api/v1/applications/{key}/chat"
    draft = "I planned routes. I led dispatch."
    part = {"kind": "draft", "complete": True, "text": draft, "looked": False, "marks": []}
    ws.db.execute(
        "UPDATE chat_messages SET text='I planned routes.', as_sent='I planned routes.', delivered=1 WHERE id='a'"
    )
    reply = f"<draft>{draft}</draft>"
    ws.db.execute(
        "UPDATE chat_messages SET state='complete', text=?, as_sent=?, parts=?, checking=0 WHERE id='b'",
        (reply, reply, json.dumps([part])),
    )
    clis("claude", claude({"sentences": [said(2)]}), login=LOGIN)
    say_yes(ws)
    with (
        native(app) as url,
        httpx.Client(base_url=url, headers=owner_token["headers"], timeout=10) as http,
    ):
        stored = http.get(path).raise_for_status().json()
        assert not stored["messages"][1]["parts"][0]["checking"]
        assert not any(run["prompt"] for run in clis.runs("claude"))
        body = {
            "provider": "claude",
            "expected_version": stored["version"],
            "message_id": "b",
            "part": 0,
        }
        shown = http.post(path + "/preview", json=body).raise_for_status().json()
        body.update(digest=shown["digest"], account=shown["account"])
        http.post(path + "/recheck", json=body).raise_for_status()
        stream = http.get(path + "/b", headers=STREAM).raise_for_status()
        result = json.loads(stream.text.splitlines()[-1])["parts"][0]
    [sent] = [run["prompt"] for run in clis.runs("claude") if run["prompt"]]
    assert sent == shown["second_look"]
    assert result["looked"] and [mark["text"] for mark in result["marks"]] == ["I led dispatch."]


def test_the_job_checks_go_on_beside_an_answer_and_a_cv(page, app, owner_token, monkeypatch):
    """While two runs that the person started hang, job after job is handed out and checked."""
    monkeypatch.setattr(browser, "blocked", lambda: None)
    page.clis("claude", {"hang": True}, Ahorn=claude(FITS), Birke=claude(FITS))
    say_yes(page.ws, test_answer.test_match.ACCOUNT)
    at_work = page.ws.helper.running
    send(page, press(page)[1])
    cv = f"/api/v1/applications/{page.key}/cv"
    page.http.post(cv, json=test_writing.press(page.http, cv)[1]).raise_for_status()
    until(lambda: set(at_work) == {"chat", "make_cv"})
    search = Search(app, str(page.http.base_url), owner_token["headers"])
    search.allow()
    for name in ("Ahorn", "Birke"):
        job = search.add(name)
        until(lambda job=job: search.verdict(job))
    assert set(at_work) == {"chat", "make_cv"}
    assert page.http.get("/api/v1/matching").json()["progress"]["checked_today"] == 2
