"""Jobs are checked again after a change of what the owner looks for, of Profile or of the country."""

import json

import pytest

from answers import answered, person_version
from chai.actors import acting_as
from chai.career import background
from chai.errors import DomainError
from chai.jobs.judging import settings
from chai.models import AdLanguage, JobJudge
from jobs.test_matching_queue import (  # noqa: F401 - three are fixtures
    add,
    answer,
    change,
    check_wait,
    clock,
    judge,
    report,
    rest,
    runner,
    take,
    ws,
)
from preparation_fixtures import career_entry, highlight

ACCOUNT = "reader@example.org"
WISHES = ("Night shifts", "Work in Kassel")


@pytest.fixture
def person(ws, clock):  # noqa: F811
    """An owner with two wishes, a job with two lines in Profile and checks that read both."""
    entry = career_entry(
        ws.career,
        "Ward nurse",
        organization="Example Works",
        dates={"kind": "period", "start": "2024-01", "current": True},
        skills=["Triage"],
    )
    for text in ("Led the night team.", "Wrote the rota."):
        highlight(ws.career, entry, text)
    wish(ws, *WISHES)
    change(ws, provider="claude", allowed=True, account=ACCOUNT)
    return entry


def wish(ws, *lines, section="looking_for"):  # noqa: F811
    """Replace the lines of a section."""
    sections = ws.preferences.get_preferences()["sections"]
    version = next(item["version"] for item in sections if item["section"] == section)
    ws.preferences.update_preferences(
        section, {"expected_version": version, "items": [{"text": line} for line in lines]}
    )


def outdated(ws, job):  # noqa: F811
    """Whether the job says that its answer is from before a change."""
    return ws.get_job(job)["verdict"]["outdated"]


def shuffle(ws, entry):  # noqa: F811
    """The same wishes and lines in another order and with other spaces."""
    wish(ws, " " + WISHES[1], WISHES[0].replace(" ", "  "))
    ws.db.execute("UPDATE claims SET position=9-position")


def there_and_back(ws, entry):  # noqa: F811
    """A wish that was changed by mistake."""
    wish(ws, "Day shifts")
    wish(ws, *WISHES)


def age(ws, entry):  # noqa: F811
    """Months pass, and the present job goes on."""
    background._today = lambda conn: background.background(conn, background.date(2027, 9, 1))


@pytest.mark.parametrize("alter", [shuffle, there_and_back, age])
def test_a_change_of_nothing_that_goes_asks_for_no_check(ws, runner, person, monkeypatch, alter):  # noqa: F811
    """The answer keeps its notes too, also one that names no line."""
    monkeypatch.setattr(background, "_today", background._today)
    job = add(ws, "Nurse")
    note = ("Day shifts only.", "partly", "", "You led nights")
    item = answered("maybe", note) | {"job_id": job, "content_version": 1}
    ws.judge_jobs(JobJudge(person_version=person_version(ws), items=[item]))
    alter(ws, person)
    assert not outdated(ws, job)
    assert ws.get_job(job)["verdict"]["rows"][0]["note"] == "You led nights"
    check_wait(ws, runner, "nothing_waiting")


def untick(ws, entry):  # noqa: F811
    """A line no longer goes."""
    with ws.db.transaction() as conn:
        line = next(line["id"] for line in background.view(conn)["lines"] if line["id"])
        background.take_out(conn, {line})


def other_wish(ws, entry):  # noqa: F811
    wish(ws, WISHES[0], "Work in Bonn")


def rule_out(ws, entry):  # noqa: F811
    wish(ws, "On-call", section="ruled_out")


def new_line(ws, entry):  # noqa: F811
    highlight(ws.career, entry, "Trained new nurses.")


def move(ws, entry):  # noqa: F811
    """The owner lives in another country."""
    ws.preferences.update_settings({"expected_version": 0, "country": "AT"})


@pytest.mark.parametrize("alter", [untick, other_wish, rule_out, new_line, move])
def test_a_change_of_what_goes_asks_for_a_new_check(ws, runner, clock, person, alter):  # noqa: F811
    job = add(ws, "Nurse")
    task = take(ws, runner)
    value = answer(ws, job, "fits").model_copy(update={"person_version": task["person_version"]})
    with acting_as(runner):
        assert ws.judge_jobs(value)["succeeded"] == 1
    report(ws, runner, "ready", job)
    alter(ws, person)
    assert outdated(ws, job)
    assert ws.get_job(job)["verdict"]["reason"]
    check_wait(ws, runner, "settling", clock.stamp(300))
    clock.advance(600)
    task = take(ws, runner)["job"]
    assert (task["id"], task["recheck"]) == (job, True)


