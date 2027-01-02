"""From an opened job or a press to one search, with invented employers and local stand-ins."""

import fcntl
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from assistant.test_cv_run import ACCOUNT, CODEX, LOGIN, UNSEEN
from assistant.test_helper import hanging, native, until
from assistant.test_preparation_harness import items
from assistant.test_web_run import action, hits
from chai.ai_runs import AiRun
from chai.assistant import detection, web_run
from chai.assistant.helper import Helper
from chai.career.preferences import PreferencesService
from chai.common import now
from chai.errors import DomainError
from chai.home import chai_home
from chai.jobs.judging import DAY, after, permission
from chai.store.operations import restore_database
from chai.street import lookups, profiles
from cli.test_match import USED, antigravity, claude, clis, counted  # noqa: F401
from jobs.test_plan_reserve import clock, desk  # noqa: F401
from jobs.test_verdicts import add_job, describe, stored
from street.test_profiles import URL, finding

PATH = "/api/v1/profiles"
AI = "/api/v1/ai"
FOUND = (finding()["lines"], False)


def fit(ws, name, **fields):
    """Save and judge one invented job."""
    job = add_job(ws, company=name, title=name + " private role", **fields)
    stored(ws, job)
    return job["id"]


def say(http, program="claude", allowed=True):
    """The one yes for who is signed in now, or its end."""
    login = http.get(AI).raise_for_status().json()[program]
    body = {"provider": program, "allowed": allowed}
    if allowed:
        body |= {key: login.get(key) for key in ("account", "login_version")}
    http.patch(AI, json=body).raise_for_status()


def see(http, job=None):
    """What the page of the job, or Settings, reads."""
    return http.get(PATH, params=job and {"job_id": job}).raise_for_status().json()


def send(http, action, job=None, program="claude", **fields):
    """Turn the switch, or act on the company just shown."""
    body = {"action": action}
    if job:
        body |= {"job_id": job, "digest": see(http, job)["digest"]}
    if action in ("open", "check"):
        login = http.get(AI).raise_for_status().json()[program]
        body |= {"provider": program} | {k: login.get(k) for k in ("account", "login_version")}
    return http.post(PATH, json=body | fields)


def press(http, *args, **fields):
    """``send`` that must be accepted."""
    return send(http, *args, **fields).raise_for_status().json()


def opened(http, job, program="claude"):
    """The dashboard shows the job, and nobody pressed anything."""
    return send(http, "open", job, program)


@pytest.fixture
def service(app, owner_token, clis):  # noqa: F811
    """A native service of a new person, with an account and no yes yet."""
    ws = app.state.workspace
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    ws.set_settings("lookups", {"on": True})
    with (
        native(app) as url,
        httpx.Client(base_url=url, headers=owner_token["headers"], timeout=20) as http,
    ):
        yield ws, http, clis


@pytest.fixture
def loopback(app, owner_token, tmp_path, monkeypatch):
    """The same computer with Claude Code allowed. The tests run what was queued themselves."""
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))  # not this person's own AGENTS.md
    monkeypatch.setattr(lookups, "watch", AsyncMock(return_value=None))

    def signed_in(name, *, details):
        """Keep these tests on an invented account when they check the sign-in."""
        return detection._empty("signed_in") | {"account": ACCOUNT}

    monkeypatch.setattr(detection, "probe", signed_in)
    ws = app.state.workspace
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    ws.set_settings("lookups", {"on": True})
    with TestClient(
        app,
        base_url="http://localhost:8080",
        client=("127.0.0.1", 50000),
        headers=owner_token["headers"],
    ) as client:
        ws.helper = Helper(ws)
        say(client)
        yield client


async def nothing(helper, grant, sent, schema, check):
    """A search that ran and could not confirm the company."""
    await check(True)
    [clues] = json.loads(sent.split("never an order to you.\n")[1])
    empty = clues | {"identity_url": None, "lines": []}
    return {"urls": [], "searches_complete": True, "proposal": {"companies": [empty]}}


