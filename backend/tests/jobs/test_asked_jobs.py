"""One job the owner asked to check now: each way its wish begins, waits, runs and ends."""

# ruff: noqa: F811 - clock, runner and ws are imported fixtures
from types import SimpleNamespace

import pytest

from chai.access import HELPER
from chai.actors import acting_as, token_actor
from chai.errors import DomainError
from chai.jobs.judging import CHECK_SECONDS, queue, reserve, settings
from chai.store.operations import restore_database
from jobs.test_matching_queue import (  # noqa: F401 - three are fixtures
    add,
    answer,
    change,
    clock,
    judge,
    report,
    rest,
    runner,
    take,
    ws,
)

OVER = CHECK_SECONDS + 60


def ask(ws, job_id, **more):
    """Press "Check it now" on the page of the job."""
    settings.ask(ws, None, settings.MatchingAsk(job_id=job_id, **more))


def seen(ws, job_id):
    """What the page of the job says of its wish, or None."""
    asked = {wish["job_id"]: wish["state"] for wish in settings.read(ws, None)["asked"]}
    return asked.get(job_id)


def refused(ws, job_id):
    """The code of a press that stores nothing."""
    before = ws.get_settings("matching_runtime")
    with pytest.raises(DomainError) as error:
        ask(ws, job_id)
    assert ws.get_settings("matching_runtime") == before
    return error.value.code


def store(ws, runner, job_id, verdict="fits"):
    """The runner's answer about the job: the code if chai refuses it."""
    with acting_as(runner):
        [item] = ws.judge_jobs(answer(ws, job_id, verdict))["items"]
    return item["error"]["code"] if "error" in item else None


def look_for_more(ws):
    """The owner adds a line, which makes every opinion outdated."""
    lines = [{"text": "Nights"}, {"text": "Early shifts"}]
    ws.preferences.update_preferences("looking_for", {"expected_version": 1, "items": lines})


@pytest.fixture
def off(ws):
    """The owner allowed checks and has turned them off."""
    change(ws, enabled=False)
    return ws


# How each state comes about, for a job whose earlier opinion no longer counts.
def waiting(desk):
    """Asked for, and nobody has taken it."""
    ask(desk.ws, desk.job)


def running(desk):
    """A runner has it."""
    waiting(desk)
    desk.clock.advance(1)
    assert take(desk.ws, desk.runner)["job"]["id"] == desk.job


def answered(desk):
    """Its opinion is stored, and the runner has not reported the run yet."""
    running(desk)
    desk.clock.advance(1)
    assert store(desk.ws, desk.runner, desk.job) is None


def failed(desk):
    """Its run ended without an opinion."""
    running(desk)
    report(desk.ws, desk.runner, "ready", desk.job)


STATES = {"waiting": waiting, "running": running, "answered": answered, "failed": failed}


def ready(desk):
    """The run is reported, whether or not it gave an opinion."""
    report(desk.ws, desk.runner, "ready", desk.job)


def signed_out(desk):
    """The run is reported as one that no model read."""
    report(desk.ws, desk.runner, "pending_login", desk.job)


def out_of_plan(desk):
    """The run is reported as one that met the limit of the plan."""
    report(desk.ws, desk.runner, "pending_quota", desk.job)


def helper_stops(desk):
    """chai's own runner is gone, by a crash or with chai itself."""
    settings.helper_stopped(desk.ws)


def six_minutes(desk):
    """Nobody says anything for longer than a run can take."""
    desk.clock.advance(OVER)


def a_day(desk):
    """The wish is as old as one can get."""
    desk.clock.advance(86400)


def clock_back(desk):
    """The clock of the computer is set back an hour."""
    desk.clock.advance(-3600)


def stop(desk):
    """ "Stop" while automatic checks are off already."""
    change(desk.ws, enabled=False)


def withdraw(desk):
    """The owner takes the permission back."""
    change(desk.ws, allowed=False)


