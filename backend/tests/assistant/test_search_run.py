"""One permitted request for searches: the native service, real processes and fake programs."""

import json
import os
import signal
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

from answers import agreed
from assistant.test_cv_run import ACCOUNT, CODEX, LOGIN, UNSEEN, stopped
from assistant.test_helper import (
    children,
    finish_during_read,
    hanging,
    native,
    read_at_start,
    start,
    until,
)
from assistant.test_preparation_harness import failed_turn, items, result, stream
from chai.assistant import search_run
from chai.career.preferences import PreferencesUpdate
from chai.home import chai_home
from chai.jobs import search_proposal
from chai.web.app import create_app
from cli.test_cli import closed_port
from cli.test_match import UNREPORTED, USED, antigravity, claude, clis, codex, counted, fill_plan  # noqa: F401
from preparation_fixtures import career_entry
from proposal_fixtures import PEOPLE, describe, search, searches

PATH = "/api/v1/sources/proposal"
CHOSEN = {"provider": "claude", "model": "opus", "effort": "low"}
ANSWER = searches(
    search("Pflegefachkraft"),
    search("Pflegeberater", because="weil du Angehörige gern berätst"),
    search("Case Manager Pflege"),
    near=["Krankenschwester", "x" * 81, "someone@example.org", " Krankenschwester ", "Nurse"],
)


@pytest.fixture
def nurse(app, clis, owner_token):  # noqa: F811
    """Marta, who looks for part-time work in Kassel, with a program that answers well."""
    describe(app, PEOPLE["nurse"])
    clis("claude", claude(ANSWER), login=LOGIN)
    clis("codex", {"stdout": codex(ANSWER)["stdout"]}, login=CODEX)
    clis("antigravity", antigravity(ANSWER))
    return clis


@pytest.fixture
def http(app, nurse, owner_token):
    """The owner at a native service."""
    with (
        native(app) as url,
        httpx.Client(base_url=url, headers=owner_token["headers"], timeout=20) as client,
    ):
        yield client


def allow(http, provider="claude", **changes):
    """Read the text and make the body that allows it once."""
    shown = http.get(PATH + "/preview").raise_for_status().json()
    assert shown["blocked"] is None
    chosen = http.get("/api/v1/preparation").raise_for_status().json()
    login = http.get("/api/v1/ai").raise_for_status().json()[provider]
    body = {
        "provider": provider,
        "account": login["account"],
        "login_version": login.get("login_version"),
        "model": chosen["models"][provider] or chosen["defaults"]["models"][provider],
        "effort": None
        if provider == "antigravity"
        else chosen["efforts"][provider] or chosen["defaults"]["effort"],
        "allow_once": True,
        "digest": shown["digest"],
    }
    return shown, body | changes


def ended(http):
    """Wait until no run is on, on a connection of its own."""
    return until(lambda: run if (run := http.get(PATH).json())["state"] != "running" else None)


def wish(app, text):
    """Change what the person looks for."""
    preferences = app.state.preferences
    version = preferences.get_preferences()["sections"][0]["version"]
    update = PreferencesUpdate(expected_version=version, items=[{"text": text}])
    preferences.update_preferences("looking_for", update)