def late(ws, runner, task):  # noqa: F811
    """The answer from what ``task`` said of the owner. Returns the code of its refusal."""
    value = answer(ws, task["job"]["id"], "fits")
    value.person_version = task["person_version"]
    with acting_as(runner):
        try:
            [item] = ws.judge_jobs(value)["items"]
        except DomainError as error:
            return error.code
    return item["error"]["code"] if "error" in item else None


@pytest.mark.parametrize("alter", [untick, other_wish, rule_out, new_line, move])
@pytest.mark.parametrize("recheck", [False, True])
def test_an_answer_overtaken_by_an_edit_is_no_failure(ws, runner, clock, person, alter, recheck):  # noqa: F811
    """The job rests with the edits, then it is read once more. Each start counts."""
    job = add(ws, "Nurse")
    if recheck:
        judge(ws, job)
        wish(ws, *WISHES, "Close to home")
        rest(ws, clock)
    task = take(ws, runner)
    clock.advance(20)
    alter(ws, person)
    settings.read(ws, None)
    clock.advance(20)
    assert late(ws, runner, task) == "person_changed"
    report(ws, runner, "ready", job)
    view = check_wait(ws, runner, "settling", clock.stamp(280))
    assert (view["used_today"], view["waiting"]) == (1, 1)
    new = add(ws, "New")
    assert take(ws, runner)["job"]["id"] == new
    judge(ws, new, "fits")
    report(ws, runner, "ready", new)
    ws.set_triage(new, "dismissed", None)
    clock.advance(279)
    assert take(ws, runner)["wait"] == "settling"
    clock.advance(1)
    # A second edit during the check is no second failure, which would hold the job for a day.
    task = take(ws, runner)
    assert task["job"]["id"] == job
    wish(ws, "Another shift")
    assert late(ws, runner, task) == "person_changed"
    report(ws, runner, "ready", job)
    check_wait(ws, runner, "settling", clock.stamp(300))
    change(ws, daily_limit=3)
    clock.advance(300)
    assert take(ws, runner)["wait"] == "daily_limit"
    change(ws, daily_limit=5)
    # A check without an answer holds the job as before, whatever is edited afterwards.
    assert take(ws, runner)["job"]["id"] == job
    report(ws, runner, "ready", job)
    wish(ws, "Day shifts")
    check_wait(ws, runner, "retry_later", clock.stamp(600))


def test_a_note_stays_with_a_line_that_only_chai_writes_differently(ws, person):  # noqa: F811
    """Its line is not found any more, so only the note is shown."""
    job = add(ws, "Nurse")
    judge(ws, job)
    row = {"asks": "Nights", "quote": "Day shifts only.", "meets": "yes", "how": "You led nights"}
    for facts, note in ((["gone 0123"], "You led nights"), (["counted Level 0123"], "")):
        ws.db.execute(
            "UPDATE job_verdicts SET basis=json_set(basis,'$.points',json(?))",
            (json.dumps([row | {"facts": facts}]),),
        )
        [shown] = ws.get_job(job)["verdict"]["rows"]
        assert (shown["line"], shown["note"]) == ("", note)


def corrected(ws, job):  # noqa: F811
    """The owner corrects the ad."""
    ws.update_job(job, {"expected_version": 1, "posting": "Day shifts only. No weekends."})


def aside_and_back(ws, job):  # noqa: F811
    """The owner puts the job aside, and takes that back after the answer came."""
    ws.set_triage(job, "dismissed", None)


@pytest.mark.parametrize(
    ("alter", "code"), [(corrected, "conflict"), (aside_and_back, "job_not_new")]
)
def test_a_job_that_changed_itself_is_read_at_once(ws, runner, clock, person, alter, code):  # noqa: F811
    job = add(ws, "Nurse")
    rest(ws, clock)
    task = take(ws, runner)
    clock.advance(20)
    alter(ws, job)
    assert late(ws, runner, task) == code
    report(ws, runner, "ready", job)
    ws.set_triage(job, "new", None)
    assert take(ws, runner)["job"]["id"] == job
    assert settings.read(ws, None)["used_today"] == 2