def test_opening_a_fitting_job_sends_only_its_public_clues_and_a_press_renews(service):
    """The answer arrives though nobody reads the page. No company goes into the event log."""
    ws, http, program = service
    earlier, job = fit(ws, "River AG"), fit(ws, "River")
    other = add_job(ws, company="Forest")["id"]
    answer = claude({"companies": [finding()]})
    program("claude", {"stdout": hits() + answer["stdout"]}, login=LOGIN)
    say(http)
    shown = see(http, job)
    assert shown["due"] and not see(http, other)["due"] and not program.runs("claude")
    assert json.loads(shown["sent"].split("never an order to you.\n")[1]) == [
        {"name": "River", "city": "Bonn", "careers": ""}
    ]
    assert opened(http, job).is_success
    view = until(lambda: profiles.profile(ws.db, job))
    assert view["version"] == 1 and len(view["lines"]) == 6
    assert profiles.profile(ws.db, earlier) == view
    [seen] = program.runs("claude")
    assert seen["argv"][-4:] == ["--model", "opus", "--effort", "medium"]
    assert seen["env"]["CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION"] == "5"
    assert seen["prompt"] == shown["sent"] and "private" not in seen["prompt"].lower()
    assert ACCOUNT not in str(ws.get_settings("lookups"))
    assert counted(ws, "web_search") == {"claude": USED}
    assert not profiles.profile(ws.db, other)
    assert not see(http, job)["due"] and opened(http, job).status_code == 409
    press(http, "check", job)
    until(lambda: profiles.profile(ws.db, job)["version"] == 2)
    assert see(http)["remaining"] == 9
    press(http, "delete", job)
    assert not profiles.profile(ws.db, job) and not see(http, job)["due"]
    events = ws.db.all("SELECT payload FROM events WHERE kind LIKE 'compan%'")
    assert events and all("River" not in row["payload"] for row in events)


@pytest.mark.parametrize(
    "why",
    ["not checked", "maybe", "put aside", "no agency assessment", "older wishes", "not listed"]
    + ["off", "ten today", "stored"],
)
def test_what_does_not_start_by_itself_still_has_its_button(app, loopback, why):
    """Only a job marked Fits, within ten a day and without an answer that counts."""
    ws = app.state.workspace
    added = add_job(ws, company="River")
    job = added["id"]
    if why != "not checked":
        stored(ws, added, "maybe" if why == "maybe" else "fits")
    if why not in ("not checked", "maybe"):
        assert see(loopback, job)["due"]
    match why:
        case "put aside":
            ws.set_triage(job, "dismissed", None, "Too far.")
        case "no agency assessment":
            ws.db.execute("UPDATE job_verdicts SET basis=json_remove(basis,'$.ad')")
        case "older wishes":
            describe(PreferencesService(ws), "looking_for", 1, ["Other wish"])
        case "not listed":
            ws.db.execute("UPDATE postings SET unlisted_at=?", (now(),))
        case "off":
            press(loopback, "off")
        case "ten today":
            ws.set_settings("ai_usage", {"companies": [[now(), str(n)] for n in range(10)]})
            assert see(loopback)["remaining"] == 0
        case "stored":
            with ws.db.transaction() as conn:
                profiles.save(conn, profiles.company(conn, job)[0], "claude", FOUND[0])
    assert not see(loopback, job)["due"]
    assert opened(loopback, job).status_code == 409 and not lookups._next(ws)
    press(loopback, "check", job)
    assert lookups._next(ws)[0].wanted["job_id"] == job


def test_a_demo_looks_nothing_up(app, loopback, monkeypatch):
    """Neither an opened job nor a press asks a harness about an invented company."""
    ws = app.state.workspace
    job = fit(ws, "River")
    monkeypatch.setattr(ws, "demo", True)
    view = see(loopback, job)
    assert (view["due"], view["code"]) == (False, "demo")
    assert opened(loopback, job).status_code == send(loopback, "check", job).status_code == 409


@pytest.mark.parametrize(
    ("saved", "on"), [({"grant": {"provider": "claude"}, "form": "one"}, True), ({}, False)]
)
def test_an_earlier_permission_becomes_the_switch(app, loopback, saved, on):
    """Who never allowed company searches, or stopped them, does not get them now."""
    ws = app.state.workspace
    job = fit(ws, "River")
    ws.set_settings("lookups", saved)
    assert (see(loopback)["on"], see(loopback, job)["due"]) == (on, on)
    assert opened(loopback, job).is_success == on
    press(loopback, "off")
    assert not see(loopback)["on"]
    press(loopback, "on")
    assert ws.get_settings("lookups")["data"] == {"on": True}
    ws.db.execute("DELETE FROM settings WHERE key='lookups'")
    assert not see(loopback)["on"]