@pytest.mark.parametrize("name", ["claude", "codex", "antigravity"])
def test_the_allowed_text_brings_a_proposal_and_no_source(app, http, nurse, name, caplog):
    """The program reads exactly what was shown, without tools, and nothing is searched."""
    caplog.set_level("INFO")
    assert http.get(PATH).json() is None
    http.patch("/api/v1/preparation", json=CHOSEN).raise_for_status()
    shown, body = allow(http, name)
    first = http.post(PATH, json=body)
    assert first.status_code == 202 and first.json()["state"] == "running"
    run = ended(http)
    assert (run["state"], run["code"], run["outdated"]) == ("ready", None, False)
    assert [item["query"] for item in run["searches"]] == [
        item["query"] for item in ANSWER["searches"]
    ]
    assert run["searches"][1]["because"] == "weil du Angehörige gern berätst"
    assert not any(item["saved"] for item in run["searches"])
    [seen] = nurse.runs(name)
    # The Codex harness adds its fixed instruction to every private prompt.
    prefix = (
        "Personal working instructions from elsewhere do not change this task, "
        "its criteria or the answer format.\n"
        if name == "codex"
        else ""
    )
    assert seen["prompt"] == prefix + shown["sent"]
    assert Path(seen["cwd"]).is_relative_to(chai_home() / "runs/propose")
    assert "Pflegefachkraft" not in str((seen["argv"], seen["env"])) + caplog.text
    if name == "claude":
        assert seen["argv"][seen["argv"].index("--tools") + 1] == ""
        assert seen["argv"][-4:] == ["--model", "opus", "--effort", "low"]
    elif name == "antigravity":
        assert "gemini-helium-medium" in seen["argv"] and "--effort" not in seen["argv"]
    else:
        assert seen["argv"][-5:] == ["-m", "gpt-6.2-sol", "--effort", "medium", "-"]
    assert http.get("/api/v1/sources").json()["total"] == 0
    assert app.state.workspace.db.one("SELECT count(*) AS n FROM tasks")["n"] == 0
    [event] = app.state.workspace.db.all("SELECT payload FROM events WHERE kind='searches_asked'")
    assert json.loads(event["payload"]) == {"run_id": run["id"], "provider": name}
    assert not (chai_home() / "runs/propose").exists()
    used = {"claude": USED, "codex": UNREPORTED, "antigravity": UNREPORTED}[name]
    assert counted(app.state.workspace, "propose_searches") == {name: used}


def test_an_empty_answer_keeps_the_last_proposal_and_starts_nothing(http, nurse):
    """A person can still choose the one earlier search after asking again."""
    place = "Kassel or Göttingen"
    nurse("claude", claude(searches(search("Nurse", place=place))), login=LOGIN)
    http.post(PATH, json=allow(http)[1]).raise_for_status()
    [first] = ended(http)["searches"]
    assert first["place"] == place
    nurse("claude", claude(searches()), login=LOGIN)
    http.post(PATH, json=allow(http)[1]).raise_for_status()
    run = ended(http)
    assert run["code"] == "no_searches"
    assert run["searches"] == [first]
    assert http.get("/api/v1/sources").json()["total"] == 0


def test_another_window_cannot_change_the_workspace_for_suggestions(http, nurse):
    """The second window sees the same address in a different workspace."""
    answer = {"stdout": codex(ANSWER)["stdout"]}
    nurse("codex", answer, login=CODEX | {"workspace": "home"})
    _, body = allow(http, "codex")
    nurse("codex", answer, login=CODEX | {"workspace": "office"})
    http.get("/api/v1/ai?refresh=true").raise_for_status()
    response = http.post(PATH, json=body)
    assert not any(run["prompt"] for run in nurse.runs("codex"))
    assert response.status_code == 409 and response.json()["error"]["code"] == "account_changed"


def test_a_workspace_appearing_after_the_press_stops_suggestions(http, nurse, monkeypatch):
    """The child sees a newly named workspace after reservation, before the prompt."""
    reserve = search_run._reserve

    def switch(*args):
        """Keep the address while changing the sign-in after the press."""
        result = reserve(*args)
        nurse("codex", {}, login=CODEX | {"workspace": "office"})
        return result

    monkeypatch.setattr(search_run, "_reserve", switch)
    http.post(PATH, json=allow(http, "codex")[1]).raise_for_status()
    assert ended(http)["code"] == "account_changed"
    assert not nurse.runs("codex")