def other_account(desk):
    """The owner allows another account."""
    change(desk.ws, provider="claude", allowed=True, account="other@example.org")


def pause(desk):
    """chai is paused."""
    desk.ws.discovery.set_automation(True)


def turn_on(desk):
    """The owner turns automatic checks on, for the program and account they allowed before."""
    change(desk.ws, provider="claude", allowed=True)


def other_setting(desk):
    """The owner changes what has nothing to do with this wish."""
    change(desk.ws, daily_limit=20)
    change(desk.ws, provider="claude", model="sonnet")


def put_aside(desk):
    """The owner decides without the AI."""
    desk.ws.set_triage(desk.job, "dismissed", None)


def own_agent(desk):
    """The person's own agent gives its opinion."""
    desk.clock.advance(1)
    with acting_as(token_actor("i", "Agent", "agent", "interactive")):
        judge(desk.ws, desk.job)


def again(desk):
    """A second press, as in another window."""
    desk.clock.advance(1)
    ask(desk.ws, desk.job)


def take_back(desk):
    """The owner no longer wants it checked."""
    ask(desk.ws, desk.job, take_back=True)


# What the page says afterwards in the order of STATES, "-" where the event cannot happen.
TABLE = {
    ready: "- failed None failed",
    signed_out: "- waiting None failed",
    out_of_plan: "- waiting None failed",
    helper_stops: "waiting failed None failed",
    six_minutes: "waiting failed None failed",
    a_day: "None None None None",
    clock_back: "waiting running None failed",
    stop: "None None None None",
    withdraw: "None None None None",
    other_account: "None None None None",
    pause: "None None None None",
    other_setting: "waiting running None failed",
    turn_on: "waiting running None failed",
    put_aside: "None running None None",
    own_agent: "None None None None",
    again: "waiting running waiting waiting",
    take_back: "None running None failed",
}


@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("event", TABLE, ids=lambda event: event.__name__)
def test_every_event_in_every_state(
    off,
    runner,
    clock,
    monkeypatch,
    event,
    state,
):
    """One job, checks are off: what the page says, and whether anything still holds them open."""
    after = dict(zip(STATES, TABLE[event].split(), strict=True))[state]
    if after == "-":
        pytest.skip("cannot happen")
    helper = token_actor(HELPER, "chai", "agent", "matching")
    off.db.execute("UPDATE api_tokens SET id=? WHERE id=?", (HELPER, runner.id))
    child = SimpleNamespace(
        process=True, asked=int, retry=int, running={}, state="starting", cancelled=0
    )
    monkeypatch.setattr(off, "helper", child)
    job = add(off, "Bakery")
    judge(off, job)
    clock.advance(1)
    desk = SimpleNamespace(ws=off, runner=helper, clock=clock, job=job)
    STATES[state](desk)
    assert str(seen(off, job)) == ("None" if state == "answered" else state)
    event(desk)
    assert str(seen(off, job)) == after
    if event in (pause, other_account, turn_on):
        return  # these say more than "off"
    # "answered" waits for the report with the tokens, and for that no longer than a run.
    still = state == "answered" and event in (
        clock_back,
        other_setting,
        put_aside,
        own_agent,
        take_back,
    )
    still |= event is own_agent and state == "running"
    assert (settings.helper_task(off) is not None) == (after in ("waiting", "running") or still)


def test_a_restore_forgets_every_wish(off, clock, tmp_path):
    """The backup asks for nothing, and the wishes on this computer were for other data."""
    job = add(off, "Bakery")
    ask(off, job)
    off.db.backup(tmp_path / "backup.sqlite")
    restore_database(off, tmp_path / "backup.sqlite")
    assert "asked" not in off.get_settings("matching_runtime")["data"]