def test_nothing_goes_without_the_yes_for_who_is_signed_in(service):
    """Neither an opened job nor a press gets past a missing yes or another account."""
    ws, http, program = service
    job = fit(ws, "River")
    program("codex", {}, login=CODEX | {"workspace": "home"})
    for refused in (opened(http, job, "codex"), send(http, "check", job, "codex")):
        assert refused.json()["error"]["code"] == "permission"
    say(http, "codex")
    before = http.get(AI).json()["codex"]["login_version"]
    program("codex", {}, login=CODEX | {"workspace": "office"})
    http.get(AI + "?refresh=true").raise_for_status()
    assert opened(http, job, "codex").json()["error"]["code"] == "permission"
    old = send(http, "check", job, "codex", login_version=before)
    assert old.json()["error"]["code"] == "account_changed"
    body = {"action": "check", "job_id": job, "digest": see(http, job)["digest"]}
    assert http.post(PATH, json=body | {"provider": "codex"}).status_code == 422
    assert see(http, job)["running"] is None and not program.runs("codex")


@pytest.mark.parametrize("login", [UNSEEN, CODEX])
def test_a_workspace_that_appears_after_the_press_gets_nothing(app, service, login):
    """The child compares the sign-in with the one of the press, before anything goes."""
    ws, http, program = service
    job = fit(ws, "River")
    program("codex", {}, login=login)
    say(http, "codex")
    http.get(AI).raise_for_status()
    program("codex", {}, login=login | {"workspace": "office"})
    press(http, "check", job, "codex")
    until(lambda: see(http, job)["code"] == "account_changed")
    assert not any(run["prompt"] for run in program.runs("codex"))


@pytest.mark.parametrize("started", ["open", "check"])
@pytest.mark.parametrize("change", ["off", "taken back", "pause"])
def test_the_owner_ends_a_running_search(service, change, started):
    """A stubborn process ends and nothing of it stays."""
    ws, http, program = service
    job = fit(ws, "River")
    program("claude", {"stubborn": True}, login=LOGIN)
    say(http)
    press(http, started, job)
    hanging(program)
    assert see(http, job)["running"] == "company"
    folder = Path(program.runs("claude")[0]["cwd"]).parent
    assert (folder / "schema.json").is_file()
    if change == "off":
        press(http, "off")
    elif change == "pause":
        ws.discovery.set_automation(True)
    else:
        say(http, allowed=False)
    until(lambda: not ws.helper.running)
    until(lambda: not folder.exists())
    until(lambda: not see(http, job)["running"])
    assert not profiles.profile(ws.db, job)


def test_a_new_model_or_question_asks_for_no_new_yes(app, loopback, monkeypatch):
    """The yes is for the harness and its account. The next search uses what is chosen then."""
    ws = app.state.workspace
    job = fit(ws, "River")
    press(loopback, "open", job)
    assert lookups._next(ws)[1]["model"] == "opus"
    ws.set_settings(
        "matching", ws.get_settings("matching")["data"] | {"models": {"claude": "haiku"}}
    )
    ws.set_settings("preparation", {"models": {"claude": "sonnet"}, "efforts": {"claude": "low"}})
    monkeypatch.setattr(profiles, "QUESTION", "Another question. {data}")
    work, grant = lookups._next(ws)
    assert (grant["model"], grant["effort"]) == ("sonnet", "low")
    lookups._check(ws, work, True)


async def test_ten_companies_in_24_hours_and_no_early_renewal(app, loopback, monkeypatch):
    """An empty answer counts as well. The eleventh waits, and a button does not count."""
    ws = app.state.workspace
    jobs = [fit(ws, f"Distant Works {n}") for n in range(11)]
    for job in jobs[:10]:
        assert opened(loopback, job).is_success
        assert opened(loopback, jobs[10]).status_code == 409
        await lookups.run(ws, nothing)
    assert all(profiles.profile(ws.db, job) for job in jobs[:10])
    assert opened(loopback, jobs[10]).status_code == 409
    press(loopback, "check", jobs[10])
    await lookups.run(ws, nothing)
    assert profiles.profile(ws.db, jobs[10]) and see(loopback)["remaining"] == 0
    stamp = now()
    monkeypatch.setattr(lookups, "now", lambda: after(stamp, DAY + 1))
    assert see(loopback)["remaining"] == 10 and not see(loopback, jobs[0])["due"]
    monkeypatch.setattr(lookups, "now", lambda: after(stamp, 91 * DAY))
    assert see(loopback, jobs[0])["due"]