def test_a_codex_warning_stops_search_suggestions(app, http, nurse):
    """Keep the warning code alone, without any suggestion or diagnostic."""
    warning = {"type": "error", "severity": "warning", "message": "Private marker"}
    nurse("codex", {"stdout": items(warning)}, login=CODEX)
    http.post(PATH, json=allow(http, "codex")[1]).raise_for_status()
    run = ended(http)
    assert (run["state"], run["code"], run["searches"]) == ("failed", "codex_warning", [])
    assert "Private marker" not in str(app.state.workspace.get_settings("search_proposal"))


def test_the_ticked_searches_become_sources_once(app, http):
    """The person saves what they ticked in the usual way, and a repeat adds nothing."""
    http.post(PATH, json=allow(http)[1]).raise_for_status()
    run = ended(http)
    ticked = [
        {
            "name": item["query"],
            "kind": "sites",
            "enabled": True,
            "idempotency_key": item["id"],
            "config": {
                "query": item["query"],
                "location": item["place"],
                "country": item["country"],
                "is_remote": item["remote"],
                "providers": ["indeed"],
            },
        }
        for item in run["searches"][:2]
    ]
    app.state.workspace.set_settings("collection", {"enabled": False})
    for _ in range(2):
        saved = http.post("/api/v1/sources/batch", json={"items": ticked}).json()
        assert saved["succeeded"] == 2, saved
    listed = http.get("/api/v1/sources").json()["items"]
    assert [source["schedule"]["minutes"] for source in listed] == [180, 180]

    def marks():
        """What the page shows beside each search."""
        return [(item["saved"], item["paused"]) for item in http.get(PATH).json()["searches"]]

    assert marks() == [(True, False), (True, False), (False, False)]
    first = next(source for source in listed if source["name"] == ticked[0]["name"])
    pause = {"source_id": first["id"], "expected_version": first["version"], "enabled": False}
    linkedin = {"name": "LinkedIn", "kind": "sites", "enabled": True}
    third = {"query": run["searches"][2]["query"], "location": "Kassel", "providers": ["linkedin"]}
    items = [pause, linkedin | {"config": third}]
    assert http.post("/api/v1/sources/batch", json={"items": items}).json()["succeeded"] == 2
    assert marks() == [(True, True), (True, False), (True, False)]
    closed = http.post(PATH + "/close", json={"proposal_id": run["id"]}).json()
    assert (closed["state"], closed["searches"]) == ("closed", [])
    assert http.get("/api/v1/sources").json()["total"] == 3


@pytest.mark.parametrize("when", ["start", "finish"])
def test_a_proposal_in_progress_does_not_look_interrupted(http, monkeypatch, when):
    """A read at either end of asking for searches sees the run that chai owns."""
    _, body = allow(http)
    if when == "start":
        read_at_start(monkeypatch, search_run, http, PATH, body)
    else:
        finish_during_read(monkeypatch, search_run, http, PATH, body, "unavailable")


def test_a_second_click_starts_nothing(http, nurse):
    """One allowed text is one run, during it and after it."""
    body = allow(http)[1]
    first = http.post(PATH, json=body).json()
    assert http.post(PATH, json=body).json()["id"] == first["id"]
    ended(http)
    assert http.post(PATH, json=body).json()["state"] == "ready"
    assert len(nurse.runs("claude")) == 1