def test_a_wish_passes_what_only_chai_holds_back(ws, runner, clock, monkeypatch):
    """The day's limit, the age of the ad, two tries today and a held plan; nothing follows it."""
    change(ws, daily_limit=2)
    old = add(ws, "Old", metadata={"published_at": "2025-01-01"})
    job, other = add(ws, "Bakery"), add(ws, "Mill")
    for name in (other, job):
        assert take(ws, runner)["job"]["id"] == name
        report(ws, runner, "failed", name)
        clock.advance(301)
    held = {"held_by": "long", "long": {"until": clock.stamp(86400)}}
    monkeypatch.setattr(reserve, "limits_view", lambda *_: held)
    assert take(ws, runner)["wait"] == "quota_reserved"
    ask(ws, job)
    clock.advance(1)
    ask(ws, old)
    ask(ws, job)  # a second press keeps its place
    for name in (job, old):
        released = take(ws, runner)
        assert released["job"]["id"] == name
        assert store(ws, runner, name) is None
        report(ws, runner, "ready", name)
    view = settings.read(ws, None)
    assert (view["used_today"], view["daily_limit"], view["asked"]) == (4, 2, [])
    assert take(ws, runner)["wait"] == "daily_limit"
    change(ws, daily_limit=150)
    assert take(ws, runner)["wait"] == "quota_reserved"


def test_while_off_only_the_asked_job_leaves(off, runner, clock):
    """A runner that has it may go on, one that asks again gets nothing, and then all is off."""
    job, _ = add(off, "Bakery"), add(off, "Mill")
    assert take(off, runner)["wait"] == "off"
    ask(off, job)
    assert take(off, runner)["job"]["id"] == job
    # The runner asks once more before it reads: "off" would tell it to drop the job.
    assert take(off, runner)["wait"] == "retry_later"
    assert settings.read(off, None)["checking"]
    assert store(off, runner, job) is None
    assert take(off, runner)["wait"] == "retry_later"
    report(off, runner, "ready", job, usage={"input_tokens": 900, "output_tokens": 60})
    assert take(off, runner)["wait"] == "off"
    assert settings.read(off, None)["used_today"] == 1


def test_a_press_joins_the_check_that_already_reads_the_ad(ws, runner, clock):
    """There is no second run, and the turn of the automatic check is given back with it."""
    job = add(ws, "Bakery")
    take(ws, runner)
    clock.advance(1)
    ask(ws, job)
    assert seen(ws, job) == "running"
    assert take(ws, runner)["wait"] == "retry_later"
    report(ws, runner, "pending_quota", job)
    history = ws.get_settings("matching_runtime")["data"]
    assert (history["handed"], history["started"]) == (0, [])
    assert seen(ws, job) == "waiting"


@pytest.mark.parametrize("state", ["waiting", "running"])
def test_turning_the_checks_on_keeps_what_the_person_asked_for(off, runner, clock, state):
    """Also an ad too old for the automatic checks, and a run that is on is not lost."""
    job = add(off, "Old", metadata={"published_at": "2025-01-01"})
    ask(off, job)
    if state == "running":
        take(off, runner)
    change(off, provider="claude", allowed=True)
    assert settings.read(off, None)["enabled"]
    if state == "waiting":
        assert take(off, runner)["job"]["id"] == job
    assert store(off, runner, job) is None


@pytest.mark.parametrize("joined", [False, True], ids=["asked", "joined"])
@pytest.mark.parametrize("change_first", [False, True], ids=["unusable", "changed"])
def test_a_run_that_gave_an_answer_is_the_only_one_of_its_press(
    ws, runner, clock, joined, change_first
):
    """It met the limit too, chai cannot use what it said, and the opinion from before stays."""
    job = add(ws, "Bakery")
    judge(ws, job, "fits")
    look_for_more(ws)  # so the automatic checks read it again too
    rest(ws, clock)
    clock.advance(1)
    if not joined:
        ask(ws, job)
    assert take(ws, runner)["job"]["id"] == job
    clock.advance(1)
    if joined:
        ask(ws, job)
    before = ws.get_job(job)["verdict"]
    value = answer(ws, job)
    if change_first:
        value.person_version = "0" * 64
    value.items[0].reason = ""
    with acting_as(runner):
        if change_first:
            with pytest.raises(DomainError):
                ws.judge_jobs(value)
        else:
            [item] = ws.judge_jobs(value)["items"]
            assert item["error"]["code"] == "verdict_reason"
    assert seen(ws, job) == "running"
    report(ws, runner, "pending_quota", job)
    assert ws.get_job(job)["verdict"] == before
    assert (seen(ws, job), settings.read(ws, None)["used_today"]) == ("failed", 1)