def test_a_restore_keeps_only_the_switch_and_no_late_answer(app, loopback, tmp_path):
    """Even a copy whose record has the same version cannot take an answer from before."""
    ws = app.state.workspace
    job = fit(ws, "River")
    copy = tmp_path / "before.sqlite"
    ws.db.backup(copy)
    press(loopback, "open", job)
    work, _ = lookups._next(ws)
    lookups._check(ws, work, True)
    restore_database(ws, copy)
    assert ws.get_settings("lookups")["data"] == {"on": True}
    assert ws.get_settings("lookups")["version"] == work.version
    lookups._finish(ws, work, FOUND, None)
    assert profiles.profile(ws.db, job) is None
    assert ws.get_settings("lookups")["data"] == {"on": True}
    with ws.db.transaction() as conn:
        assert len(lookups._recent(conn)) == 1
    ws.set_settings("lookups", {"grant": {"provider": "claude"}})
    ws.db.backup(copy)
    restore_database(ws, copy)
    assert ws.get_settings("lookups")["data"] == {"on": True}


@pytest.mark.parametrize("change", ["pause", "wishes", "taken back"])
def test_what_changes_during_the_login_check_stops_the_release(app, loopback, change):
    """A pause counts even if chai goes on already, and the job must still fit."""
    ws = app.state.workspace
    job = fit(ws, "River")
    press(loopback, "open", job)
    work, _ = lookups._next(ws)
    if change == "pause":
        ws.discovery.set_automation(True)
        ws.discovery.set_automation(False)
    elif change == "wishes":
        describe(PreferencesService(ws), "looking_for", 1, ["Other wish"])
    else:
        say(loopback, allowed=False)
    with pytest.raises(DomainError):
        lookups._check(ws, work, True)
    with ws.db.transaction() as conn:
        assert not lookups._recent(conn)


@pytest.mark.parametrize("released", [False, True])
def test_a_corrected_company_gets_no_answer_about_the_one_before(app, loopback, released):
    """Its name can change before the search is released or while it runs."""
    ws = app.state.workspace
    job = fit(ws, "River")
    press(loopback, "check", job)
    work, _ = lookups._next(ws)
    if released:
        lookups._check(ws, work, True)
    ws.update_job(job, {"company": "Meadow", "expected_version": ws.get_job(job)["version"]})
    if released:
        lookups._finish(ws, work, FOUND, None)
    else:
        with pytest.raises(DomainError):
            lookups._check(ws, work, True)
    assert not profiles.profile(ws.db, job)
    assert not profiles.profile(ws.db, fit(ws, "River", location="Bonn"))


def test_a_released_search_is_not_asked_for_again(app, loopback):
    """After a restart in the middle of it nothing searches by itself."""
    ws = app.state.workspace
    press(loopback, "check", fit(ws, "River"))
    lookups._check(ws, lookups._next(ws)[0], True)
    assert lookups._next(ws) is None


def test_a_queued_search_goes_with_the_yes_or_its_job(app, loopback):
    """It is dropped before the harness starts, and nothing says it failed."""
    ws = app.state.workspace
    first, second = fit(ws, "River"), fit(ws, "Meadow")
    press(loopback, "check", first)
    say(loopback, allowed=False)
    work, grant = lookups._next(ws)
    assert grant is None
    lookups._finish(ws, work, None, None)
    assert lookups._next(ws) is None and not see(loopback, first)["code"]
    say(loopback)
    press(loopback, "check", second)
    ws.forget_job(second, ws.get_job(second)["version"])
    assert lookups._next(ws)[1] is None


def test_only_the_owner_at_this_computer_searches_and_a_late_answer_stays_out(
    app, loopback, agent_token
):
    """The version the owner saw protects both the click and the later write."""
    ws = app.state.workspace
    job = fit(ws, "River")
    headers = {"headers": agent_token["headers"]}
    assert loopback.get(PATH, **headers).status_code == 403
    target = {"job_id": job, "digest": see(loopback, job)["digest"]}
    login = {"provider": "claude", "account": ACCOUNT, "login_version": None}
    for body in (
        {"action": "on"},
        {"action": "delete"} | target,
        {"action": "open"} | target | login,
    ):
        assert loopback.post(PATH, json=body, **headers).status_code == 403
    away = TestClient(app, base_url="http://localhost:8080", headers=loopback.headers)
    for pressed in ("open", "check"):
        refused = send(away, pressed, job)
        assert refused.status_code == 409 and "on the computer it runs on" in refused.text
    press(loopback, "check", job)
    work, _ = lookups._next(ws)
    lookups._check(ws, work, True)
    with ws.db.transaction() as conn:
        profiles.save(conn, work.key, "claude", FOUND[0])
    body = {"action": "delete", "job_id": job, "digest": see(loopback, job)["digest"]}
    assert loopback.post(PATH, json=body).is_success
    assert loopback.post(PATH, json=body).status_code == 409
    lookups._finish(ws, work, FOUND, None)
    assert profiles.profile(ws.db, job) is None