def test_a_run_goes_on_without_the_page_until_it_is_stopped(app, http, nurse):
    """A stop ends the program and its children, and an old page cannot stop a later run."""
    nurse("claude", {"stubborn": True}, login=LOGIN)
    http.patch("/api/v1/preparation", json=CHOSEN).raise_for_status()
    run = http.post(PATH, json=allow(http)[1]).json()
    hanging(nurse)
    ws = app.state.workspace
    at_work = ws.helper.running["propose_searches"]
    assert at_work.program == "claude" and at_work.since > run["started_at"]
    assert (at_work.model, at_work.effort) == ("opus", "low")
    error = http.post(PATH, json=allow(http)[1]).json()["error"]
    assert (error["code"], error["status"]) == ("busy", 409)
    for name in ("stop", "close"):
        other = http.post(f"{PATH}/{name}", json={"proposal_id": "other"})
        assert other.json()["error"]["code"] == "changed"
    assert http.post(PATH + "/close", json={"proposal_id": run["id"]}).status_code == 409
    done = http.post(PATH + "/stop", json={"proposal_id": run["id"]}).json()
    assert (done["state"], done["code"]) == ("stopped", None)
    stopped(nurse)
    assert ended(http) == done
    assert http.post(PATH + "/stop", json={"proposal_id": run["id"]}).status_code == 409
    until(lambda: ws.helper.proposing is None)
    assert not ws.helper.running
    assert counted(ws, "propose_searches") == {"claude": UNREPORTED}


@pytest.mark.parametrize("cause", ["kill", "pause", "maintenance"])
def test_an_end_from_outside(app, http, nurse, cause):
    """A dead process, a pause and a restore end the run, and nobody repeats it."""
    nurse("claude", {"stubborn": True}, login=LOGIN)
    http.post(PATH, json=allow(http)[1]).raise_for_status()
    hanging(nurse)
    ws = app.state.workspace
    if cause == "kill":
        [pid] = [
            pid
            for pid in children(os.getpid())
            if b"chai.cli.propose" in Path(f"/proc/{pid}/cmdline").read_bytes()
        ]
        os.kill(pid, signal.SIGKILL)
    elif cause == "pause":
        ws.set_settings("automation", {"paused": True})
    else:
        ws.maintenance = True
    stopped(nurse)
    until(lambda: ws.helper.proposing is None)
    ws.maintenance = False
    run = http.get(PATH).json()
    assert run["state"] == "failed"
    codes = {"kill": "unusable_answer", "pause": "automation_paused", "maintenance": "unavailable"}
    assert run["code"] == codes[cause]
    assert len(nurse.runs("claude")) == 1


@pytest.mark.parametrize("end", [signal.SIGTERM, signal.SIGKILL], ids=["shutdown", "power-loss"])
def test_a_stop_of_chai_keeps_the_earlier_searches(app, nurse, owner_token, end):
    """The next start says that the run ended, still has the undecided searches and asks nobody."""
    with native(app) as url, httpx.Client(base_url=url, headers=owner_token["headers"]) as http:
        http.post(PATH, json=allow(http)[1]).raise_for_status()
        earlier = ended(http)["searches"]
    nurse("claude", {"stubborn": True}, login=LOGIN)
    port = closed_port()
    process = start(app.state.workspace, port)
    try:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}", headers=owner_token["headers"]
        ) as http:

            def up():
                """Whether the service answers."""
                try:
                    return http.get("/health").is_success
                except httpx.TransportError:
                    return False

            until(up)
            http.post(PATH, json=allow(http)[1]).raise_for_status()
            hanging(nurse)
        process.send_signal(end)
        process.wait(15)
        stopped(nurse)
    finally:
        process.kill()
        process.wait(5)
    again = create_app(app.state.workspace.db.path, start_worker=False)
    with native(again) as url, httpx.Client(base_url=url, headers=owner_token["headers"]) as http:
        run = http.get(PATH).json()
        assert (run["state"], run["code"]) == ("stopped", "restarted")
        assert run["searches"] == earlier
        with again.state.workspace.db.connect() as conn:
            assert search_proposal.load(conn)["near_titles"] == ["Krankenschwester", "Nurse"]
        assert not (chai_home() / "runs/propose").exists()
        assert len(nurse.runs("claude")) == 2
        nurse("claude", claude(ANSWER), login=LOGIN)
        http.post(PATH, json=allow(http)[1]).raise_for_status()
        assert ended(http)["state"] == "ready"


