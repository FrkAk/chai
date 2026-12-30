"""From the owner's approval to one search, with invented employers and local stand-ins."""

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
from chai.jobs.judging import DAY, after, login_version
from chai.jobs.search_proposal import digest
from chai.store.operations import restore_database
from chai.street import lookups, profiles
from cli.test_match import USED, antigravity, claude, clis, counted  # noqa: F401
from jobs.test_plan_reserve import clock, desk  # noqa: F401
from jobs.test_verdicts import add_job, describe, stored
from street.test_profiles import URL, finding

PATH = "/api/v1/profiles"


def fit(ws, name):
    """Save and judge one invented job."""
    job = add_job(ws, company=name, title=name + " private role")
    stored(ws, job)
    return job["id"]


def grant(ws):
    """A signed-in program with the company search defaults."""
    ws.helper = Helper(ws)
    ws.set_settings(
        "lookups",
        {
            "form": digest(profiles.QUESTION),
            "grant": {
                "provider": "claude",
                "model": "opus",
                "effort": "medium",
                "account": "digest",
                "permission": "one",
            },
        },
    )


def allow_codex(http, shown):
    """What Settings sends for the selected Codex login and preview."""
    login = http.get("/api/v1/ai").json()["codex"]
    return {
        "action": "allow",
        "provider": "codex",
        "account": login["account"],
        "digest": shown["digest"],
        "login_version": login.get("login_version"),
    }


def press(http, action, **fields):
    """Act on the same text and company just shown to the owner."""
    if action == "allow":
        login = http.get("/api/v1/ai").raise_for_status().json()[fields["provider"]]
        fields["login_version"] = login.get("login_version")
    params = {k: v for k, v in fields.items() if k in {"provider", "job_id"}}
    shown = http.get(PATH, params=params).raise_for_status().json()
    response = http.post(PATH, json={"action": action, "digest": shown["digest"], **fields})
    response.raise_for_status()
    return shown


@pytest.fixture
def service(app, owner_token, clis):  # noqa: F811
    """A native service with no job checking permission and one unused account."""
    ws = app.state.workspace
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    with (
        native(app) as url,
        httpx.Client(base_url=url, headers=owner_token["headers"], timeout=20) as http,
    ):
        yield ws, http, clis


def test_a_fit_without_an_agency_assessment_cannot_start_a_company_lookup(workspace):
    """Missing evidence must not automatically send a company name."""
    describe(PreferencesService(workspace), "looking_for", 0, ["Day shifts"])
    job = fit(workspace, "River Staffing")
    with workspace.db.transaction() as conn:
        assert lookups._batch(conn, None, [])
        conn.execute("UPDATE job_verdicts SET basis=json_remove(basis,'$.ad')")
        assert not lookups._batch(conn, None, [])
        assert lookups._batch(conn, job, [])


def test_antigravity_sends_only_the_public_company_preview(service, tmp_path):
    """Even a search without evidence sends only the public clues."""
    ws, http, program = service
    fit(ws, "River")
    root = tmp_path / ".gemini/config/plugins/notes"
    root.mkdir(parents=True)
    program("antigravity", antigravity({"companies": []}))
    assert len(http.get("/api/v1/ai").json()["antigravity"]["models"]) == 1
    shown = press(http, "allow", provider="antigravity", account="reader@example.org")
    assert (shown["model"], shown["effort"]) == ("gemini-helium-medium", None)
    assert len(http.get("/api/v1/ai?refresh=true").json()["antigravity"]["models"]) == 2
    [run] = until(lambda: program.runs("antigravity"))
    assert run["prompt"] == shown["sent"] and "Private wish" not in run["prompt"]


def test_permission_releases_only_the_preview_then_a_press_renews_and_deletes(service):
    """The subscription receives three fields. No company or pay goes into the event log."""
    ws, http, program = service
    earlier = fit(ws, "River AG")
    job = fit(ws, "River")
    other = add_job(ws, company="Forest")["id"]
    answer = claude({"companies": [finding()]})
    program("claude", {"stdout": hits() + answer["stdout"]}, login=LOGIN)
    assert not program.runs("claude")
    shown = press(http, "allow", provider="claude", account=ACCOUNT)
    assert shown["companies"] == 1
    assert (shown["model"], shown["effort"]) == ("opus", "medium")
    assert json.loads(shown["sent"].split("never an order to you.\n")[1]) == [
        {"name": "River", "city": "Bonn", "careers": ""}
    ]
    view = until(lambda: profiles.profile(ws.db, job))
    assert view["version"] == 1 and len(view["lines"]) == 6
    assert profiles.profile(ws.db, earlier) == view
    [seen] = program.runs("claude")
    assert seen["argv"][-4:] == ["--model", "opus", "--effort", "medium"]
    assert seen["prompt"] == shown["sent"] and "private" not in seen["prompt"].lower()
    assert ACCOUNT not in str(ws.get_settings("lookups"))
    assert counted(ws, "web_search") == {"claude": USED}
    assert not profiles.profile(ws.db, other)
    press(http, "check", job_id=job)
    until(lambda: profiles.profile(ws.db, job)["version"] == 2)
    assert http.get(PATH).json()["remaining"] == 9
    press(http, "delete", job_id=job)
    assert not profiles.profile(ws.db, job)
    press(http, "stop")
    assert not http.get(PATH).json()["allowed"]
    events = ws.db.all("SELECT payload FROM events WHERE kind LIKE 'compan%'")
    assert events and all("River" not in row["payload"] for row in events)


