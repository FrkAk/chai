"""What the owner sees of the work on all waiting jobs: counts, the pace and where it stops."""

# ruff: noqa: F811 - clock, runner and ws are imported fixtures
from datetime import timedelta, timezone

import pytest

from chai import dates
from chai.actors import token_actor
from chai.jobs.groups import waiting_jobs
from chai.jobs.judging import CHECK_SECONDS, DAY, after, settings
from chai.store import events
from jobs.test_asked_jobs import look_for_more, store
from jobs.test_matching_queue import (  # noqa: F401 - three are fixtures
    add,
    change,
    clock,
    judge,
    report,
    rest,
    runner,
    take,
    ws,
)

HOUR = 3600


@pytest.fixture(autouse=True)
def log(monkeypatch, clock):
    """The change log has the time of the test too."""
    monkeypatch.setattr(events, "now", clock.stamp)


def progress(ws):
    """What the owner reads of the work."""
    return settings.read(ws, None)["progress"]


def check(ws, runner, clock, times=1, seconds=60):
    """Let the runner check so many jobs, each in so many seconds."""
    for _ in range(times):
        job = take(ws, runner)["job"]["id"]
        clock.advance(seconds)
        assert store(ws, runner, job, "maybe") is None
        report(ws, runner, "ready", job)


def fill(ws, count):
    """Add so many jobs to check."""
    return [add(ws, f"Depot {number}") for number in range(count)]


def test_the_time_left_comes_from_the_last_checks_once_there_are_enough(ws, runner, clock):
    """Before the fifth answer no time is named. Then it is the pace times what waits."""
    fill(ws, 20)
    check(ws, runner, clock, 4)
    now = progress(ws)
    assert now["goes_on"] and now["checked_today"] == 4
    assert (now["ends_at"], now["goes_on_at"], now["reading"]) == (None, None, [])
    check(ws, runner, clock)
    assert progress(ws)["ends_at"] == clock.stamp(15 * 60)
    # A slower model is slower from now on, and the jobs of a long time ago do not count.
    fill(ws, 20)
    check(ws, runner, clock, 20, 120)
    assert progress(ws)["ends_at"] == clock.stamp(15 * 120)


def test_the_job_being_read_has_its_title_and_company(ws, runner, clock):
    """It is still one of the waiting jobs, and it is gone from the list with its answer."""
    add(ws, "Night Dispatcher")
    take(ws, runner)
    start = clock.stamp()
    clock.advance(18)
    [job] = progress(ws)["reading"]
    assert (job["title"], job["company"], job["since"]) == (
        "Night Dispatcher",
        "Night Dispatcher Ltd",
        start,
    )
    judge(ws, job["job_id"])
    assert progress(ws)["reading"] == []


def test_three_agents_are_shown_and_set_the_pace_together(ws, runner, clock):
    """Each needs three minutes for a job, so an answer comes every minute."""
    fill(ws, 30)
    reads = []
    for _ in range(3):
        reads.append(take(ws, runner)["job"]["id"])
        clock.advance(60)
    for _ in range(10):
        job = reads.pop(0)
        assert store(ws, runner, job, "maybe") is None
        report(ws, runner, "ready", job)
        reads.append(take(ws, runner)["job"]["id"])
        clock.advance(60)
    view = settings.read(ws, None)
    assert [job["job_id"] for job in view["progress"]["reading"]] == reads
    assert [run.subject for run in view["runs"]] == reads
    # The first answer came after 3 minutes, and the other 9 in the 9 minutes after it.
    assert view["waiting"] == 20 and view["progress"]["ends_at"] == clock.stamp(20 * 72)


def test_a_stop_is_no_part_of_the_pace(ws, runner, clock):
    """After an hour without work the old answers say nothing of how fast it is now."""
    fill(ws, 30)
    check(ws, runner, clock, 10)
    clock.advance(HOUR)
    check(ws, runner, clock, 4)
    assert progress(ws)["ends_at"] is None
    check(ws, runner, clock)
    assert progress(ws)["ends_at"] == clock.stamp(15 * 60)


def test_answers_of_the_persons_own_agent_are_no_automatic_checks(ws, runner, clock, token):
    """It judges jobs again that chai checked hours ago. Neither the pace nor the count changes."""
    fill(ws, 30)
    check(ws, runner, clock, 30)
    clock.advance(3 * HOUR)
    look_for_more(ws)
    rest(ws, clock)
    check(ws, runner, clock, 10)
    assert progress(ws)["ends_at"] == clock.stamp(20 * 60)
    data = token(scope="interactive")
    # Its name can be the one of chai's own token.
    mine = token_actor(data["id"], "chai", "agent", "interactive")
    with ws.db.connect() as conn:
        old = [job["id"] for job in waiting_jobs(conn, clock.stamp()[:10])]
    for job in old[:5]:
        assert store(ws, mine, job) is None
    now = progress(ws)
    assert (now["ends_at"], now["checked_today"]) == (clock.stamp(15 * 60), 30)


def test_an_answer_that_comes_after_a_sleep_is_not_in_the_pace(ws, runner, clock):
    """The computer slept during a check, and the night is not the time of one job."""
    fill(ws, 20)
    check(ws, runner, clock, 5)
    check(ws, runner, clock, 1, 8 * HOUR)
    assert progress(ws)["ends_at"] is None
    check(ws, runner, clock, 5)
    assert progress(ws)["ends_at"] == clock.stamp(9 * 60)