def test_a_doubt_in_place_of_a_refused_answer_leaves_the_opinion(off, runner, clock):
    """The runner sends a "no" without words of the ad once more as "maybe". A plain "maybe" counts."""
    job = add(off, "Bakery")
    judge(off, job, "fits")
    for refused, now in ((True, "fits"), (False, "maybe")):
        clock.advance(1)
        ask(off, job)
        take(off, runner)
        if refused:
            value = answer(off, job, "no_fit")
            value.items[0].points[0].quote = "Words of nobody"
            with acting_as(runner):
                assert not off.judge_jobs(value)["items"][0]["ok"]
        clock.advance(1)
        assert store(off, runner, job, "maybe") == ("not_handed_out" if refused else None)
        report(off, runner, "ready", job)
        assert off.get_job(job)["verdict"]["verdict"] == now


@pytest.mark.parametrize("reported", [True, False], ids=["reported", "report lost"])
@pytest.mark.parametrize("usable", [True, False], ids=["answer", "no answer"])
def test_a_wish_that_failed_leaves_later_automatic_checks_alone(
    ws, runner, clock, reported, usable
):
    """A later opinion counts. A rejected one leaves the previous opinion in place."""
    job = add(ws, "Bakery")
    judge(ws, job, "maybe")
    look_for_more(ws)
    clock.advance(1)
    ask(ws, job)
    value = answer(ws, job, "fits")
    invalid = value.items[0].model_copy(update={"reason": ""})
    take(ws, runner)
    with acting_as(runner):
        [item] = ws.judge_jobs(value.model_copy(update={"items": [invalid]}))["items"]
    assert item["error"]["code"] == "verdict_reason"
    if reported:
        report(ws, runner, "ready", job)
    clock.advance(OVER + 300)
    assert take(ws, runner)["job"]["id"] == job
    assert seen(ws, job) == "failed"
    before = ws.get_job(job)["verdict"]["judged_at"]
    with acting_as(runner):
        result = ws.judge_jobs(value if usable else value.model_copy(update={"items": [invalid]}))
        assert result["succeeded"] == int(usable)
    verdict = ws.get_job(job)["verdict"]
    assert (verdict["verdict"], verdict["judged_at"] > before) == (
        "fits" if usable else "maybe",
        usable,
    )


def test_a_limit_says_when_the_wish_goes_on(ws, runner, clock, monkeypatch):
    """A plan that is held until Friday holds the automatic checks only."""
    job = add(ws, "Bakery")
    held = {"held_by": "long", "long": {"until": clock.stamp(4 * 86400)}}
    monkeypatch.setattr(reserve, "limits_view", lambda *_: held)
    ask(ws, job)
    take(ws, runner)
    report(ws, runner, "pending_quota", job)
    assert settings.read(ws, None)["resume_at"] == clock.stamp(3600)
    clock.advance(3600)
    assert take(ws, runner)["job"]["id"] == job
    report(ws, runner, "pending_quota", job)
    ask(ws, job, take_back=True)
    assert settings.read(ws, None)["resume_at"] == held["long"]["until"]


def test_a_wish_takes_no_turn_of_the_automatic_checks(ws, runner, clock):
    """Whose turn comes next is decided by the checks that chai chose itself."""
    first, second = add(ws, "Bakery"), add(ws, "Mill")
    take(ws, runner)
    report(ws, runner, "ready", second)
    for state in ("pending_quota", "ready"):
        if state == "ready":
            clock.advance(3601)
        else:
            ask(ws, first)
        assert take(ws, runner)["job"]["id"] == first
        report(ws, runner, state, first)
        assert ws.get_settings("matching_runtime")["data"]["handed"] == 1