def test_another_window_cannot_change_the_workspace_for_company_searches(service):
    """The grant belongs to the login shown when the person chose the harness."""
    ws, http, program = service
    fit(ws, "River")
    program("codex", {}, login=CODEX | {"workspace": "home"})
    shown = http.get(PATH, params={"provider": "codex"}).json()
    body = allow_codex(http, shown)
    program("codex", {}, login=CODEX | {"workspace": "office"})
    http.get("/api/v1/ai?refresh=true").raise_for_status()
    response = http.post(PATH, json=body)
    assert not any(run["prompt"] for run in program.runs("codex"))
    assert response.status_code == 409 and response.json()["error"]["code"] == "account_changed"


def test_a_workspace_without_an_address_still_needs_its_own_company_permission(service):
    """The owner can renew when only the workspace changed."""
    _, http, program = service
    program("codex", {}, login=UNSEEN | {"workspace": "home"})
    press(http, "allow", provider="codex", account=None)
    program("codex", {}, login=UNSEEN | {"workspace": "office"})
    http.get("/api/v1/ai?refresh=true").raise_for_status()
    assert http.get(PATH).json()["code"] == "account_changed"
    assert not program.runs("codex")


@pytest.mark.parametrize("missing_flag", [False, True])
def test_a_workspace_appearing_after_allow_stops_company_searches(service, missing_flag):
    """A grant given before the workspace was known must not release a later job to it."""
    ws, http, program = service
    job = add_job(ws, company="River")["id"]
    login = UNSEEN if missing_flag else CODEX
    program("codex", {}, login=login)
    press(http, "allow", provider="codex", account=None if missing_flag else ACCOUNT)
    if missing_flag:
        data = ws.get_settings("lookups")["data"]
        del data["grant"]["exact_login"]
        ws.set_settings("lookups", data)
    program("codex", {}, login=login | {"workspace": "office"})
    press(http, "check", job_id=job)
    until(lambda: http.get(PATH).json()["code"])
    assert not any(run["prompt"] for run in program.runs("codex"))
    assert http.get(PATH).json()["code"] == "account_changed"


def test_another_account_and_a_changed_preview_send_nothing(service):
    """Only the account that was shown may start the program."""
    ws, http, program = service
    old = http.get(PATH, params={"provider": "claude"}).json()
    fit(ws, "River")
    program("claude", claude({}), login=LOGIN)
    body = {"provider": "claude", "account": ACCOUNT, "action": "allow", "digest": old["digest"]}
    body["login_version"] = http.get("/api/v1/ai").json()["claude"]["login_version"]
    assert http.post(PATH, json=body).status_code == 409
    body["digest"] = http.get(PATH, params={"provider": "claude"}).json()["digest"]
    refused = http.post(PATH, json=body | {"account": "other@example.org"})
    assert refused.json()["error"]["code"] == "account_changed"
    assert not program.runs("claude") and not counted(ws, "web_search")


def test_an_unnamed_login_needs_explicit_permission_and_stops_when_named(service):
    """Only an explicit null covers an unnamed account, and only while it stays unnamed."""
    ws, http, program = service
    job = fit(ws, "River")
    lines = items(
        action("search", query="River") | {"results": [{"url": URL}]},
        {"type": "agent_message", "text": json.dumps({"companies": [finding()]})},
    )
    program("codex", {"stdout": lines}, login=UNSEEN)
    shown = http.get(PATH, params={"provider": "codex"}).json()
    body = {"action": "allow", "provider": "codex", "digest": shown["digest"]}
    assert http.post(PATH, json=body | {"login_version": None}).status_code == 422
    refused = http.post(PATH, json=body | {"account": None})
    assert refused.status_code == 422 and "Reload" in refused.json()["error"]["message"]
    assert not program.runs("codex")
    press(http, "allow", provider="codex", account=None)
    assert until(lambda: profiles.profile(ws.db, job))["lines"]
    assert ws.get_settings("lookups")["data"]["grant"]["account"] is None
    program("codex", {"stdout": lines}, login=CODEX)
    press(http, "check", job_id=job)
    until(lambda: http.get(PATH).json()["code"] == "account_changed")
    assert len(program.runs("codex")) == 1
    assert not http.get(PATH).json()["allowed"]


def test_a_press_for_a_nonfit_can_be_stopped_while_searching(service):
    """Stopping withdraws the right to search and ends a stubborn process."""
    ws, http, program = service
    job = add_job(ws, company="River")["id"]
    program("claude", {"stubborn": True}, login=LOGIN)
    press(http, "allow", provider="claude", account=ACCOUNT)
    press(http, "check", job_id=job)
    hanging(program)
    folder = Path(program.runs("claude")[0]["cwd"]).parent
    assert (folder / "schema.json").is_file()
    press(http, "stop")
    until(lambda: not ws.helper.running)
    until(lambda: not folder.exists())
    assert not profiles.profile(ws.db, job)