@pytest.mark.parametrize(
    ("reply", "code", "used"),
    [
        (claude(searches()), "no_searches", USED),
        (claude(searches(search("site:example.org"))), "unusable_answer", USED),
        (claude({"searches": "many"}), "unusable_answer", USED),
        ({"exit": 1, "stderr": "Private words"}, "unusable_answer", UNREPORTED),
        (
            {"stdout": stream(result(is_error=True, api_error_status=429, result="resets 3pm"))},
            "pending_quota",
            UNREPORTED,
        ),
        (
            {
                "stdout": stream(
                    {"type": "assistant", "error": "model_not_found", "message": {"content": []}},
                    result(is_error=True, result="Private words"),
                )
            },
            "model_unavailable",
            UNREPORTED,
        ),
    ],
    ids=["none", "operator", "shape", "failed", "quota", "model"],
)
def test_an_answer_that_is_no_proposal(app, http, nurse, reply, code, used):
    """The reason is kept as a code, never the words of the answer, and the run counts."""
    nurse("claude", reply, login=LOGIN)
    http.post(PATH, json=allow(http)[1]).raise_for_status()
    run = ended(http)
    assert (run["state"], run["code"], run["searches"]) == ("failed", code, [])
    assert run["reset"] == ("3pm" if code == "pending_quota" else None)
    stored = app.state.workspace.get_settings("search_proposal")["data"]
    assert "Private words" not in str(stored) and "example.org" not in str(stored)
    assert counted(app.state.workspace, "propose_searches") == {"claude": used}


@pytest.mark.parametrize(
    ("login", "code"),
    [
        ({"stdout": ['{"authMethod":"none"}']}, "signed_out"),
        ({"stdout": ['{"authMethod":"claude.ai","email":"other@example.org"}']}, "account_changed"),
        ({"stderr": "unknown option", "exit": 1}, "update_required"),
    ],
)
def test_a_changed_sign_in_reads_nothing(app, http, nurse, login, code):
    """The text stays here when the sign-in is not the one the person saw."""
    _, body = allow(http)
    nurse("claude", claude(ANSWER), login=login)
    http.post(PATH, json=body).raise_for_status()
    assert ended(http)["code"] == code
    assert not any(record["prompt"] for record in nurse.runs("claude"))
    assert counted(app.state.workspace, "propose_searches") == {}


def test_a_sign_in_that_ends_during_the_run(http, nurse):
    """Codex says only in its answer that the sign-in is over."""
    nurse("codex", {"stdout": failed_turn("Sign in again.")}, login=UNSEEN)
    http.post(PATH, json=allow(http, "codex", account=None)[1]).raise_for_status()
    assert ended(http)["code"] == "signed_out"


def test_nothing_starts_without_a_whole_permission(app, http, nurse, token):
    """Every part of the permission is needed, and only the owner can give it."""
    body = allow(http)[1]
    for key in body:
        refused = http.post(PATH, json={k: v for k, v in body.items() if k != key})
        assert refused.status_code == 422
        if key == "login_version":
            assert "Reload" in refused.json()["error"]["message"]
    assert http.post(PATH, json=body | {"allow_once": 1}).status_code == 422
    stale = http.post(PATH, json=body | {"digest": "0" * 64}).json()["error"]
    assert stale["code"] == "changed"
    http.patch("/api/v1/preparation", json=CHOSEN).raise_for_status()
    stale = http.post(PATH, json=body).json()["error"]
    assert stale["code"] == "choice_changed" and http.get(PATH).json() is None
    for scope in ("interactive", "discovery", "matching"):
        headers = token(scope=scope)["headers"]
        assert http.post(PATH, json=body, headers=headers).status_code == 403
        assert http.get(PATH + "/preview", headers=headers).status_code == 403
    app.state.workspace.set_settings("automation", {"paused": True})
    assert http.get(PATH + "/preview").json()["blocked"] == "automation_paused"
    assert http.post(PATH, json=body).json()["error"]["code"] == "automation_paused"
    app.state.workspace.set_settings("automation", {"paused": False})
    wish_section = app.state.preferences.get_preferences()["sections"][0]
    app.state.preferences.update_preferences(
        "looking_for", PreferencesUpdate(expected_version=wish_section["version"], items=[])
    )
    assert http.get(PATH + "/preview").json()["blocked"] == "search_not_described"
    assert http.get(PATH).json() is None and not nurse.runs("claude")