def test_jobs_that_rest_after_an_edit_are_in_the_time_left(ws, runner, clock):
    """They follow 5 minutes after it and did not fail, so nothing says that they wait longer."""
    fill(ws, 12)
    check(ws, runner, clock, 10)
    progress(ws)
    look_for_more(ws)
    now = progress(ws)
    # 2 jobs, the rest until 5 minutes after the edit, and the 10 jobs again.
    assert (now["ends_at"], now["later"]) == (clock.stamp((5 + 10) * 60), 0)


def test_a_check_without_an_answer_makes_the_rest_take_longer(ws, runner, clock):
    """It counts against the limit, not as a checked job, and its time is part of the pace."""
    fill(ws, 12)
    check(ws, runner, clock, 3)
    job = take(ws, runner)["job"]["id"]
    clock.advance(CHECK_SECONDS)
    report(ws, runner, "ready", job)
    check(ws, runner, clock, 2)
    view = settings.read(ws, None)
    assert (view["used_today"], view["progress"]["checked_today"]) == (6, 5)
    # Six jobs at 2 minutes each, then the one that is tried again 10 minutes after its start.
    assert view["waiting"] == 7 and view["progress"]["later"] == 0
    assert view["progress"]["ends_at"] == clock.stamp(7 * 120)


def test_a_job_that_waits_until_tomorrow_is_not_in_the_time_left(ws, runner, clock):
    """Two attempts without an answer hold a job for a day. The others are done before."""
    held = add(ws, "Held")
    for _ in range(2):
        assert take(ws, runner)["job"]["id"] == held
        report(ws, runner, "ready", held)
        clock.advance(11 * 60)
    fill(ws, 10)
    check(ws, runner, clock, 5)
    now = progress(ws)
    assert (now["ends_at"], now["later"]) == (clock.stamp(5 * 60), 1)


def test_the_daily_limit_stops_the_checks_before_the_end(ws, runner, clock):
    """The end is then the one of the places, and the first start of the day frees the next."""
    change(ws, daily_limit=8)
    fill(ws, 20)
    first = clock.stamp()
    check(ws, runner, clock, 5)
    now = progress(ws)
    assert (now["ends_at"], now["goes_on_at"]) == (clock.stamp(3 * 60), after(first, DAY))
    check(ws, runner, clock, 3)
    view = settings.read(ws, None)
    assert view["state"] == "daily_limit" and view["resume_at"] == after(first, DAY)
    now = view["progress"]
    assert (now["goes_on"], now["ends_at"], now["checked_today"]) == (False, None, 8)
    # Go on gives as many places again.
    settings.answer_daily(ws, None, settings.DailyMore(expected_version=view["daily_more"]))
    now = progress(ws)
    ninth = after(first, DAY + 8)
    assert (now["ends_at"], now["goes_on_at"]) == (clock.stamp(8 * 60), ninth)


def test_places_that_open_on_the_way_are_used(ws, runner, clock):
    """The limit counts 24 hours: what was checked at this time yesterday gives its places back."""
    change(ws, daily_limit=11)
    fill(ws, 30)
    first = clock.stamp()
    check(ws, runner, clock, 5, 120)
    clock.advance((DAY - 18) * 60)
    check(ws, runner, clock, 5)
    clock.advance(3 * 60)
    check(ws, runner, clock)
    assert clock.stamp() == after(first, DAY + 1)
    # One place is free, and four open 2 to 8 minutes after the first start of yesterday. At 90
    # seconds a check waits twice for one. Then the first start of today has to be a day old.
    now = progress(ws)
    assert now["ends_at"] == after(first, DAY + 9.5)
    assert now["goes_on_at"] == after(first, 2 * DAY - 8)


@pytest.mark.parametrize("stop", ["off", "paused", "pending_quota"])
def test_checks_that_stand_still_have_no_end(ws, runner, clock, stop):
    """Whatever stops them, the owner reads no time that cannot hold."""
    fill(ws, 10)
    check(ws, runner, clock, 6)
    assert progress(ws)["ends_at"]
    if stop == "off":
        change(ws, enabled=False)
    elif stop == "paused":
        ws.set_settings("automation", {"paused": True})
    else:
        report(ws, runner, stop)
    now = progress(ws)
    assert (now["goes_on"], now["ends_at"], now["checked_today"]) == (False, None, 6)


def test_today_begins_at_the_owners_midnight(ws, runner, clock):
    """The limit counts 24 hours, and the checked jobs count from midnight, each once."""
    fill(ws, 6)
    check(ws, runner, clock, 3)
    midnight = clock.moment + timedelta(minutes=5)
    zone = timezone(timedelta(hours=24 - midnight.hour, minutes=-midnight.minute))
    if zone.utcoffset(None) > timedelta(hours=14):
        zone = timezone(-timedelta(hours=midnight.hour, minutes=midnight.minute))
    token = dates.day_zone.set(zone)
    try:
        assert progress(ws)["checked_today"] == 3
        clock.advance(10 * 60)
        check(ws, runner, clock, 2)
        view = settings.read(ws, None)
        assert (view["used_today"], view["progress"]["checked_today"]) == (5, 2)
    finally:
        dates.day_zone.reset(token)