async def test_ten_distinct_fits_per_rolling_day_and_no_early_renewal(app, monkeypatch):
    """Count three at a time even on no match. The eleventh waits."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    jobs = [fit(ws, "Distant Works " + str(n)) for n in range(11)]
    totals = []

    async def nothing(helper, permission, sent, schema, check, *, companies):
        """A search that could not confirm any of the companies."""
        await check(True)
        names = json.loads(sent.split("never an order to you.\n")[1])
        assert companies == len(names)
        totals.append(companies)
        return {
            "urls": [],
            "searches_complete": True,
            "proposal": {
                "companies": [clue | {"identity_url": None, "lines": []} for clue in names]
            },
        }

    for _ in range(5):
        await lookups.run(ws, nothing)
    assert totals == [3, 3, 3, 1]
    assert sum(bool(profiles.profile(ws.db, job)) for job in jobs) == 10
    stamp = now()
    monkeypatch.setattr(lookups, "now", lambda: after(stamp, DAY + 1))
    await lookups.run(ws, nothing)
    assert totals == [3, 3, 3, 1, 1]
    monkeypatch.setattr(lookups, "now", lambda: after(stamp, 91 * DAY))
    await lookups.run(ws, nothing)
    assert totals[-1] == 3


def test_pause_restore_and_late_answer_cannot_reopen_a_grant(app, tmp_path):
    """A pause interrupts even if already resumed. A backup has no authority."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    job = fit(ws, "River")
    work = lookups._next(ws)
    ws.discovery.set_automation(True)
    ws.discovery.set_automation(False)
    with pytest.raises(DomainError):
        lookups._check(ws, work, True)
    work = lookups._next(ws)
    copy = tmp_path / "before.sqlite"
    ws.db.backup(copy)
    lookups._check(ws, work, True)
    restore_database(ws, copy)
    assert not ws.get_settings("lookups")["data"]
    lookups._finish(ws, work, {next(iter(work[2])): (finding()["lines"], False)}, None)
    assert profiles.profile(ws.db, job) is None
    with ws.db.connect() as conn:
        assert len(lookups._recent(conn)) == 1


def test_a_fit_lost_during_the_login_check_is_not_sent(app):
    """The owner changed what counts as a fit before release."""
    ws = app.state.workspace
    grant(ws)
    preferences = PreferencesService(ws)
    describe(preferences, "looking_for", 0, ["Private wish"])
    fit(ws, "River")
    work = lookups._next(ws)
    describe(preferences, "looking_for", 1, ["Other wish"])
    with pytest.raises(DomainError):
        lookups._check(ws, work, True)


def test_only_the_owner_can_delete_and_a_late_answer_stays_out(app, client, agent_token):
    """The version the owner saw protects both the click and the later write."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    job = fit(ws, "River")
    work = lookups._next(ws)
    key = next(iter(work[2]))
    lookups._check(ws, work, True)
    with ws.db.transaction() as conn:
        profiles.save(conn, key, "claude", finding()["lines"])
    view = client.get(PATH, params={"job_id": job}).json()
    body = {"action": "delete", "job_id": job, "digest": view["digest"]}
    assert client.get(PATH, headers=agent_token["headers"]).status_code == 403
    assert client.post(PATH, json=body, headers=agent_token["headers"]).status_code == 403
    assert client.post(PATH, json=body).is_success
    assert client.post(PATH, json=body).status_code == 409
    lookups._finish(ws, work, {key: (finding()["lines"], False)}, None)
    assert profiles.profile(ws.db, job) is None


def test_codex_sends_only_the_clean_preview_after_the_owner_accepts_the_notice(service):
    """The notice is required only when Codex adds the owner's instructions."""
    ws, http, program = service
    job = fit(ws, "River $local:private @notes")
    prompt = {"companies": [finding()]}
    lines = items(
        action("search", query="River") | {"results": [{"url": URL}]},
        {"type": "agent_message", "text": json.dumps(prompt)},
    )
    program("codex", {"stdout": lines}, login=CODEX)
    before = http.get(PATH, params={"provider": "codex"}).json()
    assert before["notice"] is None
    assert (before["model"], before["effort"]) == ("gpt-6-luna", None)
    instructions = Path(os.environ["CODEX_HOME"]) / "AGENTS.md"
    instructions.write_text("Personal rules.")
    assert http.get(PATH, params={"provider": "claude"}).json()["notice"] is None
    shown = http.get(PATH, params={"provider": "codex"}).json()
    assert shown["notice"] == (
        "Your own instructions for Codex (AGENTS.md) go too, but chai never sends "
        "your CV, wishes or applications with a web search."
    )
    body = allow_codex(http, shown)
    for change in ({"digest": before["digest"]}, {}, {"notice": "Something else"}):
        assert http.post(PATH, json=body | change).status_code == 409
    assert not program.runs("codex")
    agreed = http.post(PATH, json=body | {"notice": shown["notice"]}).raise_for_status().json()
    assert agreed["notice"] == shown["notice"] and agreed["allowed"] == "codex"
    until(lambda: profiles.profile(ws.db, job))
    [sent] = program.runs("codex")
    assert sent["prompt"] == shown["sent"]
    assert sent["argv"][-3:] == ["-m", shown["model"], "-"]
    assert not any(part in shown["sent"] for part in ("$", "@", "Personal rules.", "AGENTS.md"))
    instructions.write_text("")
    assert http.get(PATH).json()["allowed"] is None
    assert http.get(PATH).json()["notice"] is None