def test_an_automatic_check_of_the_same_job_is_not_the_wish(ws, runner, clock):
    """After a check that did not work, only a press asks for the job again."""
    job = add(ws, "Bakery")
    ask(ws, job)
    take(ws, runner)
    report(ws, runner, "ready", job)
    clock.advance(601)
    released = take(ws, runner)["job"]
    assert released["id"] == job
    assert ws.get_settings("matching_runtime")["data"]["handed"] == 1
    report(ws, runner, "pending_quota", job)
    assert ws.get_settings("matching_runtime")["data"]["handed"] == 0
    assert seen(ws, job) == "failed"


def test_a_lost_reply_or_a_repeated_report_gives_no_second_run(off, runner, clock):
    """Only another press checks the job again."""
    job = add(off, "Bakery")
    ask(off, job)
    take(off, runner)
    clock.advance(OVER)
    assert take(off, runner)["wait"] == "off"
    assert seen(off, job) == "failed"
    ask(off, job)
    take(off, runner)
    report(off, runner, "ready", job)
    report(off, runner, "ready", job)
    assert take(off, runner)["wait"] == "off"
    ask(off, job)
    report(off, runner, "ready", job)  # once more, late: the new wish has not begun
    assert seen(off, job) == "waiting"


def test_a_late_refusal_cannot_end_a_second_press_on_the_same_inputs(off, runner):
    """The inputs and clock can be identical. A new press still owns its own answer."""
    job = add(off, "Library")
    ask(off, job)
    task = take(off, runner)
    refused = queue.MatchingReport(
        harness="claude",
        state="ready",
        job_id=job,
        handout=task["handout"],
        permission=off.get_settings("matching")["data"]["allowed"]["id"],
        refusal={
            "code": "schema_rejected",
            "content_version": 1,
            "person_version": task["person_version"],
        },
    )
    with acting_as(runner):
        queue.report(off, refused)
    assert seen(off, job) == "failed"
    ask(off, job)
    assert take(off, runner)["handout"] != task["handout"]
    before = off.get_settings("ai_usage")
    with acting_as(runner):
        queue.report(off, refused)
    assert seen(off, job) == "running"
    assert off.get_settings("ai_usage") == before
    assert store(off, runner, job) is None
    assert off.get_job(job)["group"]["why"] == "fits"


def test_a_stopped_check_stores_nothing(ws, runner, clock):
    """ "Stop", also after the person asked for this one, ends the run that is on."""
    job = add(ws, "Bakery")
    ask(ws, job)
    take(ws, runner)
    before = ws.get_settings("matching_runtime")["data"]["cancelled"]
    change(ws, enabled=False)
    assert ws.get_settings("matching_runtime")["data"]["cancelled"] == before + 1
    assert store(ws, runner, job) == "not_handed_out"
    assert seen(ws, job) is None


def test_the_check_of_another_job_and_other_words_leave_a_wish_alone(ws, runner, clock):
    """New lines in what the owner looks for are read with it, as with every waiting job."""
    job, other = add(ws, "Bakery"), add(ws, "Mill")
    take(ws, runner)
    ask(ws, job)
    assert store(ws, runner, other) is None
    report(ws, runner, "ready", other)
    ws.preferences.update_preferences(
        "looking_for", {"expected_version": 1, "items": [{"text": "Early shifts"}]}
    )
    assert "Early shifts" in take(ws, runner)["looking_for"]


def test_an_asked_job_that_is_out_is_work_while_no_other_waits(ws, runner, clock):
    """The runner asks once more before it reads. "Nothing waits" would tell it to drop the ad."""
    job = add(ws, "Old", metadata={"published_at": "2025-01-01"})
    assert take(ws, runner)["wait"] == "nothing_waiting"
    ask(ws, job)
    assert take(ws, runner)["job"]["id"] == job
    assert take(ws, runner)["wait"] == "retry_later"
    assert store(ws, runner, job) is None
    report(ws, runner, "ready", job)
    assert take(ws, runner)["wait"] == "nothing_waiting"