def test_an_overtaken_answer_at_the_limit_of_the_plan_still_counts(ws, runner, clock, person):  # noqa: F811
    """A model has read the ad, so the start is not given back."""
    job = add(ws, "Nurse")
    task = take(ws, runner)
    wish(ws, "Day shifts")
    assert late(ws, runner, task) == "person_changed"
    report(ws, runner, "pending_quota", job)
    view = settings.read(ws, None)
    assert (view["state"], view["used_today"]) == ("pending_quota", 1)


def test_the_word_of_the_owner_stands(ws, runner, clock, person):  # noqa: F811
    """What they kept, put aside or circled is not checked again. The rest goes in order."""
    names = ("hidden", "fits", "kept", "aside", "circled", "maybe")
    jobs = {name: add(ws, name.title()) for name in names}
    for name, job in jobs.items():
        judge(ws, job, {"hidden": "no_fit", "kept": "no_fit", "maybe": "maybe"}.get(name, "fits"))
    ws.keep_job(jobs["kept"], True)
    ws.set_triage(jobs["aside"], "dismissed", None)
    ws.set_triage(jobs["circled"], "shortlisted", None)
    new = add(ws, "New")
    wish(ws, "Day shifts")
    rest(ws, clock)
    order = [take(ws, runner)["job"]["id"] for _ in range(4)]
    assert order == [jobs["fits"], jobs["maybe"], new, jobs["hidden"]]


def test_half_an_hour_of_edits_is_one_round(ws, runner, clock, person):  # noqa: F811
    """New ads go on meanwhile, and so does the job that the owner asks for."""
    jobs = [add(ws, f"Nurse {n}") for n in range(3)]
    for job in jobs:
        judge(ws, job, "fits")
    for minute in range(10):
        wish(ws, f"Shift {minute}")
        assert check_wait(ws, runner, "settling", clock.stamp(300))["waiting"] == 3
        clock.advance(180)
    new = add(ws, "New")
    assert take(ws, runner)["job"]["id"] == new
    judge(ws, new)
    settings.ask(ws, None, settings.MatchingAsk(job_id=jobs[0]))
    assert take(ws, runner)["job"]["id"] == jobs[0]
    judge(ws, jobs[0], "fits")
    clock.advance(119)
    assert take(ws, runner)["wait"] == "settling"
    clock.advance(1)
    assert take(ws, runner)["job"]["id"] == jobs[2]
    judge(ws, jobs[2], "fits")
    # An edit in the middle of the round: the rest of it waits, too.
    wish(ws, "Another shift")
    assert take(ws, runner)["wait"] == "settling"
    assert settings.read(ws, None)["used_today"] == 3


def test_a_clock_set_back_does_not_hold_the_checks(ws, runner, clock, person):  # noqa: F811
    job = add(ws, "Nurse")
    judge(ws, job)
    clock.advance(86400)
    wish(ws, "Day shifts")
    assert take(ws, runner)["wait"] == "settling"
    clock.advance(-86400)
    check_wait(ws, runner, "settling", clock.stamp(300))
    clock.advance(300)
    assert take(ws, runner)["job"]["id"] == job


def fits(ws, count):  # noqa: F811
    """So many jobs worth a look."""
    jobs = [add(ws, f"Fits {n}") for n in range(count)]
    for job in jobs:
        judge(ws, job, "fits")
    return jobs


def places_for_two(ws, runner, clock):  # noqa: F811
    """Three jobs, and the limit of the day has two places."""
    fits(ws, 3)
    wish(ws, "Day shifts")
    rest(ws, clock)
    change(ws, daily_limit=2)
    return 3, 2, 86400, False


def one_is_out(ws, runner, clock):  # noqa: F811
    """One of two is read, and has the first of two places."""
    places_for_two(ws, runner, clock)
    clock.advance(60)
    assert take(ws, runner)["job"]
    clock.advance(60)
    return 3, 2, 86400 - 60, False


def the_last_place_is_out(ws, runner, clock):  # noqa: F811
    places_for_two(ws, runner, clock)
    change(ws, daily_limit=1)
    assert take(ws, runner)["job"]
    return 3, 1, 86400, False


def answered_a_minute_ago(ws, runner, clock):  # noqa: F811
    """An answer holds its job for no 10 minutes, only the edit does."""
    job = add(ws, "Nurse")
    assert take(ws, runner)["job"]["id"] == job
    judge(ws, job, "fits")
    report(ws, runner, "ready", job)
    clock.advance(60)
    wish(ws, "Day shifts")
    return 1, 0, 300, True