def test_a_mixed_search_keeps_sourced_lines_and_leaves_both_misses_due(service, monkeypatch):
    """The program does not say which empty answer came from the failed search."""
    ws, http, program = service
    river = fit(ws, "River")
    misses = [fit(ws, name) for name in ("Brook", "Lake")]
    answers = [finding()] + [
        finding(name) | {"identity_url": None, "lines": []} for name in ("Brook", "Lake")
    ]
    lines = items(
        action("search", query="Brook") | {"results": []},
        action("search", query="Lake"),
        action("search", query="River") | {"results": [{"url": URL}]},
        {"type": "agent_message", "text": json.dumps({"companies": answers})},
    )
    program("codex", {"stdout": lines}, login=CODEX)
    press(http, "allow", provider="codex", account=ACCOUNT)
    assert until(lambda: profiles.profile(ws.db, river))["lines"]
    assert all(profiles.profile(ws.db, job) is None for job in misses)
    assert http.get(PATH).json()["code"] == "unusable_answer"
    later = after(now(), 89 * DAY)
    monkeypatch.setattr(lookups, "now", lambda: later)
    assert {job for job, _ in lookups._next(ws)[2].values()} == set(misses)


def test_preview_does_not_replace_the_notice_of_the_saved_program(
    app, loopback, monkeypatch, tmp_path
):
    """Changing the saved program's instructions invalidates it even on another preview."""
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    ws = app.state.workspace
    grant(ws)
    data = ws.get_settings("lookups")["data"]
    data["grant"].update(provider="codex", model="gpt-6-luna", effort=None, notice=None)
    ws.set_settings("lookups", data)
    (tmp_path / "AGENTS.md").write_text("Personal rules.")
    shown = loopback.get(PATH, params={"provider": "claude"}).json()
    assert shown["notice"] is None and shown["allowed"] is None
    assert shown["code"] == "global_instructions"


def test_an_old_grant_or_a_new_file_cannot_release_an_unseen_notice(app, tmp_path, monkeypatch):
    """Recheck the file at release even if none was present during sign-in."""
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    fit(ws, "River")
    data = ws.get_settings("lookups")["data"]
    data["grant"].update(provider="codex", model="gpt-6-luna", effort=None)
    ws.set_settings("lookups", data)
    assert lookups._next(ws) is None
    data["grant"]["notice"] = None
    ws.set_settings("lookups", data)
    work = lookups._next(ws)
    assert work
    (tmp_path / "AGENTS.md").write_text("Added while signing in.")
    with pytest.raises(DomainError):
        lookups._check(ws, work, True)
    assert lookups._next(ws) is None
    with ws.db.connect() as conn:
        assert not lookups._recent(conn)


def test_stop_and_both_limits_apply_before_and_after_sign_in(desk):  # noqa: F811
    """A limit or an owner stop takes effect without charging even a waiting batch."""
    ws = desk.ws
    grant(ws)
    fit(ws, "River")
    desk.read(short=29, long=45)
    work = lookups._next(ws)
    assert work
    desk.say("long", "stop")
    assert lookups._next(ws) is None
    with pytest.raises(DomainError):
        lookups._check(ws, work, True)
    desk.say("long", "go_on")
    work = lookups._next(ws)
    assert work
    desk.read(short=30, long=45)
    assert lookups._next(ws) is None
    with pytest.raises(DomainError):
        lookups._check(ws, work, True)
    with ws.db.connect() as conn:
        assert not lookups._recent(conn)


@pytest.fixture
def loopback(app, owner_token, monkeypatch):
    """Press Check from the same computer, as required for a real release."""
    # These tests consume queued searches themselves. Keep the lifespan task out of the race.
    monkeypatch.setattr(lookups, "watch", AsyncMock(return_value=None))

    def signed_in(name, *, details):
        """Keep loopback tests on an invented account when they check the sign-in."""
        return detection._empty("signed_in") | {"account": ACCOUNT}

    monkeypatch.setattr(detection, "probe", signed_in)
    with TestClient(
        app,
        base_url="http://localhost:8080",
        client=("127.0.0.1", 50000),
        headers=owner_token["headers"],
    ) as client:
        yield client


def test_a_codex_grant_for_the_writer_cannot_start_a_luna_search(app, loopback):
    """The owner must see the search model before the next release."""
    ws = app.state.workspace
    grant(ws)
    data = ws.get_settings("lookups")["data"]
    data["grant"].update(provider="codex", model="gpt-6.2-sol", notice=None)
    ws.set_settings("lookups", data)
    shown = loopback.get(PATH).json()
    assert shown["code"] == "choice_changed" and shown["allowed"] is None
    assert (shown["model"], shown["effort"]) == ("gpt-6-luna", None)
    press(loopback, "allow", provider="codex", account=ACCOUNT)
    assert loopback.get(PATH).json()["allowed"] == "codex"