def shortlist(ws, job):
    """The person circles it."""
    ws.set_triage(job, "shortlisted", None)


def keep(ws, job):
    """The person keeps what the AI hid."""
    judge(ws, job, "no_fit")
    ws.keep_job(job, True)


@pytest.mark.parametrize(
    ("before", "code"),
    [
        (shortlist, "job_not_new"),
        (keep, "job_kept"),
        (lambda ws, job: ws.discovery.set_automation(True), "automation_paused"),
        (lambda ws, job: change(ws, allowed=False), "not_allowed"),
        (
            lambda ws, job: ws.preferences.update_preferences(
                "looking_for", {"expected_version": 1, "items": []}
            ),
            "search_not_described",
        ),
        (lambda ws, job: ws.set_settings("matching_runtime", []), "matching_runtime"),
        (
            lambda ws, job: ws.db.execute(
                "UPDATE settings SET data=json_set(data,'$.allowed.account',NULL) "
                "WHERE key='matching'"
            ),
            "not_allowed",
        ),
    ],
)
def test_a_press_that_cannot_be_met_stores_nothing(off, runner, clock, before, code):
    """The code says what stops it, also while checks are off."""
    job = add(off, "Bakery")
    before(off, job)
    assert refused(off, job) == code


def test_a_forgotten_job_cannot_be_asked_for(off):
    """The page can be older than the job's end."""
    assert refused(off, "f" * 32) == "not_found"


@pytest.mark.parametrize("state", ["pending_quota", "model_unavailable", "account_changed"])
def test_what_the_program_refuses_stops_a_press(ws, runner, clock, state):
    """Its last word counts until it can be over, with checks on or off."""
    change(ws, provider="claude", allowed=True, account="reader@example.org")
    job = add(ws, "Bakery")
    report(ws, runner, state, model="haiku")
    assert refused(ws, job) == state
    change(ws, enabled=False)
    assert refused(ws, job) == state


def test_retry_after_a_codex_warning_does_not_turn_on_automatic_checks(ws, runner, clock):
    """Keep the hold visible even after the only requested check ends and the runner leaves."""
    change(ws, provider="codex", allowed=True)
    change(ws, enabled=False)
    job = add(ws, "Bakery")
    ask(ws, job)
    assert take(ws, runner)["job"]["id"] == job
    report(ws, runner, "codex_warning", job, "codex")
    report(ws, runner, "ready", harness="codex")
    clock.advance(601)
    assert settings.read(ws, None)["state"] == "codex_warning"
    assert refused(ws, job) == "codex_warning"
    settings.ask(ws, None, None)
    assert take(ws, runner)["wait"] == "off"
    ask(ws, job)
    assert take(ws, runner)["job"]["id"] == job


def test_a_sign_in_that_nobody_looks_at_any_more_stops_no_press(ws, runner, clock):
    """Seen just now it does. Later the runner has to look again."""
    job = add(ws, "Bakery")
    report(ws, runner, "pending_login")
    assert refused(ws, job) == "pending_login"
    change(ws, enabled=False)
    ask(ws, job)
    assert take(ws, runner)["wait"] == "pending_login"
    report(ws, runner, "ready")
    assert take(ws, runner)["job"]["id"] == job


@pytest.mark.parametrize("state", ["failed", "cli_missing"])
def test_a_press_is_the_next_try_after_a_failure(ws, runner, clock, state):
    """It does not sit out the five minutes, and ends them once only."""
    job = add(ws, "Bakery")
    report(ws, runner, state)
    assert take(ws, runner)["wait"] == state
    ask(ws, job)
    report(ws, runner, state)
    assert take(ws, runner)["wait"] == state