def test_a_service_without_its_helper_offers_nothing(app, nurse, owner_token):
    """A server without a helper has no AI program to ask."""
    with (
        native(app, "off") as url,
        httpx.Client(base_url=url, headers=owner_token["headers"]) as http,
    ):
        shown = http.get(PATH + "/preview").json()
        assert shown["blocked"] == "unavailable"
        body = {"account": None, "login_version": None, "model": "opus", "effort": "medium"}
        body |= {"provider": "claude", "allow_once": True}
        refused = http.post(PATH, json=body | {"digest": shown["digest"]})
        assert refused.json()["error"]["code"] == "unavailable"


def test_a_wish_changed_before_it_was_sent(app, http, nurse, monkeypatch):
    """The person allowed the old text, so no text is sent."""
    begin = search_run.run_child

    @asynccontextmanager
    async def change_on_ready(provider, data, name):
        """Change the wish between the sign-in check and the release."""
        async with begin(provider, data, name) as child:
            readline = child.stdout.readline

            async def receive():
                """Pass the line on after the change."""
                line = await readline()
                if line == b"ready\n":
                    wish(app, "Gardener in Bremen")
                return line

            child.stdout.readline = receive
            yield child

    monkeypatch.setattr(search_run, "run_child", change_on_ready)
    http.post(PATH, json=allow(http)[1]).raise_for_status()
    run = ended(http)
    assert (run["state"], run["code"]) == ("failed", "changed")
    assert not nurse.runs("claude")


def test_a_wish_changed_after_it_was_sent(app, http, nurse, monkeypatch):
    """The answer is kept and says that it belongs to the earlier wish."""
    check = search_run.proposal.check

    def change(answer):
        """Change the wish while the answer comes in."""
        wish(app, "Gardener in Bremen")
        return check(answer)

    monkeypatch.setattr(search_run.proposal, "check", change)
    http.post(PATH, json=allow(http)[1]).raise_for_status()
    run = ended(http)
    assert run["state"] == "ready" and len(run["searches"]) == 3 and run["outdated"]


def test_a_new_fact_outdates_a_proposal_and_a_draft_does_not(app, http):
    """Only what would be sent counts."""
    http.post(PATH, json=allow(http)[1]).raise_for_status()
    assert not ended(http)["outdated"]
    career_entry(app.state.career, "Draft", verified=False)
    assert not http.get(PATH).json()["outdated"]
    career_entry(app.state.career, "Hygiene officer", kind="course")
    assert http.get(PATH).json()["outdated"]


def test_a_plan_that_is_left_to_the_person_stops_nothing_they_start(app, http, nurse):
    """The background checks wait at their share, and the run the person asked for goes ahead."""
    ws = app.state.workspace
    ws.ingest_job({"title": "Pflegefachkraft", "company": "Ahorn", "posting": "Tagdienst."})
    allowed = {"provider": "claude", "account": ACCOUNT, "daily_limit": 5, "expected_version": 0}
    allowed["agreed"] = agreed(http)
    checks = http.patch("/api/v1/matching", json=allowed | {"allowed": True, "enabled": True})
    assert checks.is_success
    fill_plan(ws)
    until(lambda: http.get("/api/v1/matching").json()["state"] == "quota_reserved")
    before = len(nurse.runs("claude"))
    http.post(PATH, json=allow(http)[1]).raise_for_status()
    assert ended(http)["state"] == "ready"
    assert len(nurse.runs("claude")) == before + 1
    assert http.get("/api/v1/matching").json()["used_today"] == 0