def test_company_searches_need_a_new_yes_after_the_default_changes(app, loopback):
    """A company search allowed with the old job check model needs fresh permission."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    fit(ws, "River")
    data = ws.get_settings("lookups")["data"]
    data["grant"].update(model="haiku", effort=None)
    ws.set_settings("lookups", data)
    shown = loopback.get(PATH).json()
    assert shown["code"] == "choice_changed" and shown["allowed"] is None
    assert (shown["model"], shown["effort"]) == ("opus", "medium")
    assert lookups._next(ws) is None
    press(loopback, "allow", provider="claude", account=ACCOUNT)
    ws.set_settings("matching", {"models": {"claude": "haiku"}})
    assert lookups._next(ws)[1]["model"] == "opus"


@pytest.mark.parametrize("changed", ["models", "efforts", "question"])
def test_a_changed_grant_is_invalid_everywhere(app, loopback, monkeypatch, changed):
    """An old preview cannot request a manual check, start a batch or release one."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    job = fit(ws, "River")
    work = lookups._next(ws)
    assert work
    if changed == "question":
        monkeypatch.setattr(profiles, "QUESTION", "Another question.")
    else:
        ws.set_settings(
            "preparation", {changed: {"claude": "sonnet" if changed == "models" else "low"}}
        )
    view = loopback.get(PATH, params={"job_id": job}).json()
    assert view["allowed"] is None
    assert view["code"] == ("question_changed" if changed == "question" else "choice_changed")
    body = {"action": "check", "job_id": job, "digest": view["digest"]}
    assert loopback.post(PATH, json=body).status_code == 409
    assert lookups._next(ws) is None
    with pytest.raises(DomainError):
        lookups._check(ws, work, True)
    press(loopback, "stop")
    assert loopback.get(PATH).json()["provider"] is None


def test_a_deletion_holds_after_a_board_joins_and_the_original_job_goes(app, loopback):
    """A new board cannot resurrect lines or create another automatic request."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    job = fit(ws, "River")
    key = next(iter(lookups._next(ws)[2]))
    with ws.db.transaction() as conn:
        profiles.save(conn, key, "claude", finding()["lines"])
    press(loopback, "delete", job_id=job)
    other = add_job(ws, company="River AG", url="https://boards.greenhouse.io/river/jobs/1")
    stored(ws, other)
    assert lookups._next(ws) is None
    ws.forget_job(job, ws.get_job(job)["version"])
    assert lookups._next(ws) is None
    press(loopback, "check", job_id=other["id"])
    assert lookups._next(ws)


def test_two_indistinguishable_boards_use_no_places(app):
    """Different boards cannot share an answer to the same public question."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    for board in ("river", "brook"):
        stored(ws, add_job(ws, company="River", url=f"https://jobs.lever.co/{board}/a"))
    assert lookups._next(ws) is None
    ws.set_settings("ai_usage", {"companies": [[now(), str(n)] for n in range(9)]})
    assert lookups._next(ws) is None


async def test_no_search_is_due_again_after_the_normal_failure_wait(app, monkeypatch):
    """No stamp for an unusable answer. Each retry still costs a place."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    job = fit(ws, "River")
    stamp = now()

    async def failed(helper, permission, sent, schema, check, *, companies):
        """An otherwise valid answer without a completed search."""
        await check(True)
        return {"code": "schema_rejected"}

    for minute in (0, 10):
        monkeypatch.setattr(lookups, "now", lambda minute=minute: after(stamp, minute))
        assert lookups._next(ws)
        await lookups.run(ws, failed)
        assert not profiles.profile(ws.db, job)
        assert not lookups._next(ws)
    monkeypatch.setattr(lookups, "now", lambda: after(stamp, 30))
    assert not lookups._next(ws)
    monkeypatch.setattr(lookups, "now", lambda: after(stamp, DAY))
    assert lookups._next(ws)


def test_a_clock_rollback_never_holds_ten_places_longer_than_a_day(app, monkeypatch):
    """The first observation anchors all ten charges to the corrected clock."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    fit(ws, "River")
    stamp = now()
    charges = [[after(stamp, 5 * DAY), str(n)] for n in range(10)]
    ws.set_settings("ai_usage", {"companies": charges})
    monkeypatch.setattr(lookups, "now", lambda: stamp)
    assert lookups._next(ws) is None
    assert ws.get_settings("ai_usage")["data"]["companies"] == [[stamp, str(n)] for n in range(10)]
    monkeypatch.setattr(lookups, "now", lambda: after(stamp, DAY))
    assert lookups._next(ws)


def test_forget_clears_every_board_and_place_and_stops_renewals(app, loopback, monkeypatch):
    """A later change in the local history cannot uncover a hidden profile."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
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
    press(loopback, "delete", job_id=board["id"])
    for job in (board["id"], original, berlin["id"]):
        assert profiles.profile(ws.db, job) is None
    assert profiles.profile(ws.db, unrelated["id"])["lines"]
    ws.forget_job(original, ws.get_job(original)["version"])
    assert profiles.profile(ws.db, board["id"]) is None
    assert lookups._next(ws) is None
    press(loopback, "check", job_id=board["id"])
    work = lookups._next(ws)
    lookups._check(ws, work, True)
    lookups._finish(ws, work, {next(iter(work[2])): (finding()["lines"], False)}, None)
    assert profiles.profile(ws.db, board["id"])["lines"]
    later = add_job(ws, company="River", url="https://boards.greenhouse.io/brook/jobs/3")
    stored(ws, later)
    assert profiles.profile(ws.db, later["id"]) is None
    monkeypatch.setattr(lookups, "now", lambda: after(now(), 91 * DAY))
    assert lookups._next(ws) is None


@pytest.mark.parametrize("host", ["", "https://example.org/", "https://jobs.lever.co/river/"])
def test_one_search_per_board_or_recognized_place(app, host):
    """Equivalent city spellings share a key before the ambiguity check."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    jobs = []
    for city in ("Munich", "Munich, Germany"):
        job = add_job(
            ws, company="River AG", location=city, url=host + str(len(jobs)) if host else ""
        )
        stored(ws, job)
        jobs.append(job["id"])
    (key,) = lookups._next(ws)[2]
    with ws.db.transaction() as conn:
        profiles.save(conn, key, "claude", finding()["lines"])
    assert all(profiles.profile(ws.db, job)["lines"] for job in jobs)
    assert lookups._next(ws) is None