def failed_a_moment_ago(ws, runner, clock):  # noqa: F811
    """One was tried without an answer, and the other can be read."""
    fits(ws, 2)
    wish(ws, "Day shifts")
    rest(ws, clock)
    report(ws, runner, "ready", take(ws, runner)["job"]["id"])
    return 2, 1, 600, False


def the_program_is_used_up(ws, runner, clock):  # noqa: F811
    fits(ws, 2)
    wish(ws, "Day shifts")
    rest(ws, clock)
    report(ws, runner, "pending_quota")
    return 2, 0, 3600, False


def asked_past_the_limit(ws, runner, clock):  # noqa: F811
    """What the owner asks for is read at once, and takes the next free place."""
    jobs = fits(ws, 3)
    wish(ws, "Day shifts")
    change(ws, daily_limit=2)
    settings.ask(ws, None, settings.MatchingAsk(job_id=jobs[0]))
    return 3, 1, 300, True


@pytest.mark.parametrize(
    "arrange",
    [
        places_for_two,
        one_is_out,
        the_last_place_is_out,
        answered_a_minute_ago,
        failed_a_moment_ago,
        the_program_is_used_up,
        asked_past_the_limit,
    ],
)
def test_the_page_says_what_the_queue_does(ws, runner, clock, person, arrange):  # noqa: F811
    """So many are read now, none before the time that is said, and one at that time."""
    take(ws, runner)  # somebody asks for jobs
    jobs, now, seconds, settling = arrange(ws, runner, clock)
    out = len(ws.get_settings("matching_runtime")["data"]["pending"])
    assert settings.read(ws, None)["again"] == {
        "jobs": jobs,
        "now": now,
        "next_at": clock.stamp(seconds),
        "settling": settling,
    }

    def handed():
        """How many are handed out again until the queue holds the next one back."""
        count = 0
        while job := take(ws, runner).get("job"):
            count += job["recheck"]
            judge(ws, job["id"], "fits")
        return count

    assert out + handed() == now
    clock.advance(seconds - 1)
    assert handed() == 0
    clock.advance(1)
    assert handed() > 0


def test_a_new_ad_can_take_the_last_place_while_the_edits_rest(ws, runner, clock, person):  # noqa: F811
    """The time that is said is the earliest one, and it moves on with the place."""
    fits(ws, 1)
    new = add(ws, "New")
    change(ws, daily_limit=1)
    wish(ws, "Day shifts")
    said = {"jobs": 1, "now": 0}
    view = settings.read(ws, None)
    assert view["again"] == said | {"next_at": clock.stamp(300), "settling": True}
    assert take(ws, runner)["job"]["id"] == new
    view = settings.read(ws, None)
    assert view["again"] == said | {"next_at": clock.stamp(86400), "settling": False}


def test_another_language_leaves_answers_that_it_cannot_touch(ws, person):  # noqa: F811
    """A later change of Profile is still seen."""
    judge(ws, tailor := add(ws, "Tailor"))
    butcher = add(ws, "Butcher", posting="Day shifts only. Fluent German is required.")
    reply = answer(ws, butcher)
    reply.items[0].ad.languages = [
        AdLanguage(
            language="German", need="required", level=None, quote="Fluent German is required."
        )
    ]
    assert ws.judge_jobs(reply)["succeeded"] == 1
    ws.preferences.update_settings({"expected_version": 0, "spoken_languages": ["en"]})
    assert (outdated(ws, tailor), outdated(ws, butcher)) == (False, True)
    ws.preferences.update_settings(
        {"expected_version": 1, "spoken_languages": ["en", "it"], "country": "AT"}
    )
    assert outdated(ws, tailor)


def test_an_answer_from_before_says_so_everywhere(ws, mcp, person):  # noqa: F811
    """In the list, in the counts and to a program in a terminal, which reads the same."""
    judge(ws, fits := add(ws, "Fits"), "fits")
    judge(ws, hidden := add(ws, "Hidden"), "no_fit")
    wish(ws, "Day shifts")
    result, _ = mcp.call("jobs_list", {"include_counts": True})
    marks = {job["id"]: job["verdict"]["outdated"] for job in result["items"]}
    assert marks == {fits: True, hidden: True}
    assert result["counts"]["verdicts"]["hidden_outdated"] == 1