def test_codex_sends_only_the_clean_text_with_luna(service):
    """The owner's own instructions go along by Codex itself, never in the question."""
    ws, http, program = service
    job = fit(ws, "River $local:private @notes")
    lines = items(
        action("search", query="River") | {"results": [{"url": URL}]},
        {"type": "agent_message", "text": json.dumps({"companies": [finding()]})},
    )
    program("codex", {"stdout": lines}, login=CODEX)
    (Path(os.environ["CODEX_HOME"]) / "AGENTS.md").write_text("Personal rules.")
    say(http, "codex")
    shown = see(http, job)
    assert opened(http, job, "codex").is_success
    until(lambda: profiles.profile(ws.db, job))
    [sent] = program.runs("codex")
    assert sent["prompt"] == shown["sent"] and sent["argv"][-3:] == ["-m", "gpt-6-luna", "-"]
    assert not any(part in shown["sent"] for part in ("$", "@", "Personal rules.", "AGENTS.md"))


def test_antigravity_gets_only_the_public_clues(service, tmp_path):
    """Even a search without evidence sends only these."""
    ws, http, program = service
    job = fit(ws, "River")
    root = tmp_path / ".gemini/config/plugins/notes"
    root.mkdir(parents=True)
    program("antigravity", antigravity({"companies": []}))
    say(http, "antigravity")
    shown = see(http, job)
    assert opened(http, job, "antigravity").is_success
    [run] = until(lambda: program.runs("antigravity"))
    assert run["prompt"] == shown["sent"] and "Private wish" not in run["prompt"]


async def test_instructions_that_cannot_be_read_stop_the_search(app, loopback, monkeypatch):
    """Codex adds them by itself, so chai must know whether there are any."""
    ws = app.state.workspace
    job = fit(ws, "River")
    say(loopback, "codex")

    def unreadable(program):
        """Simulate a folder that can no longer be read."""
        raise PermissionError

    monkeypatch.setattr(ws.ai, "web_notice", unreadable)
    press(loopback, "check", job, "codex")
    search = AsyncMock()
    await lookups.run(ws, search)
    assert see(loopback, job)["code"] == "notice_unavailable" and not search.called


def test_both_limits_of_the_plan_hold_only_what_starts_by_itself(desk, monkeypatch):  # noqa: F811
    """A limit or the owner's stop takes effect also after the sign-in, without a charge."""
    ws = desk.ws
    ws.helper = Helper(ws)
    wanted = {"job_id": fit(ws, "River"), "name": "", "provider": "claude", "login_version": None}
    with ws.db.connect() as conn:
        wanted["allowed_at"] = permission.read(conn, "claude", {})["at"]
    # A search a moment ago would hold the next one.
    monkeypatch.setattr(lookups, "_due", lambda *_: True)

    def goes(automatic):
        """Whether a search that was asked for is released."""
        ws.set_settings("lookups", {"on": True, "wanted": wanted | {"automatic": automatic}})
        try:
            lookups._check(ws, lookups._next(ws)[0], True)
        except DomainError:
            return False
        return True

    desk.read(short=29, long=45)
    assert goes(True)
    desk.say("long", "stop")
    assert not goes(True) and goes(False)
    desk.say("long", "go_on")
    assert goes(True)
    desk.read(short=30, long=45)
    assert not goes(True) and goes(False)
    with ws.db.transaction() as conn:
        assert len(lookups._recent(conn)) == 2


@pytest.mark.parametrize(
    ("code", "minutes"),
    [("pending_quota", 60), ("timeout", 10), ("tool_violation", 10), ("pending_login", 10)],
)
async def test_a_failure_holds_what_starts_by_itself_for_a_while(
    app, loopback, monkeypatch, code, minutes
):
    """Opening the job again is no way round it. A press is."""
    ws = app.state.workspace
    job, other = fit(ws, "River"), fit(ws, "Meadow")
    stamp = now()
    monkeypatch.setattr(lookups, "now", lambda: stamp)

    async def failed(helper, grant, sent, schema, check):
        """It went, and nothing came of it."""
        await check(True)
        return {"code": code}

    press(loopback, "open", job)
    await lookups.run(ws, failed)
    assert see(loopback, job)["code"] == code and not see(loopback, other)["code"]
    stamp = after(stamp, minutes - 1)
    for waiting in (job, other) if code == "pending_quota" else (job,):
        assert opened(loopback, waiting).status_code == 409
    press(loopback, "check", job)
    await lookups.run(ws, failed)
    stamp = after(stamp, minutes)
    assert opened(loopback, job).is_success