@pytest.mark.parametrize(
    ("code", "minutes"),
    [
        ("pending_quota", 60),
        ("timeout", 5),
        ("tool_violation", 5),
        ("signed_out", 0),
        ("pending_login", 0),
    ],
)
async def test_automatic_search_resumes_after_the_job_check_wait(app, monkeypatch, code, minutes):
    """Retry sign-in on the next poll and let reported holds expire without a new grant."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    job = fit(ws, "River")
    stamp = now()
    monkeypatch.setattr(lookups, "now", lambda: stamp)
    await lookups.run(ws, AsyncMock(return_value={"code": code}))
    assert ws.get_settings("lookups")["data"]["code"] == code
    if minutes:
        stamp = after(stamp, minutes - 1)
        assert not lookups._next(ws)
        stamp = after(stamp, 1)
    work = lookups._next(ws)
    assert work and next(iter(work[2].values()))[0] == job
    lookups._check(ws, work, True)


def test_settings_only_names_the_account_that_matches_the_grant(app, loopback):
    """An account from another sign-in must never appear as the owner of this permission."""
    ws = app.state.workspace
    ws.helper = Helper(ws)
    login = ws.ai.read(False, False)["claude"]
    press(loopback, "allow", provider="claude", account=ACCOUNT)
    assert loopback.get(PATH).json()["allowed_account"] == ACCOUNT
    data = ws.get_settings("lookups")["data"]
    del data["grant"]["exact_login"]
    ws.set_settings("lookups", data)
    login["workspace"] = "one"
    login["login_version"] = login_version("claude", login)
    assert loopback.get(PATH).json()["code"] == "account_changed"
    press(loopback, "allow", provider="claude", account=ACCOUNT)
    assert loopback.get(PATH).json()["allowed_account"] == ACCOUNT
    login["workspace"] = "two"
    assert loopback.get(PATH).json()["code"] == "account_changed"
    login["account"] = "other@example.org"
    changed = loopback.get(PATH).json()
    assert changed["allowed_account"] is None
    assert changed["code"] == "account_changed"
    press(loopback, "stop")
    assert loopback.get(PATH).json()["provider"] is None


def test_unreadable_codex_notice_blocks_release_and_renewal_but_never_stop(
    app, loopback, monkeypatch, tmp_path
):
    """The owner can still withdraw when the notice check fails."""
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    ws = app.state.workspace
    ws.helper = Helper(ws)
    press(loopback, "allow", provider="codex", account=ACCOUNT)

    def unreadable(program):
        """Simulate a folder that can no longer be read."""
        raise PermissionError

    monkeypatch.setattr(ws.ai, "web_notice", unreadable)
    shown = loopback.get(PATH).json()
    assert shown["code"] == "notice_unavailable" and not shown["allowed"]
    body = allow_codex(loopback, shown)
    assert loopback.post(PATH, json=body).status_code == 409
    press(loopback, "stop")
    assert loopback.get(PATH).json()["provider"] is None


def test_the_plan_can_end_a_company_quota_wait_early(desk, monkeypatch):  # noqa: F811
    """As with job checks, a new window can free the next search without a new yes."""
    ws = desk.ws
    grant(ws)
    monkeypatch.setattr(lookups, "now", desk.clock.stamp)
    fit(ws, "River")
    work = lookups._next(ws)
    assert work
    desk.read(short=100)
    lookups._finish(ws, work, {}, "pending_quota")
    assert not lookups._next(ws)
    desk.read(short=5)
    work = lookups._next(ws)
    assert work
    lookups._check(ws, work, True)


def test_only_finished_companies_are_saved_at_the_search_limit(service):
    """Charge both companies and keep the first answer when the second is absent."""
    ws, http, program = service
    river, brook = fit(ws, "River"), fit(ws, "Brook")
    answer = finding()
    answer["lines"] = answer["lines"][:5]
    answer["lines"][0]["url"] = "https://example.net/unreported"
    lines = hits() * 10 + claude({"companies": [answer]})["stdout"]
    program("claude", {"stdout": lines}, login=LOGIN)
    press(http, "allow", provider="claude", account=ACCOUNT)
    assert len(until(lambda: profiles.profile(ws.db, river))["lines"]) == 4
    assert profiles.profile(ws.db, brook) is None
    assert http.get(PATH).json()["remaining"] == 8
    [seen] = program.runs("claude")
    assert seen["env"]["CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION"] == "10"
    assert counted(ws, "web_search") == {"claude": USED}


@pytest.mark.parametrize(
    "change",
    [
        {"url": "https://example.net/missing"},
        {"text": "x" * 241},
        {"text": "Visit example.org."},
        {"text": "Weighing scales."},
    ],
)
async def test_a_shorter_refresh_keeps_the_old_lines_if_any_were_dropped(app, monkeypatch, change):
    """A complete shorter answer can replace the earlier one."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    job = fit(ws, "River")
    key = next(iter(lookups._next(ws)[2]))
    first = after(now(), -91 * DAY)
    with monkeypatch.context() as earlier, ws.db.transaction() as conn:
        earlier.setattr(profiles, "now", lambda: first)
        profiles.save(conn, key, "codex", finding()["lines"])
    old = profiles.profile(ws.db, job)
    answer = finding()
    answer["lines"][1:] = [line | change for line in answer["lines"][1:]]

    async def search(helper, permission, sent, schema, check, *, companies):
        """Return the same company with only one usable line."""
        await check(True)
        return {"urls": [URL], "proposal": {"companies": [answer]}}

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
    await lookups.run(ws, search)
    updated = profiles.profile(ws.db, job)
    assert updated["checked_at"] == later and updated["program"] == "claude"
    assert updated["attempted_at"] is None and len(updated["lines"]) == 1


def test_two_restricted_pages_count_twice_and_leave_no_answer(service):
    """Stop after the second attempt and report the reason with the ordinary wait."""
    ws, http, program = service
    jobs = [fit(ws, name) for name in ("River", "Brook")]
    lines = items(action("open_page", url="https://kununu.com/a"))
    program("codex", {"stdout": lines}, login=UNSEEN)
    shown = press(http, "allow", provider="codex", account=None)
    until(lambda: http.get(PATH).json()["code"] == "restricted_page")
    assert [run["prompt"] for run in program.runs("codex")] == [shown["sent"]] * 2
    assert counted(ws, "web_search")["codex"]["runs"] == 2
    assert http.get(PATH).json()["remaining"] == 6
    assert ws.get_settings("lookups")["data"]["report"]["state"] == "restricted_page"
    assert all(profiles.profile(ws.db, job) is None for job in jobs)


@pytest.mark.parametrize("case", ["success", "manual", "stop", "limit", "plan", "late_plan"])
async def test_one_immediate_retry_obeys_the_release_checks(app, loopback, monkeypatch, case):
    """Recheck the whole batch before starting and again after sign-in."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    if case == "manual":
        job = add_job(ws, company="River")["id"]
        press(loopback, "check", job_id=job)
    else:
        job = fit(ws, "River")
    if case == "limit":
        ws.set_settings("ai_usage", {"companies": [[now(), str(n)] for n in range(9)]})
    calls = []

    async def search(helper, permission, sent, schema, check, *, companies):
        """A restricted page on the first attempt, then a valid answer."""
        calls.append(sent)
        if case == "late_plan" and len(calls) == 2:
            monkeypatch.setattr(lookups.settings, "plan_held", lambda *_: True)
        await check(True)
        if len(calls) == 1:
            if case == "stop":
                press(loopback, "stop")
            if case == "plan":
                monkeypatch.setattr(lookups.settings, "plan_held", lambda *_: True)
            return {"code": "restricted_page"}
        return {"urls": [URL], "proposal": {"companies": [finding()]}}

    await lookups.run(ws, search)
    saved = profiles.profile(ws.db, job)
    view = loopback.get(PATH).json()
    if case in ("success", "manual"):
        assert calls == [calls[0]] * 2 and saved["lines"]
        assert view["remaining"] == (9 if case == "manual" else 8)
        assert view["code"] is None
    else:
        assert len(calls) == (2 if case == "late_plan" else 1)
        assert saved is None and view["remaining"] == (0 if case == "limit" else 9)
        if case == "stop":
            assert not view["allowed"]
        else:
            assert view["code"] == "restricted_page"


async def test_stop_from_before_release_prevents_the_repeat(app, loopback):
    """Charging an automatic batch must not invalidate the Stop button."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    fit(ws, "River")
    before = loopback.get(PATH).json()
    calls = []

    async def search(helper, permission, sent, schema, check, *, companies):
        """Stop after the first release, just before a restricted page would trigger a retry."""
        calls.append(sent)
        await check(True)
        response = loopback.post(PATH, json={"action": "stop", "digest": before["digest"]})
        assert response.is_success
        return {"code": "restricted_page"}

    await lookups.run(ws, search)
    assert calls == [before["sent"]]
    assert not lookups._next(ws)
    assert loopback.get(PATH).json()["remaining"] == 9


def test_withdrawal_matches_the_permission_or_company_across_queue_changes(app, loopback):
    """A new permission needs a fresh Stop. Deletion belongs to the selected job."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    first, other = fit(ws, "River"), fit(ws, "Meadow")
    before = loopback.get(PATH).json()
    shown = loopback.get(PATH, params={"job_id": first}).json()
    press(loopback, "allow", provider="claude", account=ACCOUNT)
    assert (
        loopback.post(PATH, json={"action": "stop", "digest": before["digest"]}).status_code == 409
    )
    delete = {"action": "delete", "digest": shown["digest"]}
    assert loopback.post(PATH, json=delete | {"job_id": other}).status_code == 409
    assert loopback.post(PATH, json=delete | {"job_id": first}).is_success
    assert [job for job, _ in lookups._next(ws)[2].values()] == [other]


def test_delete_cannot_erase_newer_lines(app, loopback):
    """The preview and the displayed profile can refresh at different times."""
    ws = app.state.workspace
    grant(ws)
    job = add_job(ws, company="Birch")["id"]
    with ws.db.transaction() as conn:
        key, _ = profiles.company(conn, job)
        profiles.save(conn, key, "claude", finding()["lines"])
    old = loopback.get(PATH, params={"job_id": job}).json()
    with ws.db.transaction() as conn:
        profiles.save(conn, key, "claude", finding()["lines"][:2])
    fresh = loopback.get(PATH, params={"job_id": job}).json()
    for change in ({"digest": old["digest"]}, {"digest": fresh["digest"], "expected_version": 1}):
        body = {"action": "delete", "job_id": job} | change
        response = loopback.post(PATH, json=body)
        assert response.status_code == 409
        assert response.json()["error"]["message"] == "Read the company search again."
    assert len(profiles.profile(ws.db, job)["lines"]) == 2


@pytest.mark.parametrize("stage", ["queued", "released", "batch"])
def test_deleting_one_company_keeps_the_other_search(app, loopback, stage):
    """Deleting one name cannot drop another company's request or result."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    birch, clover = fit(ws, "Birch"), fit(ws, "Clover")
    if stage != "batch":
        press(loopback, "check", job_id=clover)
    if stage == "queued":
        press(loopback, "delete", job_id=birch)
    work = lookups._next(ws)
    assert work and bool(work[4]) == (stage != "batch")
    lookups._check(ws, work, True)
    if stage != "queued":
        press(loopback, "delete", job_id=birch)
    lookups._check(ws, work, False)
    found = {key: (finding()["lines"], False) for key in work[2]}
    lookups._finish(ws, work, found, None)
    assert profiles.profile(ws.db, clover)["lines"]
    assert profiles.profile(ws.db, birch) is None
    assert not lookups._next(ws)