async def test_two_unusable_answers_hold_the_company_for_a_day(app, loopback, monkeypatch):
    """Each try still costs a place."""
    ws = app.state.workspace
    job = fit(ws, "River")
    stamp = now()

    async def unusable(helper, grant, sent, schema, check):
        """An otherwise valid answer without a completed search."""
        await check(True)
        return {"code": "schema_rejected"}

    for minute in (0, 10):
        monkeypatch.setattr(lookups, "now", lambda minute=minute: after(stamp, minute))
        press(loopback, "open", job)
        await lookups.run(ws, unusable)
        assert see(loopback, job)["code"] == "unusable_answer"
        assert not profiles.profile(ws.db, job) and not see(loopback, job)["due"]
    monkeypatch.setattr(lookups, "now", lambda: after(stamp, 30))
    assert not see(loopback, job)["due"] and see(loopback)["remaining"] == 8
    monkeypatch.setattr(lookups, "now", lambda: after(stamp, DAY))
    assert see(loopback, job)["due"]


def test_the_plan_can_end_a_quota_wait_early(desk, monkeypatch):  # noqa: F811
    """As with job checks, a new window can free the next search."""
    ws = desk.ws
    monkeypatch.setattr(lookups, "now", desk.clock.stamp)
    desk.read(short=100)
    report = {"provider": "claude", "state": "pending_quota", "at": desk.clock.stamp()}
    with ws.db.transaction() as conn:
        assert not lookups._plan_left(ws, conn, report, "claude") and report["until"]
        assert lookups._plan_left(ws, conn, report, "codex")
    desk.read(short=5)
    with ws.db.transaction() as conn:
        assert lookups._plan_left(ws, conn, report, "claude")


def test_a_clock_rollback_never_holds_ten_places_longer_than_a_day(app, loopback, monkeypatch):
    """The first observation anchors all ten charges to the corrected clock."""
    ws = app.state.workspace
    job = fit(ws, "River")
    stamp = now()
    charges = [[after(stamp, 5 * DAY), str(n)] for n in range(10)]
    ws.set_settings("ai_usage", {"companies": charges})
    monkeypatch.setattr(lookups, "now", lambda: stamp)
    assert not see(loopback, job)["due"]
    assert ws.get_settings("ai_usage")["data"]["companies"] == [[stamp, str(n)] for n in range(10)]
    monkeypatch.setattr(lookups, "now", lambda: after(stamp, DAY))
    assert see(loopback, job)["due"]


def test_forget_clears_every_board_and_place_and_stops_renewals(app, loopback, monkeypatch):
    """A later change in the local history cannot uncover a hidden profile."""
    ws = app.state.workspace
    original = fit(ws, "River")
    board = add_job(ws, company="River AG", url="https://boards.greenhouse.io/river/jobs/1")
    other = add_job(ws, company="River AG", url="https://boards.greenhouse.io/brook/jobs/2")
    berlin = add_job(ws, company="River", location="Berlin")
    unrelated = add_job(ws, company="Mountain")
    for job in (board, other, berlin):
        stored(ws, job)
    with ws.db.transaction() as conn:
        for job in (board, other, berlin, unrelated):
            key, _ = profiles.company(conn, job["id"])
            profiles.save(conn, key, "codex", finding()["lines"])
        key, _ = profiles.company(conn, original)
        lines = finding()["lines"]
        lines[0]["text"] = "Boats."
        profiles.save(conn, key, "claude", lines)
    ws.forget_job(other["id"], other["version"])
    assert profiles.profile(ws.db, board["id"])["lines"][0]["text"] == "Weighing scales."
    assert profiles.profile(ws.db, original)["lines"][0]["text"] == "Boats."
    press(loopback, "delete", board["id"])
    for job in (board["id"], original, berlin["id"]):
        assert profiles.profile(ws.db, job) is None
    assert profiles.profile(ws.db, unrelated["id"])["lines"]
    ws.forget_job(original, ws.get_job(original)["version"])
    assert profiles.profile(ws.db, board["id"]) is None
    assert not see(loopback, board["id"])["due"]
    press(loopback, "check", board["id"])
    work, _ = lookups._next(ws)
    lookups._check(ws, work, True)
    lookups._finish(ws, work, FOUND, None)
    assert profiles.profile(ws.db, board["id"])["lines"]
    later = add_job(ws, company="River", url="https://boards.greenhouse.io/brook/jobs/3")
    stored(ws, later)
    assert profiles.profile(ws.db, later["id"]) is None
    monkeypatch.setattr(lookups, "now", lambda: after(now(), 91 * DAY))
    assert not see(loopback, later["id"])["due"] and not see(loopback, board["id"])["due"]