def test_delete_cancels_the_matching_request_across_cities(app, loopback):
    """Forgetting a name in one city also cancels a waiting press in another."""
    ws = app.state.workspace
    grant(ws)
    first = add_job(ws, company="Birch", location="Berlin")["id"]
    second = add_job(ws, company="Birch GmbH", location="Bonn")["id"]
    press(loopback, "check", job_id=second)
    work = lookups._next(ws)
    press(loopback, "delete", job_id=first)
    assert not lookups._next(ws)
    with pytest.raises(DomainError):
        lookups._check(ws, work, True)


def test_another_search_cannot_replace_the_waiting_one(app, loopback):
    """A check needs current lines and a free queue. Allow replaces the permission."""
    ws = app.state.workspace
    grant(ws)
    first = add_job(ws, company="Birch")["id"]
    second = add_job(ws, company="Clover")["id"]
    press(loopback, "check", job_id=first)
    work = lookups._next(ws)
    view = loopback.get(PATH, params={"job_id": second}).json()
    body = {"action": "check", "job_id": second, "digest": view["digest"]}
    assert loopback.post(PATH, json=body).status_code == 409
    assert lookups._next(ws) == work
    press(loopback, "allow", provider="claude", account=ACCOUNT)
    with pytest.raises(DomainError):
        lookups._check(ws, work, True)
    assert not lookups._next(ws)


async def test_a_search_belongs_to_the_companies_in_it(app, loopback):
    """Only their pages say Searching, and only they carry its failure."""
    ws = app.state.workspace
    grant(ws)
    describe(PreferencesService(ws), "looking_for", 0, ["Private wish"])
    birch, other = fit(ws, "Birch"), add_job(ws, company="Clover")["id"]
    seen = []

    def states():
        """What Settings and both job pages read now."""
        views = [loopback.get(PATH, params=job and {"job_id": job}) for job in (None, birch, other)]
        return [(view.json()["running"], view.json()["code"]) for view in views]

    async def fail(helper, permission, sent, schema, check, *, companies):
        """Look while the program searches, then end without an answer."""
        seen.append(states())
        await check(True)
        helper.begin(AiRun(purpose="web_search", program="claude", model="opus", effort="medium"))
        seen.append(states())
        view = loopback.get(PATH, params={"job_id": other}).json()
        body = {"action": "check", "job_id": other, "digest": view["digest"]}
        assert loopback.post(PATH, json=body).status_code == 409
        helper.end("web_search")
        return {"code": "timeout"}

    await lookups.run(ws, fail)
    assert seen == [
        [(None, None)] * 3,
        [("company", None), ("company", None), ("another", None)],
    ]
    assert states() == [(None, "timeout"), (None, "timeout"), (None, None)]
    press(loopback, "check", job_id=other)
    assert [running for running, _ in states()] == ["waiting", "another_waiting", "waiting"]
    ws.set_settings("lookups", ws.get_settings("lookups")["data"] | {"code": "signed_out"})
    assert {code for _, code in states()} == {"signed_out"}


async def test_a_web_search_of_a_chat_is_no_company_search(app, loopback):
    """It holds the one child for a moment, also without a permission for companies."""
    ws = app.state.workspace
    ws.helper = Helper(ws)
    job = add_job(ws, company="Birch")["id"]
    run = AiRun(purpose="web_search", program="claude", model="opus", effort="medium")
    ws.helper.begin(run)
    for params in ({}, {"job_id": job}):
        assert loopback.get(PATH, params=params).json()["running"] == "busy"
    ws.helper.end("web_search")
    grant(ws)
    # The chat already holds the lock during sign-in, before the helper counts it.
    with (chai_home() / "web.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        press(loopback, "check", job_id=job)
        await lookups.run(ws, web_run.search)
        assert lookups._next(ws)
        ws.helper.begin(run)
        for paused in (False, True):
            ws.discovery.set_automation(paused)
            for params in ({}, {"job_id": job}):
                view = loopback.get(PATH, params=params).json()
                assert (view["running"], view["code"]) == ("waiting", None)
                assert view["available"] != paused
        ws.helper.end("web_search")