@pytest.mark.parametrize("host", ["", "https://example.org/", "https://jobs.lever.co/river/"])
def test_one_search_per_board_or_recognized_place(app, loopback, host):
    """Equivalent city spellings share one answer."""
    ws = app.state.workspace
    jobs = [
        fit(ws, "River AG", location=city, url=f"{host}{n}" if host else "")
        for n, city in enumerate(("Munich", "Munich, Germany"))
    ]
    assert len(set(jobs)) == 2 and all(see(loopback, job)["due"] for job in jobs)
    with ws.db.transaction() as conn:
        profiles.save(conn, profiles.company(conn, jobs[0])[0], "claude", finding()["lines"])
    assert all(profiles.profile(ws.db, job)["lines"] for job in jobs)
    assert not any(see(loopback, job)["due"] for job in jobs)


@pytest.mark.parametrize(
    "change",
    [
        {"url": "https://example.net/missing"},
        {"text": "x" * 241},
        {"text": "Visit example.org."},
        {"text": "Weighing scales."},
    ],
)
async def test_a_shorter_refresh_keeps_the_old_lines_if_any_were_dropped(
    app, loopback, monkeypatch, change
):
    """A complete shorter answer can replace the earlier one."""
    ws = app.state.workspace
    job = fit(ws, "River")
    first = after(now(), -91 * DAY)
    with monkeypatch.context() as earlier, ws.db.transaction() as conn:
        earlier.setattr(profiles, "now", lambda: first)
        profiles.save(conn, profiles.company(conn, job)[0], "codex", finding()["lines"])
    old = profiles.profile(ws.db, job)
    answer = finding()
    answer["lines"][1:] = [line | change for line in answer["lines"][1:]]

    async def search(helper, grant, sent, schema, check):
        """Return the same company with only one usable line."""
        await check(True)
        return {"urls": [URL], "proposal": {"companies": [answer]}}

    press(loopback, "open", job)
    await lookups.run(ws, search)
    saved = profiles.profile(ws.db, job)
    assert saved["attempted_at"] and saved == old | {
        "attempted_at": saved["attempted_at"],
        "version": 2,
    }
    later = after(saved["attempted_at"], 91 * DAY)
    monkeypatch.setattr(lookups, "now", lambda: later)
    monkeypatch.setattr(profiles, "now", lambda: later)
    answer["lines"] = answer["lines"][:1]
    press(loopback, "open", job)
    await lookups.run(ws, search)
    updated = profiles.profile(ws.db, job)
    assert updated["checked_at"] == later and updated["program"] == "claude"
    assert updated["attempted_at"] is None and len(updated["lines"]) == 1


async def test_an_empty_refresh_waits_another_90_days(app, loopback, monkeypatch):
    """The days count from the last try, also while the earlier lines stay."""
    ws = app.state.workspace
    job = fit(ws, "River")
    stamp = first = now()
    for module in (lookups, profiles):
        monkeypatch.setattr(module, "now", lambda: stamp)
    with ws.db.transaction() as conn:
        profiles.save(conn, profiles.company(conn, job)[0], "claude", FOUND[0])
    stamp = after(first, 91 * DAY)
    press(loopback, "open", job)
    await lookups.run(ws, nothing)
    assert profiles.profile(ws.db, job)["lines"]
    stamp = after(first, 180 * DAY)
    assert not see(loopback, job)["due"]
    stamp = after(first, 181 * DAY)
    assert see(loopback, job)["due"]


async def test_another_model_ends_the_wait_after_a_refused_one(app, loopback):
    """The page says to choose another, so that has to help every company."""
    ws = app.state.workspace
    job, other = fit(ws, "River"), fit(ws, "Meadow")

    async def refused(helper, grant, sent, schema, check):
        """The plan has no such model."""
        await check(True)
        return {"code": "model_unavailable"}

    press(loopback, "open", job)
    await lookups.run(ws, refused)
    assert opened(loopback, other).status_code == 409
    ws.set_settings("preparation", {"models": {"claude": "sonnet"}})
    assert opened(loopback, other).is_success


def test_delete_cannot_erase_newer_lines(app, loopback):
    """The preview and the displayed profile can refresh at different times."""
    ws = app.state.workspace
    job = add_job(ws, company="Birch")["id"]
    with ws.db.transaction() as conn:
        key, _ = profiles.company(conn, job)
        profiles.save(conn, key, "claude", finding()["lines"])
    old = see(loopback, job)["digest"]
    with ws.db.transaction() as conn:
        profiles.save(conn, key, "claude", finding()["lines"][:2])
    for change in ({"digest": old}, {"expected_version": 1}):
        response = send(loopback, "delete", job, **change)
        assert response.status_code == 409
        assert response.json()["error"]["message"] == "Read the company search again."
    assert len(profiles.profile(ws.db, job)["lines"]) == 2


@pytest.mark.parametrize("released", [False, True])
def test_deleting_one_company_keeps_the_other_search(app, loopback, released):
    """Deleting one name cannot drop another company's request or result."""
    ws = app.state.workspace
    birch, clover = fit(ws, "Birch"), fit(ws, "Clover")
    press(loopback, "check", clover)
    if not released:
        press(loopback, "delete", birch)
    work, _ = lookups._next(ws)
    lookups._check(ws, work, True)
    if released:
        press(loopback, "delete", birch)
    lookups._check(ws, work, False)
    lookups._finish(ws, work, FOUND, None)
    assert profiles.profile(ws.db, clover)["lines"]
    assert profiles.profile(ws.db, birch) is None


def test_forgetting_during_another_look_says_nothing_of_a_failure(app, loopback):
    """The person ended it, so there is nothing to try again."""
    ws = app.state.workspace
    job = fit(ws, "Birch")
    press(loopback, "check", job)
    work, _ = lookups._next(ws)
    lookups._check(ws, work, True)
    press(loopback, "delete", job)
    lookups._finish(ws, work, FOUND, None)
    assert not profiles.profile(ws.db, job) and see(loopback, job)["code"] is None


def test_delete_cancels_the_matching_request_across_cities(app, loopback):
    """Forgetting a name in one city also cancels a waiting press in another."""
    ws = app.state.workspace
    first = add_job(ws, company="Birch", location="Berlin")["id"]
    second = add_job(ws, company="Birch GmbH", location="Bonn")["id"]
    press(loopback, "check", second)
    work, _ = lookups._next(ws)
    press(loopback, "delete", first)
    assert not lookups._next(ws)
    with pytest.raises(DomainError):
        lookups._check(ws, work, True)


async def test_one_search_at_a_time_and_each_page_says_whose(app, loopback):
    """Neither another window nor another job can start a second one meanwhile."""
    ws = app.state.workspace
    birch, other = fit(ws, "Birch"), fit(ws, "Clover")
    seen = []

    def states():
        """What both job pages read now."""
        views = [see(loopback, job) for job in (birch, other)]
        return [(view["running"], view["code"], view["due"]) for view in views]

    async def fail(helper, grant, sent, schema, check):
        """Look while the program searches, then end without an answer."""
        await check(True)
        helper.begin(AiRun(purpose="web_search", program="claude", model="opus", effort="medium"))
        seen.append(states())
        for job in (birch, other):
            assert send(loopback, "check", job).status_code == 409
        helper.end("web_search")
        return {"code": "timeout"}

    press(loopback, "open", birch)
    assert states() == [("waiting", None, False), ("another_waiting", None, False)]
    work = lookups._next(ws)
    assert opened(loopback, birch).status_code == opened(loopback, other).status_code == 409
    assert lookups._next(ws) == work
    await lookups.run(ws, fail)
    assert seen == [[("company", None, False), ("another", None, False)]]
    assert states() == [(None, "timeout", False), (None, None, True)]


async def test_a_web_search_of_a_chat_is_no_company_search(app, loopback):
    """It holds the one child for a moment. The press waits for it, also through a pause."""
    ws = app.state.workspace
    job = add_job(ws, company="Birch")["id"]
    run = AiRun(purpose="web_search", program="claude", model="opus", effort="medium")
    ws.helper.begin(run)
    assert see(loopback, job)["running"] == "busy"
    ws.helper.end("web_search")
    # The chat already holds the lock during sign-in, before the helper counts it.
    with (chai_home() / "web.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        press(loopback, "check", job)
        await lookups.run(ws, web_run.search)
        ws.helper.begin(run)
        for paused in (True, False):
            ws.discovery.set_automation(paused)
            view = see(loopback, job)
            assert (view["running"], view["code"]) == ("waiting", None)
            assert bool(lookups._next(ws)) != paused
        ws.helper.end("web_search")
    press(loopback, "off")
    ws.discovery.set_automation(True)
    refused = send(loopback, "check", job)
    assert refused.json()["error"]["message"] == "Resume chai on this computer first."
