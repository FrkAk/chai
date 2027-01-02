"""The automatic judging queue, its disclosure boundary and the rolling limits."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import perf_counter
from types import SimpleNamespace

import pytest

from answers import answered, person_version
from chai import ai_runs
from chai.access import HELPER
from chai.actors import acting_as, current_actor, token_actor
from chai.assistant import detection
from chai.career import EntryCreate, ProfileUpdate, background
from chai.common import encode
from chai.errors import DomainError
from chai.jobs import groups, job_changes, verdicts
from chai.jobs.evidence import POSTING_CHARS
from chai.jobs.judging import CHECK_SECONDS, login_ids, order, queue, settings
from chai.jobs.judging.person import went
from chai.models import AdLanguage, BrokenLine, JobJudge
from chai.store.operations import SET_SETTING, restore_database
from doubles import Clock
from preparation_fixtures import career_entry, highlight


def add(ws, title, **fields):
    """Add an unrelated synthetic job and return its id."""
    return ws.ingest_job(
        {"title": title, "company": f"{title} Ltd", "posting": "Day shifts only.", **fields}
    )["id"]


def answer(ws, job_id, verdict="maybe"):
    """Build a verdict for the person as they are now."""
    return JobJudge(
        person_version=person_version(ws),
        items=[
            answered(verdict, ("Day shifts only.", "no" if verdict == "no_fit" else "yes"))
            | {"job_id": job_id, "content_version": 1}
        ],
    )


def judge(ws, job_id, verdict="maybe"):
    """Record a verdict for the current search."""
    result = ws.judge_jobs(answer(ws, job_id, verdict))
    assert result["succeeded"] == 1, result


@pytest.fixture
def clock(monkeypatch):
    """Advance both status reads and handouts by the same amount."""
    clock = Clock()
    monkeypatch.setattr(settings, "now", clock.stamp)
    monkeypatch.setattr(queue, "now", clock.stamp)
    monkeypatch.setattr(verdicts, "now", clock.stamp)
    monkeypatch.setattr(ai_runs, "now", clock.stamp)
    return clock


@pytest.fixture
def ws(app, owner_token, clock):
    """An owner who allowed the selected CLI, with no jobs or runner seen yet."""
    ws = app.state.workspace
    with acting_as(token_actor(owner_token["id"], owner_token["name"])):
        ws.preferences.update_preferences(
            "looking_for", {"expected_version": 0, "items": [{"text": "Nights"}]}
        )
        change(ws, enabled=True, provider="claude", allowed=True, model="haiku")
        yield ws


def change(ws, **fields):
    """Apply a current owner edit."""
    current = ws.get_settings("matching")
    version = current["version"]
    if fields.get("allowed"):
        fields = {
            "enabled": True,
            "account": "owner@example.org",
            "daily_limit": current["data"].get("daily_limit", 150),
            **fields,
        }
        with ws.db.connect() as conn:
            model, effort = ai_runs.choice(conn, "check_job", fields["provider"])
        fields["agreed"] = {
            "person_version": person_version(ws),
            "model": fields.get("model", model),
            "effort": fields.get("effort", effort),
        }
    return settings.update(ws, None, settings.MatchingUpdate(expected_version=version, **fields))


@pytest.fixture
def runner(token):
    """A distinct matching credential for runner calls."""
    data = token(scope="matching")
    return token_actor(data["id"], data["name"], "agent", "matching")


def take(ws, runner):
    """Request a single job as this runner, whose chosen CLI is signed in."""
    ready = ws.get_settings("matching")["data"].get("allowed", {}).get("id")
    with acting_as(runner):
        return queue.next_job(ws, ready)


def rest(ws, clock):
    """The owner stops changing things, and chai has waited long enough."""
    settings.read(ws, None)
    clock.advance(60 * settings.REST)


def report(ws, runner, state, job_id=None, harness="claude", usage=None, model=None):
    """Report a CLI state as this runner."""
    with acting_as(runner):
        value = queue.MatchingReport(
            harness=harness,
            state=state,
            job_id=job_id,
            permission=ws.get_settings("matching")["data"].get("allowed", {}).get("id"),
            usage=usage,
            model=model,
        )
        assert queue.report(ws, value) == {"state": state}


def check_wait(ws, runner, reason, resume=None):
    """Only status fields leave on a wait. The owner sees the same reason and time."""
    answer = take(ws, runner)
    assert set(answer) == {
        "wait",
        "resume_at",
        "harness",
        "model",
        "effort",
        "remaining_today",
        "permission",
        "account_digest",
        "person_version",
    }
    assert (answer["wait"], answer["resume_at"]) == (reason, resume)
    view = settings.read(ws, None)
    assert (view["state"], view["resume_at"]) == (reason, resume)
    assert answer["remaining_today"] == max(0, view["daily_limit"] - view["used_today"])
    return view


def test_waiting_jobs_in_priority_order(ws, clock):
    """What is worth a look and outdated first, then new jobs, hidden ones and likely copies."""
    names = (
        "old",
        "new",
        "hidden",
        "perhaps",
        "good",
        "copy",
        "kept",
        "current",
        "gone",
        "taken",
        "out",
    )
    jobs = {name: add(ws, name) for name in names}
    given = {"hidden": "no_fit", "kept": "no_fit", "good": "fits"}
    for name in ("hidden", "perhaps", "good", "kept", "current", "gone"):
        judge(ws, jobs[name], given.get(name, "maybe"))
    ws.keep_job(jobs["kept"], True)
    ws.set_triage(jobs["taken"], "shortlisted", None)
    ws.set_triage(jobs["out"], "dismissed", None)
    ws.db.execute(
        "UPDATE jobs SET content_version=2 WHERE title IN ('hidden','perhaps','good','kept','gone')"
    )
    ws.db.execute("UPDATE postings SET unlisted_at=last_seen_at WHERE job_id=?", (jobs["gone"],))
    ws.db.execute(
        "UPDATE job_signals SET duplicate_of=? WHERE job_id=?", (jobs["old"], jobs["copy"])
    )
    with ws.db.connect() as conn:
        waiting = groups.waiting_jobs(conn, clock.stamp()[:10])
        assert [(row["id"], row["rank"]) for row in waiting] == [
            (jobs["good"], 0),
            (jobs["perhaps"], 1),
            (jobs["new"], 2),
            (jobs["old"], 2),
            (jobs["hidden"], 3),
            (jobs["copy"], 4),
        ]


def test_language_changes_recheck_affected_jobs_once(ws, runner, clock):
    """Old answers cannot race an edit, and unrelated languages cost no checks."""
    other = add(ws, "Tailor")
    needs = add(ws, "Butcher", posting="Day shifts only. Fluent German is required.")
    judge(ws, other)
    reply = answer(ws, needs)
    german = AdLanguage(
        language="German", need="required", level=None, quote="Fluent German is required."
    )
    reply.items[0].ad.languages = [german]
    assert ws.judge_jobs(reply)["succeeded"] == 1
    ws.preferences.update_settings({"expected_version": 0, "spoken_languages": ["en"]})
    assert ws.get_job(needs)["verdict"]["outdated"]
    assert not ws.get_job(other)["verdict"]["outdated"]
    rest(ws, clock)
    task = take(ws, runner)
    assert task["job"]["id"] == needs
    assert "Languages: English" in task["background"]
    reply = answer(ws, needs)
    reply.items[0].ad.languages = [german]
    reply.person_version = task["person_version"]
    ws.preferences.update_settings({"expected_version": 1, "spoken_languages": ["en", "de"]})
    with acting_as(runner), pytest.raises(DomainError, match="changed"):
        ws.judge_jobs(reply)
    rest(ws, clock)
    clock.advance(301)
    task = take(ws, runner)
    assert "Languages: English; German" in task["background"]
    reply.person_version = task["person_version"]
    with acting_as(runner):
        assert ws.judge_jobs(reply)["succeeded"] == 1
    ws.preferences.update_settings({"expected_version": 2, "spoken_languages": ["en", "de", "it"]})
    check_wait(ws, runner, "nothing_waiting")
    ws.preferences.update_settings({"expected_version": 3, "spoken_languages": []})
    assert ws.get_job(needs)["verdict"]["outdated"]
    assert not ws.get_job(other)["verdict"]["outdated"]


def test_only_a_closing_date_changes_without_another_judgment(ws, runner):
    """Date changes remain visible and versioned without spending another judgment."""
    fields = {"url": "https://example.org/jobs/1", "posting": "Day shifts only."}
    metadata = {"is_remote": True}
    job = ws.ingest_job({**fields, "metadata": metadata}, metadata_origin="provider")
    judge(ws, job["id"])
    for day in ("2027-03-01", "2027-03-02", None):
        updated = metadata | ({"application_deadline": day} if day else {})
        refreshed = ws.ingest_job({**fields, "metadata": updated})
        assert refreshed["metadata"] == updated
        assert refreshed["version"] == job["version"] + 1
        assert refreshed["content_version"] == job["content_version"]
        assert not refreshed["verdict"]["outdated"]
        check_wait(ws, runner, "nothing_waiting")
        job = refreshed


def test_the_countries_of_a_remote_job_ask_for_a_new_judgment(ws, runner):
    """They stand in the head of the ad that the program reads."""
    fields = {"url": "https://example.org/jobs/1", "posting": "Day shifts only."}
    job = ws.ingest_job({**fields, "metadata": {"is_remote": True}})
    judge(ws, job["id"])
    metadata = {"is_remote": True, "eligible_countries": ["DE"]}
    refreshed = ws.ingest_job({**fields, "metadata": metadata})
    assert refreshed["metadata"] == metadata
    assert refreshed["verdict"]["outdated"]
    assert take(ws, runner)["job"]["open_to"] == "Germany"


@pytest.mark.parametrize("change", ["is_remote", "posting"])
def test_a_moved_closing_date_does_not_hide_other_changes(ws, runner, change):
    """A change to the posting or other metadata still needs a fresh verdict."""
    fields = {"url": "https://example.org/jobs/1", "posting": "Day shifts only."}
    metadata = {"is_remote": True, "application_deadline": "2027-03-01"}
    job = ws.ingest_job({**fields, "metadata": metadata})
    judge(ws, job["id"])
    metadata["application_deadline"] = "2027-03-03"
    if change == "posting":
        fields["posting"] = "Night shifts only."
    else:
        metadata["is_remote"] = False
    assert ws.ingest_job({**fields, "metadata": metadata})["verdict"]["outdated"]
    assert take(ws, runner)["job"]["recheck"]


def test_correcting_only_the_closing_date_keeps_the_verdict_current(ws, runner):
    """A protected correction costs a new judgment only for other changes."""
    metadata = {"is_remote": True, "application_deadline": "2027-03-01"}
    job = ws.ingest_job(
        {"posting": "Day shifts only.", "metadata": metadata}, metadata_origin="provider"
    )
    judge(ws, job["id"])
    metadata["application_deadline"] = "2027-03-03"
    patch = {"expected_version": job["version"], "metadata": metadata}
    corrected = ws.update_job(job["id"], patch)
    assert corrected["version"] == job["version"] + 1
    assert corrected["metadata"] == metadata
    assert not corrected["verdict"]["outdated"]
    check_wait(ws, runner, "nothing_waiting")

    metadata["is_remote"] = False
    patch["expected_version"] = corrected["version"]
    assert ws.update_job(job["id"], patch)["verdict"]["outdated"]
    assert take(ws, runner)["job"]["recheck"]


def test_the_freshest_ad_of_each_rank_is_handed_out_first(ws):
    """The old ads are found last, as after adding a source."""
    days = {"fresh": "2026-12-09", "undated": None, "old": "2026-12-01"}
    found = {"fresh": "09", "undated": "08", "old": "10"}
    jobs = {
        (group, name): add(ws, f"{group} {name}", metadata={"date_posted": day})
        for group in ("outdated", "new")
        for name, day in days.items()
    }
    for (group, name), job_id in jobs.items():
        if group == "outdated":
            judge(ws, job_id, "maybe")
        ws.db.execute(
            "UPDATE jobs SET created_at=?,content_version=content_version+? WHERE id=?",
            (f"2026-12-{found[name]}T10:00:00.000000+00:00", int(group == "outdated"), job_id),
        )
    with ws.db.connect() as conn:
        waiting = groups.waiting_jobs(conn, "2026-12-10")
        assert [row["id"] for row in waiting] == list(jobs.values())


def look_for(ws, line, version=1):
    """Replace the first thing the owner looks for."""
    ws.preferences.update_preferences(
        "looking_for", {"expected_version": version, "items": [{"text": line}]}
    )


def near(ws, *titles):
    """The titles that the agent named beside its searches."""
    record = encode({"near_titles": titles})
    ws.db.execute(SET_SETTING, ("search_proposal", record, "2026-12-20T08:00:00+00:00"))


def test_saved_titles_take_turns_by_language_and_share_one_vote(ws, runner):
    """A repeated suggestion gets one place. A role can add another vote."""
    for title in ("Köchin", "Baker", "Cook", "Clerk", "Driver"):
        add(ws, title)
    near(ws, "A: Kochin", "A: Baker", "B: Cook", "C: Cook")
    assert take(ws, runner)["job"]["title"] == "Köchin"
    assert take(ws, runner)["job"]["title"] == "Cook"
    look_for(ws, "Roles: Driver, Baker")
    assert take(ws, runner)["job"]["title"] == "Baker"
    near(ws, "Clerk")
    look_for(ws, "Where: Kassel", version=2)
    assert take(ws, runner)["job"]["title"] == "Clerk"


def test_an_unread_ad_comes_before_a_recheck_and_a_copy_whatever_its_title(ws, clock):
    """Closeness and the turn of the others order the ads of one rank only."""
    jobs = {
        (kind, title): add(ws, f"{title} {kind}")
        for kind in ("hidden", "copy", "unread")
        for title in ("Nurse", "Baker")
    }
    for title in ("Nurse", "Baker"):
        judge(ws, jobs["hidden", title], "no_fit")
        ws.db.execute(
            "UPDATE job_signals SET duplicate_of=? WHERE job_id=?",
            (jobs["unread", title], jobs["copy", title]),
        )
    look_for(ws, "Roles: Nurse")
    names = {job_id: name for name, job_id in jobs.items()}
    for others_first, titles in ((False, ("Nurse", "Baker")), (True, ("Baker", "Nurse"))):
        with ws.db.connect() as conn:
            waiting = groups.waiting_jobs(conn, clock.stamp()[:10], others_first)
        assert [names[job["id"]] for job in waiting] == [
            ("unread", "Baker"),
            ("unread", "Nurse"),
            *((kind, title) for kind in ("hidden", "copy") for title in titles),
        ]


@pytest.mark.parametrize("line", ["I want to work as a nurse", "Where: Kassel", "Roles: ,"])
def test_without_job_titles_the_newest_ad_is_checked_first(ws, runner, line):
    """No line of job titles, or an empty one, changes nothing."""
    jobs = [add(ws, title) for title in ("Ward Nurse", "Senior Baker")]
    look_for(ws, line)
    assert [take(ws, runner)["job"]["id"] for _ in jobs] == jobs[::-1]


def test_role_hits_tie_by_arrival_even_with_older_language_guesses(ws, runner):
    """The rarer role comes first. Equally long nurse ads tie by arrival."""
    titles = ("Tailor", "Welder", "Ward Nurse", "Baker", "Care Home Nurse", "Potter")
    for title in titles:
        add(ws, title)
    newest = add(ws, "School Nurse")
    ws.db.execute("""UPDATE job_signals SET languages='["de"]' WHERE job_id=?""", (newest,))
    look_for(ws, "Roles: Nurse, Welder")
    ws.preferences.update_settings({"expected_version": 0, "spoken_languages": ["en"]})
    checked = [take(ws, runner)["job"]["title"] for _ in range(len(titles) + 1)]
    assert checked == [
        "Welder",
        "Ward Nurse",
        "School Nurse",
        "Care Home Nurse",
        "Tailor",
        "Baker",
        "Potter",
    ]


def test_every_fifth_check_goes_to_another_ad_across_days(ws, runner, clock, monkeypatch):
    """Four checks a day never reach a fifth one, so the count goes on the next day."""
    change(ws, daily_limit=4)
    look_for(ws, "Roles: Nurse")
    others = [add(ws, title) for title in ("Baker", "Tailor", "Potter")]
    for number in range(120):
        add(ws, f"Nurse {number}")

    def last(outside):
        """Only the two remaining jobs outside the original top 120 can be drawn."""
        assert len(outside) == 2
        return outside[-1]

    monkeypatch.setattr(order.random, "choice", last)
    days = []
    for _ in range(3):
        days.append([])
        for _ in range(4):
            job_id = take(ws, runner)["job"]["id"]
            days[-1].append(job_id in others)
            with acting_as(runner):
                assert ws.judge_jobs(answer(ws, job_id, "maybe"))["succeeded"] == 1
        assert take(ws, runner)["wait"] == "daily_limit"
        clock.advance(86400)
    assert days == [[False] * 4, [True, False, False, False], [False, True, False, False]]
    logged = ws.db.all("SELECT payload FROM events WHERE kind='job_judged' ORDER BY rowid")
    turns = [json.loads(event["payload"])["turn"] for event in logged]
    assert turns == ["top"] * 4 + ["oldest"] + ["top"] * 4 + ["random"] + ["top"] * 2


def test_a_check_that_could_not_start_keeps_the_turn_of_the_others(ws, runner, clock):
    """The oldest ad keeps its turn when the runner could not start."""
    look_for(ws, "Roles: Nurse")
    others = [add(ws, title) for title in ("Baker", "Tailor")]
    for number in range(6):
        add(ws, f"Nurse {number}")
    for _ in range(4):
        assert take(ws, runner)["job"]["id"] not in others
    first = take(ws, runner)["job"]["id"]
    report(ws, runner, "pending_login", first)
    report(ws, runner, "ready")
    assert first == others[0] == take(ws, runner)["job"]["id"]
    assert take(ws, runner)["job"]["id"] not in others


@pytest.mark.parametrize("date_field", ["published_at", "date_posted", None])
def test_automatic_checks_end_after_day_fourteen(ws, runner, clock, date_field):
    """Age from publication or first sight applies to new checks and rechecks alike."""
    first_day = clock.stamp(-14 * 86400)
    metadata = {date_field: first_day[:10]} if date_field else {}
    job = add(ws, "Plumber", metadata=metadata)
    found = clock.stamp() if date_field else first_day
    ws.db.execute("UPDATE jobs SET created_at=? WHERE id=?", (found, job))
    assert settings.read(ws, None)["waiting"] == 1
    clock.advance(16 * 3600)  # Midnight UTC.
    view = check_wait(ws, runner, "nothing_waiting")
    assert view["waiting"] == view["used_today"] == 0
    unchecked = ws.list_jobs(verdict="unchecked", include_counts=True)
    assert unchecked["counts"]["verdicts"]["unchecked"] == unchecked["total"] == 1
    assert unchecked["items"][0]["id"] == job
    judge(ws, job)
    ws.db.execute("UPDATE jobs SET content_version=2 WHERE id=?", (job,))
    assert ws.get_job(job)["verdict"]["outdated"]
    assert check_wait(ws, runner, "nothing_waiting")["waiting"] == 0


def test_only_the_allowed_inputs_leave(ws, runner, app, clock):
    """Check all keys with a profile, country, career facts, answers, notes and preferences."""
    career = app.state.career
    career.update_profile(
        ProfileUpdate(
            expected_version=career.get_profile()["version"],
            name="Ari Fiction",
            email="ari@example.org",
            location="Private location",
            phone="Private number",
            headline="Private headline",
            summary="Private summary",
        )
    )
    career.create_entry(
        EntryCreate(kind="project", title="Private project", narrative="Private experience.")
    )
    career_entry(career, "Nurse", organization="Private Works", narrative="Fictional experience.")
    for name in ("facts", "working_with_me", "writing"):
        ws.preferences.update_preferences(
            name, {"expected_version": 0, "items": [{"text": "Private instruction"}]}
        )
    ws.preferences.update_settings({"expected_version": 0, "country": "DE"})
    ws.set_triage(add(ws, "Private role"), "shortlisted", None)
    ws.db.execute("""UPDATE applications SET answers='{"question":"Private answer"}'""")
    title = "A" * 90
    kept = add(ws, title)
    judge(ws, kept, "no_fit")
    ws.keep_job(kept, True)
    dismissed = add(ws, "Earlier job")
    judge(ws, dismissed, "fits")
    ws.set_triage(dismissed, "dismissed", None, "Too far")
    job = add(
        ws,
        "Nurse",
        location="Bonn",
        posting="x" * POSTING_CHARS + "cut",
        metadata={"private": "Private detail", "description_complete": False},
    )
    ws.add_note(job, {"body": "Private note"})
    lines = ["A" * 2000] * 200
    ws.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": line} for line in lines]}
    )
    task = take(ws, runner)
    handout = task.pop("handout")
    assert task.pop("person_version") == person_version(ws)
    background = task.pop("background")
    assert "Fictional experience." in background and "rivate" not in background
    assert task == {
        "wait": None,
        "resume_at": None,
        "model": "haiku",
        "effort": "medium",
        "harness": "claude",
        "remaining_today": 149,
        "job": {
            "id": job,
            "title": "Nurse",
            "company": "Nurse Ltd",
            "location": "Bonn",
            "posting": "x" * POSTING_CHARS,
            "content_version": 1,
            "complete": False,
            "recheck": False,
            "open_to": "",
            "pay_field": "",
        },
        "looking_for": ["Nights"],
        "ruled_out": lines,
        "examples": [
            {
                "title": "Earlier job",
                "verdict": "fits",
                "decision": "dismissed",
                "reason": "Too far",
            },
            {"title": title[:80], "verdict": "no_fit", "decision": "kept", "reason": ""},
        ],
    }
    view = settings.read(ws, None)
    assert view["harness"] == "claude" and view["account"] == "owner@example.org"
    assert view["waiting"] == view["used_today"] == 1
    assert ws.get_settings("matching_runtime")["data"] == {
        "seen_at": clock.stamp(),
        "seen_by": runner.id,
        "started": [[clock.stamp(), job]],
        "exhausted_until": None,
        "daily_grant": None,
        "reports": {},
        "pending": {job: [runner.id, "claude"]},
        "handouts": {job: handout},
        "turns": {job: "top"},
        "cancelled": 0,
        "asked": {},
        "recheck": None,
        "overtaken": {},
        "handed": 1,
        "answers": {},
        "goes": went(person_version(ws)),
        "goes_at": clock.stamp(),
        "changed_permission": None,
    }


def test_the_background_goes_only_with_its_yes(ws, runner, app):
    """A grant from before it was asked for covers no check. The yes covers later changes too."""
    career, words = app.state.career, "Rebuilt the ward plan."
    career_entry(career, "Ward nurse", organization="Example Works", narrative=words)
    change(ws, provider="claude", allowed=True, account="reader@example.org")
    grant = ws.get_settings("matching")["data"]
    del grant["allowed"]["background"]
    ws.set_settings("matching", grant)
    first = add(ws, "Nurse")
    check_wait(ws, runner, "not_allowed")
    change(ws, provider="claude", allowed=True, account="reader@example.org")
    career_entry(career, "Head nurse", organization="Example Works")
    task = take(ws, runner)
    assert task["job"]["id"] == first
    assert words in task["background"] and "Head nurse" in task["background"]
    assert "Example Works" not in task["background"]


def test_only_recent_owner_corrections_are_examples(ws, runner):
    """Exclude agent actions, agent edits and jobs kept then dismissed."""
    for i in range(10):
        job = add(ws, f"Role {i}")
        judge(ws, job)
        ws.set_triage(job, "dismissed", None)
    kept = add(ws, "Kept then dismissed")
    judge(ws, kept, "no_fit")
    ws.keep_job(kept, True)
    ws.set_triage(kept, "dismissed", None)
    edited = add(ws, "Edited")
    judge(ws, edited)
    ws.set_triage(edited, "dismissed", None)
    with acting_as(token_actor("t", "Synthetic", "agent", "interactive")):
        ws.set_triage(edited, "dismissed", None, "Private edit")
        other = add(ws, "Other")
        judge(ws, other)
        ws.set_triage(other, "dismissed", None, "Private reason")
    add(ws, "Waiting")
    assert [item["title"] for item in take(ws, runner)["examples"]] == [
        f"Role {i}" for i in range(9, 1, -1)
    ]


def test_only_new_jobs_take_verdicts_even_if_the_clock_moves_back(ws, runner, clock, monkeypatch):
    """The owner can correct an earlier verdict even if dismissal has an earlier timestamp."""
    monkeypatch.setattr(job_changes, "now", clock.stamp)
    job = add(ws, "Earlier")
    judge(ws, job)
    clock.advance(-60)
    ws.set_triage(job, "dismissed", None, "Travel")
    assert ws.judge_jobs(answer(ws, job, "fits"))["items"][0]["error"]["code"] == "job_not_new"
    add(ws, "Waiting")
    assert take(ws, runner)["examples"] == [
        {"title": "Earlier", "verdict": "maybe", "decision": "dismissed", "reason": "Travel"}
    ]


def test_permission_and_holds_are_checked_on_every_job(ws, runner):
    """Neither an earlier grant nor an earlier release authorizes another posting."""
    add(ws, "First")
    add(ws, "Second")
    assert take(ws, runner)["job"]
    change(ws, provider="claude", allowed=False)
    check_wait(ws, runner, "off")
    change(ws, provider="claude", allowed=True)
    ws.preferences.update_preferences("looking_for", {"expected_version": 1, "items": []})
    check_wait(ws, runner, "search_not_described")
    ws.discovery.set_automation(True)
    check_wait(ws, runner, "automation_paused")
    ws.set_settings("recovery", {"cause": "unclean_stop"})
    check_wait(ws, runner, "recovery_required")
    ws.discovery.providers.closed = True
    check_wait(ws, runner, "providers_closed")
    change(ws, enabled=False)
    assert check_wait(ws, runner, "off")["used_today"] == 1


def test_seen_at_and_idle_states(ws, runner, clock):
    """Polls record liveness every five minutes and do not edit the owner's settings."""
    assert settings.read(ws, None)["state"] == "no_runner"
    first = check_wait(ws, runner, "nothing_waiting")
    before = ws.get_settings("matching_runtime")
    check_wait(ws, runner, "nothing_waiting")
    clock.advance(299)
    assert check_wait(ws, runner, "nothing_waiting") == first
    assert ws.get_settings("matching_runtime") == before
    clock.advance(1)
    assert check_wait(ws, runner, "nothing_waiting")["runner_seen_at"] == clock.stamp()
    add(ws, "New")
    clock.advance(599)
    assert settings.read(ws, None)["state"] == "judging"
    clock.advance(1)
    assert settings.read(ws, None)["state"] == "no_runner"
    assert take(ws, runner)["job"]
    assert settings.read(ws, None)["version"] == 1


@pytest.mark.parametrize(
    ("state", "seconds"), [("pending_quota", 3600), ("cli_missing", 300), ("failed", 300)]
)
def test_reported_waits(ws, runner, clock, state, seconds):
    """Repeated holds extend from the last report and retain their original start."""
    job = add(ws, "Role")
    take(ws, runner)
    report(ws, runner, state, job)
    first = clock.stamp()
    clock.advance(12)
    report(ws, runner, state)
    view = check_wait(ws, runner, state, clock.stamp(seconds))
    assert view["since"] == first
    assert view["used_today"] == int(state == "failed")
    clock.advance(seconds - 1)
    check_wait(ws, runner, state, clock.stamp(1))
    clock.advance(1)
    if state == "failed":
        check_wait(ws, runner, "retry_later", clock.stamp(288))
    else:
        assert take(ws, runner)["job"]["id"] == job


def test_a_model_the_account_lacks_is_tried_once_a_day_until_another_is_chosen(ws, runner, clock):
    """One refused job stands for all, costs no check and holds no other model."""
    add(ws, "First")
    job = add(ws, "Second")
    assert take(ws, runner)["job"]["id"] == job
    report(ws, runner, "model_unavailable", job, model="haiku")
    assert check_wait(ws, runner, "model_unavailable", clock.stamp(86400))["used_today"] == 0
    change(ws, provider="claude", effort="low")
    check_wait(ws, runner, "model_unavailable", clock.stamp(86400))
    change(ws, provider="claude", model="sonnet")
    assert take(ws, runner)["job"]["id"] == job
    # A run that still had the old model says nothing about the new one.
    report(ws, runner, "model_unavailable", job, model="haiku")
    assert take(ws, runner)["job"]["id"] == job
    change(ws, provider="claude", model="haiku")
    check_wait(ws, runner, "model_unavailable", clock.stamp(86400))
    clock.advance(86400)
    assert take(ws, runner)["model"] == "haiku"


@pytest.mark.parametrize("state", ["model_unavailable", "failed"])
def test_a_late_report_of_the_old_model_keeps_the_hold_of_the_new_one(
    ws, runner, token, clock, state
):
    """Another runner still had a job with the model from before."""
    jobs = [add(ws, "First"), add(ws, "Second"), add(ws, "Third")]
    data = token(scope="matching")
    slow = token_actor(data["id"], data["name"], "agent", "matching")
    assert take(ws, slow)["model"] == "haiku"
    change(ws, provider="claude", model="sonnet")
    assert take(ws, runner)["job"]["id"] == jobs[1]
    report(ws, runner, "model_unavailable", jobs[1], model="sonnet")
    report(ws, slow, state, jobs[2], model="haiku")
    check_wait(ws, runner, "model_unavailable", clock.stamp(86400))


@pytest.mark.parametrize("hold", ["pending_quota", "pending_login", "model_unavailable"])
@pytest.mark.parametrize("warning_first", [False, True])
def test_two_runners_keep_a_codex_warning_until_retry(ws, runner, token, hold, warning_first):
    """A warning takes priority in either order, even after the other runner signs in."""
    change(ws, provider="codex", allowed=True)
    other = token(scope="matching")
    second = token_actor(other["id"], other["name"], "agent", "matching")
    for title in ("First", "Second", "Third"):
        add(ws, title)
    runs = [(runner, take(ws, runner), "codex_warning"), (second, take(ws, second), hold)]
    for actor, run, state in runs if warning_first else reversed(runs):
        report(ws, actor, state, run["job"]["id"], "codex", model=run["model"])
    check_wait(ws, runner, "codex_warning")
    report(ws, second, "ready", harness="codex")
    assert check_wait(ws, runner, "codex_warning")["used_today"] == 1
    settings.ask(ws, None, None)
    assert take(ws, runner)["job"]


def test_login_requires_ready_from_chosen_cli(ws, runner, clock):
    """Only the chosen CLI can change the hold or refund a release."""
    job = add(ws, "Role")
    take(ws, runner)
    report(ws, runner, "pending_login", job, "codex")
    assert settings.read(ws, None)["used_today"] == 1
    report(ws, runner, "pending_login", job)
    clock.advance(7200)
    report(ws, runner, "ready", harness="codex")
    assert check_wait(ws, runner, "pending_login")["used_today"] == 0
    report(ws, runner, "ready")
    assert take(ws, runner)["job"]["id"] == job


def test_failed_newest_does_not_block_others_or_get_a_third_try(ws, runner, clock):
    """Once the failure hold ends, skip the newest until its own cooldown ends."""
    older = add(ws, "Older")
    newest = add(ws, "Newest")
    assert take(ws, runner)["job"]["id"] == newest
    report(ws, runner, "failed", newest)
    clock.advance(300)
    assert take(ws, runner)["job"]["id"] == older
    judge(ws, older)
    check_wait(ws, runner, "retry_later", clock.stamp(300))
    clock.advance(300)
    assert take(ws, runner)["job"]["id"] == newest
    check_wait(ws, runner, "retry_later", clock.stamp(86400 - 600))
    clock.advance(86400 - 600)
    assert take(ws, runner)["job"]["id"] == newest
    assert len(ws.get_settings("matching_runtime")["data"]["started"]) == 3


def test_reduced_limit_and_interactive_verdict(ws, runner, clock):
    """Below usage, wait until usage actually falls below the new limit."""
    job = add(ws, "Outdated")
    with acting_as(token_actor("i", runner.name, "agent", "interactive")):
        judge(ws, job)
    ws.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Travel"}]}
    )
    rest(ws, clock)
    assert take(ws, runner)["job"]["recheck"]
    clock.advance(60)
    add(ws, "Second")
    assert take(ws, runner)["remaining_today"] == 148
    change(ws, daily_limit=1)
    add(ws, "Third")
    assert check_wait(ws, runner, "daily_limit", clock.stamp(86400))["used_today"] == 2
    clock.advance(86399)
    check_wait(ws, runner, "daily_limit", clock.stamp(1))
    clock.advance(1)
    assert take(ws, runner)["remaining_today"] == 0


def spend(ws, clock, count):
    """Count synthetic starts without preparing or running each ad."""
    history = ws.get_settings("matching_runtime")["data"]
    history["started"].extend((clock.stamp(), f"spent-{i}") for i in range(count))
    ws.set_settings("matching_runtime", history)


def test_daily_extra_stops_again_and_each_press_lasts_a_day(ws, runner, clock):
    """Only the latest press lasts a day and neither changes the saved limit."""
    for title in ("One", "Two", "Three"):
        add(ws, title)
    assert take(ws, runner)["remaining_today"] == 149
    spend(ws, clock, 149)
    stopped = check_wait(ws, runner, "daily_limit", clock.stamp(86400))
    clock.advance(60)
    with pytest.raises(DomainError) as refused, acting_as(runner):
        settings.answer_daily(ws, None, settings.DailyMore(expected_version=stopped["daily_more"]))
    assert refused.value.status == 403
    first = settings.DailyMore(expected_version=stopped["daily_more"])
    owner, barrier = current_actor(), Barrier(2, timeout=5)

    def press(_):
        """Begin both presses from the same view at the same time."""
        barrier.wait()
        with acting_as(owner):
            try:
                return settings.answer_daily(ws, None, first)["state"]
            except DomainError as error:
                return error.status

    with ThreadPoolExecutor(2) as pool:
        assert set(pool.map(press, range(2))) == {"judging", 409}
    clock.advance(1)
    assert take(ws, runner)["remaining_today"] == 149
    spend(ws, clock, 149)
    stopped = check_wait(ws, runner, "daily_limit", clock.stamp(86400))
    clock.advance(59)
    settings.answer_daily(ws, None, settings.DailyMore(expected_version=stopped["daily_more"]))
    assert ws.get_settings("matching_runtime")["data"]["daily_grant"] == [clock.stamp(), 150]
    clock.advance(1)
    assert take(ws, runner)["remaining_today"] == 149
    assert ws.get_settings("matching")["data"]["daily_limit"] == 150
    clock.advance(86399)
    with ws.db.connect() as conn:
        assert settings.runtime(conn, clock.stamp())["daily_grant"] is None


def test_daily_extra_keeps_its_size_across_edits_and_goes_on_restore(ws, runner, clock, tmp_path):
    """An edit invalidates the displayed stop, and a restore keeps only the starts."""
    add(ws, "One")
    assert take(ws, runner)["remaining_today"] == 149
    add(ws, "Two")
    change(ws, daily_limit=1)
    view = settings.read(ws, None)
    value = settings.DailyMore(expected_version=view["daily_more"])
    change(ws, daily_limit=5)
    with pytest.raises(DomainError) as stale:
        settings.answer_daily(ws, None, value)
    assert stale.value.status == 409
    change(ws, daily_limit=1)
    spend(ws, clock, 3)
    clock.advance(180)
    view = settings.read(ws, None)
    settings.answer_daily(ws, None, settings.DailyMore(expected_version=view["daily_more"]))
    change(ws, daily_limit=3)
    with ws.db.connect() as conn:
        history = settings.runtime(conn, clock.stamp())
        assert history["daily_grant"] == [clock.stamp(), 1]
        assert settings.daily_places(history, 0, 3, clock.stamp())[0] == 1
    change(ws, daily_limit=1)
    clock.advance(1)
    assert take(ws, runner)["remaining_today"] == 0
    add(ws, "Three")
    clock.advance(86219)  # The four starts before the press age out first.
    assert take(ws, runner)["wait"] == "daily_limit"
    backup = tmp_path / "daily.sqlite"
    ws.db.backup(backup)
    restore_database(ws, backup)
    history = ws.get_settings("matching_runtime")["data"]
    assert len(history["started"]) == 1 and "daily_grant" not in history


def test_a_new_daily_stop_refuses_the_previous_days_answer(ws, runner, clock):
    """The same saved limit can stop two days in a row with distinct versions."""
    change(ws, daily_limit=1)
    for title in ("One", "Two", "Three"):
        add(ws, title)
    take(ws, runner)
    first = settings.read(ws, None)["daily_more"]
    assert first
    clock.advance(86401)
    take(ws, runner)
    next_stop = settings.read(ws, None)["daily_more"]
    assert next_stop and next_stop != first
    with pytest.raises(DomainError) as stale:
        settings.answer_daily(ws, None, settings.DailyMore(expected_version=first))
    assert stale.value.status == 409


def test_one_handout_with_five_thousand_started_checks(ws, runner, clock):
    """A full day of starts still admits a handout after the owner lets checks go on."""
    change(ws, daily_limit=5000)
    add(ws, "One")
    assert take(ws, runner)["remaining_today"] == 4999
    spend(ws, clock, 4999)
    add(ws, "Two")
    view = settings.read(ws, None)
    assert view["state"] == "daily_limit" and view["used_today"] == 5000
    size = len(encode(ws.get_settings("matching_runtime")["data"]).encode())
    clock.advance(1)
    settings.answer_daily(ws, None, settings.DailyMore(expected_version=view["daily_more"]))
    clock.advance(1)
    started = perf_counter()
    taken = take(ws, runner)
    print(
        f"5,000 starts: {size:,} bytes in runtime; one handout: {(perf_counter() - started) * 1000:.1f} ms"
    )
    assert taken["job"]["title"] == "Two" and taken["remaining_today"] == 4999


@pytest.mark.parametrize("limit", [1, 2])
@pytest.mark.parametrize("same_token", [True, False])
def test_two_runners_share_the_limit_and_skip_each_others_jobs(
    ws, runner, token, limit, same_token
):
    """Simultaneous requests never spend one slot twice or release one job twice."""
    change(ws, daily_limit=limit)
    add(ws, "One")
    add(ws, "Two")
    second = runner
    if not same_token:
        other = token(scope="matching")
        second = token_actor(other["id"], other["name"], "agent", "matching")
    barrier = Barrier(2, timeout=5)

    def start(actor):
        """Begin both calls together."""
        barrier.wait()
        return take(ws, actor)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(start, [runner, second]))
    assert len({answer["job"]["id"] for answer in results if not answer["wait"]}) == limit
    assert sum(answer["wait"] == "daily_limit" for answer in results) == 2 - limit
    assert settings.read(ws, None)["used_today"] == limit


@pytest.mark.parametrize("change_token", ["revoked", "expired", "future", "ended", "scope"])
def test_runner_rechecked_under_lock(ws, runner, change_token):
    """A credential changed after request authentication can neither read nor refund."""
    before = ws.get_settings("matching_runtime")["data"]
    if change_token == "revoked":
        ws.auth.revoke_token(runner.id)
    elif change_token == "ended":
        ws.set_settings("generation", {"value": 1})
    else:
        clause = {
            "expired": "expires_at='2000-01-01'",
            "future": "generation=1",
            "scope": "scope='interactive'",
        }[change_token]
        ws.db.execute(f"UPDATE api_tokens SET {clause} WHERE id=?", (runner.id,))
    with pytest.raises(DomainError) as refused:
        take(ws, runner)
    assert refused.value.status == 401
    with pytest.raises(DomainError) as refused:
        report(ws, runner, "ready")
    assert refused.value.status == 401
    assert ws.get_settings("matching_runtime")["data"] == before


def test_runner_routes_reject_owner_and_free_text(client, owner_token, token):
    """The owner can configure the runner but cannot act as one."""
    base = "/api/v1/matching"
    body = {"harness": "claude", "state": "ready", "job_id": None}
    for headers in ({}, owner_token["headers"]):
        assert client.post(base + "/next", headers=headers, json={}).status_code == 403
        assert client.post(base + "/report", headers=headers, json=body).status_code == 403
    headers = token(scope="matching")["headers"]
    for invalid in (None, {"ready": "not a permission"}):
        refused = client.post(base + "/next", headers=headers, json=invalid)
        assert (refused.status_code, refused.json()["error"]["code"]) == (422, "validation")
    refusal = {"code": "private output", "content_version": 1, "person_version": "v"}
    for change in (
        {"state": "private output"},
        {"message": "private output"},
        {"refusal": refusal},
    ):
        assert client.post(base + "/report", headers=headers, json=body | change).status_code == 422
    assert client.post(base + "/report", headers=headers, json=body).json() == {"state": "ready"}
    assert client.post(base + "/next", headers=headers, json={}).json() == {
        "wait": "off",
        "permission": None,
        "account_digest": None,
        "harness": None,
        "model": None,
        "effort": None,
        "resume_at": None,
        "remaining_today": 150,
        "person_version": None,
    }


def test_a_refusal_belongs_to_one_handout_and_only_its_inputs(ws, runner, clock):
    """Replays and late reports cannot block a different ad or publish the profile version."""
    job = add(ws, "Library")
    task = take(ws, runner)
    refused = queue.MatchingReport(
        handout=task["handout"],
        harness="claude",
        state="ready",
        job_id=job,
        permission=ws.get_settings("matching")["data"]["allowed"]["id"],
        refusal={
            "code": "tool_violation",
            "content_version": 1,
            "person_version": task["person_version"],
        },
    )
    query = {"kind": "job_check_refused"}
    with acting_as(runner):
        queue.report(ws, refused)
        queue.report(ws, refused)
        assert ws.events.list_events(query)["total"] == 0
        [failed] = [
            item["event"]
            for item in ws.timeline(job_id=job)["items"]
            if item["event"]["kind"] == "job_check_refused"
        ]
        assert failed["payload"] == {"refusal": "tool_violation", "content_version": 1}
    assert ws.events.list_events(query)["total"] == 1
    assert take(ws, runner)["wait"] == "nothing_waiting"
    clock.advance(601)
    ws.db.execute("UPDATE jobs SET content_version=2 WHERE id=?", (job,))
    assert ws.get_job(job)["group"]["why"] == "waiting"
    assert take(ws, runner)["job"]["content_version"] == 2
    latest = answer(ws, job, "fits")
    latest.items[0].content_version = 2
    before = ws.get_settings("ai_usage")
    with acting_as(runner):
        queue.report(ws, refused)
        assert ws.judge_jobs(latest)["succeeded"] == 1
    assert ws.get_settings("ai_usage") == before
    assert ws.events.list_events(query)["total"] == 1


def test_a_timeout_does_not_repeat_the_reason_for_an_earlier_refusal(ws, runner, clock):
    """The signed opinion and the stop on automatic retries outlast the reason."""
    job = add(ws, "Library")
    judge(ws, job, "fits")
    ws.db.execute("UPDATE jobs SET content_version=2 WHERE id=?", (job,))
    opinion = ws.get_job(job)["verdict"]
    for state, reason in (("ready", "reason_too_long"), ("failed", None)):
        settings.ask(ws, None, settings.MatchingAsk(job_id=job))
        task = take(ws, runner)
        assert task["job"]["id"] == job
        value = queue.MatchingReport(
            harness="claude",
            state=state,
            job_id=job,
            handout=task["handout"],
            permission=ws.get_settings("matching")["data"]["allowed"]["id"],
            refusal=reason
            and {
                "code": reason,
                "content_version": 2,
                "person_version": task["person_version"],
            },
        )
        with acting_as(runner):
            queue.report(ws, value)
        assert settings.read(ws, None)["asked"] == [{"job_id": job, "state": "failed"}]
        for read in (ws.get_job(job), ws.job_summary(job)):
            assert read["group"]["why"] == "fits"
            assert read["group"]["refusal"] == (reason or "failed")
        assert ws.get_job(job)["verdict"] == opinion
    clock.advance(86401)
    assert take(ws, runner)["wait"] == "nothing_waiting"
    assert ws.get_job(job)["group"]["refusal"] == "failed"


@pytest.mark.parametrize("edit", ["ad", "wishes", "languages"])
def test_a_changed_input_clears_the_refusal_everywhere(ws, runner, clock, edit):
    """When the queue can send the job again the same job reads as waiting."""
    job = add(ws, "Library")
    task = take(ws, runner)
    with acting_as(runner):
        queue.report(
            ws,
            queue.MatchingReport(
                harness="claude",
                state="ready",
                job_id=job,
                handout=task["handout"],
                permission=ws.get_settings("matching")["data"]["allowed"]["id"],
                refusal={
                    "code": "tool_violation",
                    "content_version": 1,
                    "person_version": task["person_version"],
                },
            ),
        )
    clock.advance(86401)
    assert ws.get_job(job)["group"]["why"] == "failed"
    assert take(ws, runner)["wait"] == "nothing_waiting"
    assert ws.list_jobs(include_counts=True)["counts"]["verdicts"]["unchecked_failed"] == 1
    if edit == "ad":
        ws.db.execute("UPDATE jobs SET content_version=2 WHERE id=?", (job,))
    elif edit == "languages":
        ws.preferences.update_settings({"expected_version": 0, "spoken_languages": ["en"]})
    else:
        ws.preferences.update_preferences(
            "looking_for", {"expected_version": 1, "items": [{"text": "Days"}]}
        )
    rest(ws, clock)
    page = ws.list_jobs(verdict="unchecked", include_counts=True)
    assert page["counts"]["verdicts"]["unchecked_failed"] == 0
    [row] = page["items"]
    for read in (row, ws.job_summary(job), ws.get_job(job)):
        assert read["group"] == {"name": "unchecked", "why": "waiting", "kept_at": None}
        assert read["verdict"] is None
    assert settings.read(ws, None)["waiting"] == 1
    assert take(ws, runner)["job"]["id"] == job


def test_repeated_refund_cannot_erase_a_previous_failure(ws, runner, clock):
    """Repeating a quota report for a retry must leave the first attempt counted."""
    job = add(ws, "Retry")
    take(ws, runner)
    report(ws, runner, "failed", job)
    clock.advance(600)
    take(ws, runner)
    report(ws, runner, "pending_quota", job)
    report(ws, runner, "pending_quota", job)
    assert settings.read(ws, None)["used_today"] == 1


def test_only_the_recipient_can_return_a_slot(ws, runner, token, clock):
    """Another runner's report cannot refund a job, and ready cannot bypass quota."""
    job = add(ws, "Reserved")
    take(ws, runner)
    other = token(scope="matching")
    actor = token_actor(other["id"], other["name"], "agent", "matching")
    report(ws, actor, "pending_quota", job)
    report(ws, runner, "ready")
    assert check_wait(ws, runner, "pending_quota", clock.stamp(3600))["used_today"] == 1


def test_each_reported_check_counts_what_it_used(ws, runner, clock):
    """Also after another permission, but no job that was not handed out and no sign-in check."""
    jobs = [add(ws, title) for title in ("Waiting", "Without numbers", "Counted")]
    used = {"input_tokens": 900, "cached_input_tokens": 100, "output_tokens": 60}
    assert take(ws, runner)["job"]["id"] == jobs[2]
    assert take(ws, runner)["job"]["id"] == jobs[1]
    change(ws, provider="codex", allowed=True)
    report(ws, runner, "ready", jobs[2], usage=used)
    report(ws, runner, "failed", jobs[1])
    report(ws, runner, "ready", jobs[0], usage=used)
    report(ws, runner, "ready")
    total = {"runs": 2, "unreported": 1, **used}
    hours = ws.get_settings("ai_usage")["data"]["hours"]
    assert hours == {clock.stamp()[:13]: {"check_job": {"claude": total}}}


def test_a_repeated_report_after_withdrawal_counts_usage_once(ws, runner, clock):
    """Withdrawal ends permission to judge, but the first report still accounts for the run."""
    job = add(ws, "Library")
    task = take(ws, runner)
    used = {"input_tokens": 930, "output_tokens": 108}
    value = queue.MatchingReport(
        harness="claude",
        state="ready",
        job_id=job,
        handout=task["handout"],
        permission=ws.get_settings("matching")["data"]["allowed"]["id"],
        usage=used,
        refusal={
            "code": "reason_too_long",
            "content_version": 1,
            "person_version": task["person_version"],
        },
    )
    change(ws, allowed=False)
    with acting_as(runner):
        queue.report(ws, value)
        queue.report(ws, value)
    total = {"runs": 1, "unreported": 0, "cached_input_tokens": 0, **used}
    hours = ws.get_settings("ai_usage")["data"]["hours"]
    assert hours == {clock.stamp()[:13]: {"check_job": {"claude": total}}}
    assert job not in ws.get_settings("matching_runtime")["data"]["handouts"]
    assert settings.read(ws, None)["used_today"] == 1
    assert ws.get_job(job)["group"]["why"] == "waiting"


def test_a_missed_result_does_not_block_the_next_job(ws, runner):
    """A runner that disappears mid-job leaves its release counted and other jobs eligible."""
    older = add(ws, "Older")
    newest = add(ws, "Newest")
    assert take(ws, runner)["job"]["id"] == newest
    assert take(ws, runner)["job"]["id"] == older
    assert settings.read(ws, None)["used_today"] == 2


def test_forgotten_job_refuses_a_late_answer(ws, runner):
    """Deleting a released job leaves its slot spent and the queue usable."""
    job = add(ws, "Forgotten")
    assert take(ws, runner)["job"]["id"] == job
    ws.forget_job(job, ws.get_job(job)["version"])
    with acting_as(runner):
        assert ws.judge_jobs(answer(ws, job))["items"][0]["error"]["code"] == "not_found"
    report(ws, runner, "ready", job)
    assert check_wait(ws, runner, "nothing_waiting")["used_today"] == 1


def test_restore_keeps_the_installations_limit(ws, clock, tmp_path, token, client):
    """Restoring yesterday's jobs must not replenish today's allowance."""
    change(ws, daily_limit=1)
    job = add(ws, "Waiting")
    headers = token(scope="matching")["headers"]
    backup = tmp_path / "earlier.sqlite"
    ws.db.backup(backup)
    taken = client.post(
        "/api/v1/matching/next",
        headers=headers,
        json={"ready": ws.get_settings("matching")["data"]["allowed"]["id"]},
    )
    assert taken.json()["remaining_today"] == 0
    restore_database(ws, backup)
    history = ws.get_settings("matching_runtime")["data"]
    assert [entry[1] for entry in history["started"]] == [job]
    assert not {"pending", "handouts", "seen_at", "seen_by"} & history.keys()
    late = client.post("/api/v1/jobs/judge", headers=headers, json=answer(ws, job).model_dump())
    assert late.status_code == 401
    refund = {"harness": "claude", "state": "pending_login", "job_id": job}
    assert client.post("/api/v1/matching/report", headers=headers, json=refund).status_code == 401
    owner = token(kind="owner")
    with acting_as(token_actor(owner["id"], owner["name"])):
        ws.discovery.complete_recovery()
        change(ws, provider="claude", allowed=True)
        fresh = token(scope="matching")
        actor = token_actor(fresh["id"], fresh["name"], "agent", "matching")
        check_wait(ws, actor, "daily_limit", clock.stamp(86400))


def test_same_problem_survives_retries_but_not_a_new_permission(ws, runner, clock):
    """Time since the first report survives expiry until a different state is reported."""
    add(ws, "Role")
    first = clock.stamp()
    report(ws, runner, "pending_quota")
    clock.advance(3600)
    report(ws, runner, "pending_quota")
    assert check_wait(ws, runner, "pending_quota", clock.stamp(3600))["since"] == first
    change(ws, provider="codex", allowed=True)
    report(ws, runner, "pending_login", harness="codex")
    assert check_wait(ws, runner, "pending_login")["since"] == clock.stamp()
    change(ws, provider="claude", allowed=True)
    assert settings.read(ws, None)["state"] == "judging"
    report(ws, runner, "failed")
    assert check_wait(ws, runner, "failed", clock.stamp(300))["since"] == clock.stamp()


def test_a_merge_cannot_disguise_a_non_owner_edit(ws, runner):
    """An unrelated later owner edit can move onto a job without replacing its reason."""
    target = add(ws, "Target")
    judge(ws, target)
    ws.set_triage(target, "dismissed", None)
    with acting_as(token_actor("t", "Synthetic", "agent", "interactive")):
        ws.set_triage(target, "dismissed", None, "Private edit")
    source = add(ws, "Source")
    ws.set_triage(source, "dismissed", None)
    ws.set_triage(source, "dismissed", None, "Different job")
    ws.merge_jobs(source, target, None, None)
    own = add(ws, "Owner")
    judge(ws, own)
    ws.set_triage(own, "dismissed", None, "Earlier")
    ws.set_triage(own, "dismissed", None, "Later")
    add(ws, "Waiting")
    assert take(ws, runner)["examples"] == [
        {"title": "Owner", "verdict": "maybe", "decision": "dismissed", "reason": "Later"}
    ]


@pytest.mark.parametrize("extra", [-1, 0, 1])
def test_cut_posting_is_incomplete(ws, runner, extra):
    """Only an uncut posting can be complete."""
    add(ws, "Boundary", posting="x" * (POSTING_CHARS + extra))
    assert take(ws, runner)["job"]["complete"] is (extra <= 0)


def test_late_report_cannot_refund_a_stored_verdict(ws, runner, clock):
    """A later verdict proves the release was used."""
    job = add(ws, "Counted")
    take(ws, runner)
    clock.advance(1)
    judge(ws, job)
    report(ws, runner, "pending_login", job)
    assert settings.read(ws, None)["used_today"] == 1


def test_new_search_can_recheck_successful_verdicts(ws, runner, clock):
    """A successful check uses a daily slot, without exhausting the job's retries."""
    job = add(ws, "Tuning")
    take(ws, runner)
    clock.advance(1)
    judge(ws, job)
    ws.preferences.update_preferences(
        "ruled_out", {"expected_version": 0, "items": [{"text": "Travel"}]}
    )
    rest(ws, clock)
    clock.advance(300)
    assert take(ws, runner)["job"]["recheck"]
    clock.advance(600)
    assert take(ws, runner)["job"]["recheck"]
    assert check_wait(ws, runner, "retry_later", clock.stamp(86400 - 600))["used_today"] == 3


@pytest.mark.parametrize("seconds", [1, 30 * 86400])
def test_clock_rollback_keeps_usage_and_bounds_the_quota_wait(ws, runner, clock, seconds):
    """A clock correction cannot refund a start or extend either wait on every poll."""
    job = add(ws, "Waiting")
    change(ws, daily_limit=1)
    assert take(ws, runner)["job"]["id"] == job
    report(ws, runner, "pending_quota")
    clock.advance(-seconds)
    corrected = clock.stamp()
    quota_end, day_end = clock.stamp(3600), clock.stamp(86400)
    assert settings.read(ws, None)["used_today"] == 1
    clock.advance(1)
    view = check_wait(ws, runner, "pending_quota", quota_end)
    assert view["since"] == corrected
    clock.advance(3599)
    assert check_wait(ws, runner, "daily_limit", day_end)["used_today"] == 1
    clock.advance(86400 - 3600)
    assert take(ws, runner)["job"]["id"] == job


@pytest.mark.parametrize("broken", [[], {"started": [None]}, {"seen_at": "broken", "started": []}])
def test_permission_can_be_withdrawn_with_damaged_history(ws, runner, broken):
    """Unusable runner data must never roll back the owner's withdrawal."""
    ws.set_settings("matching_runtime", broken)
    with pytest.raises(DomainError) as refused:
        take(ws, runner)
    assert refused.value.code == "matching_runtime"
    assert "permission" in refused.value.message and "24 hours" in refused.value.message
    assert change(ws, allowed=False)["state"] == "off"
    assert "allowed" not in ws.get_settings("matching")["data"]


def test_clock_change_drops_a_report_with_a_stale_start(ws, runner, clock):
    """An inverted report interval cannot leave a permanent login hold."""
    report(ws, runner, "pending_login")
    history = ws.get_settings("matching_runtime")["data"]
    history["reports"]["claude"]["at"] = clock.stamp(-60)
    ws.set_settings("matching_runtime", history)
    check_wait(ws, runner, "nothing_waiting")


def test_regrant_repairs_only_damaged_history(ws, runner, clock):
    """An explicit grant exhausts a damaged day's allowance without resetting valid usage."""
    job = add(ws, "Waiting")
    ws.set_settings("matching_runtime", {"started": [None]})
    assert change(ws, daily_limit=2)["state"] == "failed"
    grant = {"provider": "claude", "allowed": True}
    assert change(ws, **grant)["used_today"] == 2
    assert ws.get_settings("matching_runtime")["data"]["started"] == []
    check_wait(ws, runner, "daily_limit", clock.stamp(86400))
    assert change(ws, daily_limit=1000)["used_today"] == 1000
    clock.advance(86399)
    check_wait(ws, runner, "daily_limit", clock.stamp(1))
    clock.advance(1)
    assert take(ws, runner)["job"]["id"] == job
    before = ws.get_settings("matching_runtime")
    assert before["data"]["exhausted_until"] is None
    change(ws, **grant)
    assert ws.get_settings("matching_runtime") == before


def test_second_repair_and_clock_rollback_bound_the_hold(ws, runner, clock):
    """A second repair starts a fresh day, capped at one day after a clock correction."""
    job = add(ws, "Waiting")
    for _ in range(2):
        ws.set_settings("matching_runtime", [])
        change(ws, provider="claude", allowed=True)
        check_wait(ws, runner, "daily_limit", clock.stamp(86400))
        clock.advance(60)
    clock.advance(-30 * 86400)
    end = clock.stamp(86400)
    assert settings.read(ws, None)["used_today"] == 150
    clock.advance(1)
    check_wait(ws, runner, "daily_limit", end)
    clock.advance(86399)
    assert take(ws, runner)["job"]["id"] == job


def test_restore_keeps_repair_deadline(ws, token, clock, tmp_path):
    """A restore and a fresh permission neither replenish nor extend the repair hold."""
    job = add(ws, "Waiting")
    backup = tmp_path / "before.sqlite"
    ws.db.backup(backup)
    ws.set_settings("matching_runtime", [])
    change(ws, provider="claude", allowed=True)
    end = clock.stamp(86400)
    clock.advance(3600)
    restore_database(ws, backup)
    owner = token(kind="owner")
    with acting_as(token_actor(owner["id"], owner["name"])):
        ws.discovery.complete_recovery()
        change(ws, provider="claude", allowed=True)
        fresh = token(scope="matching")
        actor = token_actor(fresh["id"], fresh["name"], "agent", "matching")
        check_wait(ws, actor, "daily_limit", end)
        clock.advance(86400 - 3600)
        assert take(ws, actor)["job"]["id"] == job


def test_a_runner_answers_each_job_it_was_handed_once(ws, runner, token):
    """A repeat, another runner and a job never handed out are refused."""
    first, second = add(ws, "First"), add(ws, "Second")
    other = token(scope="matching")

    def refusal(actor, job):
        """The code that refuses this actor's verdict on the job, or None."""
        with acting_as(actor):
            return (ws.judge_jobs(answer(ws, job))["items"][0].get("error") or {}).get("code")

    assert take(ws, runner)["job"]["id"] == second
    assert refusal(runner, first) == "not_handed_out"
    assert refusal(token_actor(other["id"], "Other", "agent", "matching"), second) == (
        "not_handed_out"
    )
    assert refusal(runner, second) is None
    judge(ws, second, "fits")
    assert refusal(runner, second) == "not_handed_out"
    assert ws.get_job(second)["verdict"]["verdict"] == "fits"


def test_a_verdict_of_anybody_ends_the_handout(ws, runner):
    """The runner's older answer must not replace what an agent or the owner said meanwhile."""
    job = add(ws, "Role")
    assert take(ws, runner)["job"]["id"] == job
    judge(ws, job, "fits")
    with acting_as(runner):
        [refused] = ws.judge_jobs(answer(ws, job))["items"]
    assert refused["error"]["code"] == "not_handed_out"
    assert ws.get_job(job)["verdict"]["verdict"] == "fits"


def choose(ws, cli):
    """Let the owner choose another CLI."""
    change(ws, provider=cli, allowed=True)


STALE = {
    "off": [lambda ws: change(ws, enabled=False)],
    "withdrawn": [lambda ws: change(ws, provider="claude", allowed=False)],
    "paused": [lambda ws: ws.discovery.set_automation(True)],
    "other CLI": [lambda ws: choose(ws, "codex")],
    "other account": [
        lambda ws: change(ws, provider="claude", allowed=True, account="other@example.org")
    ],
}
BACK = {
    "off": lambda ws: choose(ws, "claude"),
    "withdrawn": lambda ws: change(ws, provider="claude", allowed=True),
    "paused": lambda ws: ws.discovery.set_automation(False),
    "other CLI": lambda ws: choose(ws, "claude"),
    "other account": lambda ws: choose(ws, "claude"),
}
STALE |= {f"{name} and back": [*steps, BACK[name]] for name, steps in STALE.items()}


@pytest.mark.parametrize("steps", STALE.values(), ids=STALE)
def test_no_answer_outlives_what_allowed_its_run(ws, runner, steps):
    """The owner's change ends the handout for good, and the started check stays counted."""
    job = add(ws, "Role")
    assert take(ws, runner)["job"]["id"] == job
    for step in steps:
        step(ws)
    with acting_as(runner):
        [refused] = ws.judge_jobs(answer(ws, job))["items"]
    assert refused["error"]["code"] == "not_handed_out"
    assert ws.get_job(job)["verdict"] is None
    view = settings.read(ws, None)
    assert (view["used_today"], view["checking"]) == (1, False)
    # The program did nothing wrong: the job waits for nothing once checks may go on.
    released = take(ws, runner)
    if len(steps) > 1 or view["state"] == "judging":
        assert released["job"]["id"] == job
        assert settings.read(ws, None)["used_today"] == 2
    else:
        assert released["wait"] == view["state"] != "retry_later"


def test_a_hold_nobody_recorded_still_refuses_the_answer(ws, runner):
    """The verdict checks the owner's settings itself, not only that its handout is there."""
    job = add(ws, "Role")
    take(ws, runner)
    ws.set_settings("matching", {"enabled": True})
    with acting_as(runner):
        [refused] = ws.judge_jobs(answer(ws, job))["items"]
    assert refused["error"]["code"] == "not_handed_out"


@pytest.mark.parametrize("lower", [False, True])
def test_the_last_check_of_the_day_keeps_its_answer(ws, runner, lower):
    """The limit counts starts: one that was allowed is stored, also under a lower limit."""
    jobs = [add(ws, "First"), add(ws, "Second")]
    change(ws, daily_limit=2)
    assert [take(ws, runner)["job"]["id"] for _ in jobs] == jobs[::-1]
    if lower:
        change(ws, daily_limit=1)
    with acting_as(runner):
        assert all(ws.judge_jobs(answer(ws, job))["succeeded"] == 1 for job in jobs)


def test_a_waiting_job_is_released_only_to_a_cli_that_was_checked(ws, runner):
    """Nothing is counted or sent before the runner names the chosen CLI as ready."""
    job = add(ws, "Role")
    for ready in (None, "a" * 32):
        with acting_as(runner):
            asked = queue.next_job(ws, ready)
        assert (asked["wait"], asked["harness"], "job" in asked) == ("check_cli", "claude", False)
    assert settings.read(ws, None)["used_today"] == 0
    assert take(ws, runner)["job"]["id"] == job


def test_the_owner_sees_who_checks_and_whether_a_job_is_read_now(ws, runner, clock, monkeypatch):
    """The last job being read is neither a job to retry nor nothing to do."""
    view = settings.read(ws, None)
    assert (view["state"], view["runner"], view["checking"]) == ("no_runner", None, False)
    assert view["runs"] == []
    job = add(ws, "Role")
    take(ws, runner)
    view = settings.read(ws, None)
    assert (view["runner"], view["checking"]) == ("command", True)
    check = ai_runs.AiRun(
        purpose="check_job",
        program="claude",
        model="haiku",
        effort="medium",
        subject=job,
        since=clock.stamp(),
    )
    assert view["runs"] == [check]
    cv = ai_runs.AiRun(purpose="make_cv", program="codex", since=clock.stamp())
    monkeypatch.setattr(ws, "helper", SimpleNamespace(running={"make_cv": cv}))
    assert settings.read(ws, None)["runs"] == [cv, check]
    monkeypatch.setattr(ws, "helper", None)
    # The run ends within its time, and then its answer is on the way.
    clock.advance(CHECK_SECONDS + 59)
    assert settings.read(ws, None)["checking"]
    clock.advance(1)
    view = settings.read(ws, None)
    assert (view["checking"], view["runs"]) == (False, [])
    clock.advance(-CHECK_SECONDS - 60)
    with acting_as(runner):
        assert ws.judge_jobs(answer(ws, job))["succeeded"] == 1
    view = settings.read(ws, None)
    assert (view["state"], view["checking"], view["runs"]) == ("nothing_waiting", False, [])


def test_a_long_check_keeps_its_runner(ws, runner, clock):
    """Who takes a job asks for nothing more until the check ends, which can take 5 minutes."""
    check_wait(ws, runner, "nothing_waiting")
    clock.advance(299)
    job = add(ws, "Role")
    take(ws, runner)
    clock.advance(CHECK_SECONDS)
    view = settings.read(ws, None)
    assert (view["runner"], view["checking"]) == ("command", True)
    clock.advance(10)
    assert settings.read(ws, None)["runner"] == "command"
    with acting_as(runner):
        assert ws.judge_jobs(answer(ws, job))["succeeded"] == 1


def test_new_defaults_leave_an_answered_job_current(ws, runner, monkeypatch):
    """An upgrade changes the next check without changing the person or the ad."""
    change(ws, provider="claude", model="")
    with monkeypatch.context() as old:
        old.setitem(ai_runs.CHECK_DEFAULTS.models, "claude", "haiku")
        job = add(ws, "Teacher")
        task = take(ws, runner)
        assert task["model"] == "haiku"
        with acting_as(runner):
            value = answer(ws, job)
            value.model = "claude haiku"
            assert ws.judge_jobs(value)["succeeded"] == 1
        report(ws, runner, "ready", job)
        assert settings.read(ws, None)["recheck"] is None
    assert settings.read(ws, None)["recheck"]["jobs"] == 1
    assert not ws.get_job(job)["verdict"]["outdated"]
    assert take(ws, runner)["wait"] == "nothing_waiting"
    add(ws, "Tutor")
    assert take(ws, runner)["model"] == "sonnet"


def test_only_listed_new_jobs_with_another_model_are_offered(ws, clock):
    """The same model, an unknown one and a decision by the owner need no second check."""
    jobs = {}
    for name in ("fits", "hidden", "kept", "aside", "circled", "gone", "older", "same", "unknown"):
        days = 15 if name == "older" else 14
        job = add(ws, name, metadata={"date_posted": clock.stamp(-days * 86400)[:10]})
        jobs[name] = job
        value = answer(ws, job, "no_fit" if name in ("hidden", "kept") else "fits")
        value.model = {"same": "claude sonnet", "unknown": ""}.get(name, "claude haiku")
        assert ws.judge_jobs(value)["succeeded"] == 1
    ws.keep_job(jobs["kept"], True)
    ws.set_triage(jobs["aside"], "dismissed", None)
    ws.set_triage(jobs["circled"], "shortlisted", None)
    ws.db.execute("UPDATE postings SET unlisted_at=last_seen_at WHERE job_id=?", (jobs["gone"],))
    view = change(ws, provider="claude", model="sonnet")
    assert view["recheck"]["jobs"] == 2
    assert not view["recheck"]["later"]
    assert change(ws, provider="claude", effort="high")["recheck"] == view["recheck"]
    ws.set_triage(jobs["fits"], "dismissed", None)
    assert settings.read(ws, None)["recheck"]["jobs"] == 1
    with pytest.raises(DomainError, match="jobs or the model changed"):
        change(ws, recheck=view["recheck"]["version"])
    clock.advance(86400)
    assert settings.read(ws, None)["recheck"] is None


def test_a_model_recheck_waits_for_the_owner_fresh_ads_and_the_daily_limit(ws, runner, clock):
    """The earlier opinion stays until replaced, including while the limit holds the queue."""
    job = add(ws, "Painter")
    value = answer(ws, job, "fits")
    value.model = "claude haiku"
    assert ws.judge_jobs(value)["succeeded"] == 1
    before = ws.get_job(job)["verdict"]
    assert change(ws, provider="claude", effort="high")["recheck"] is None
    offer = change(ws, provider="claude", model="opus", daily_limit=1)["recheck"]
    assert check_wait(ws, runner, "nothing_waiting")["recheck"] == offer
    fresh = add(ws, "Baker")
    assert settings.read(ws, None)["recheck"]["later"]
    accepted = change(ws, recheck=offer["version"])
    assert accepted["recheck"] is None and accepted["waiting"] == 2
    with pytest.raises(DomainError):
        change(ws, recheck=offer["version"])
    assert take(ws, runner)["job"]["id"] == fresh
    judge(ws, fresh)
    report(ws, runner, "ready", fresh)
    assert check_wait(ws, runner, "daily_limit", clock.stamp(86400))["used_today"] == 1
    assert ws.get_job(job)["verdict"] == before
    clock.advance(86400)
    task = take(ws, runner)
    assert task["job"]["id"] == job and task["job"]["recheck"] and task["model"] == "opus"
    assert task["remaining_today"] == 0
    assert ws.get_job(job)["verdict"] == before
    with acting_as(runner):
        value = answer(ws, job)
        value.model = "claude opus"
        assert ws.judge_jobs(value)["succeeded"] == 1
    report(ws, runner, "ready", job)
    assert ws.get_job(job)["verdict"]["verdict"] == "maybe"
    view = settings.read(ws, None)
    assert view["recheck"] is None and view["waiting"] == 0


@pytest.mark.parametrize("rejected", [False, True])
def test_a_model_recheck_without_an_answer_keeps_the_old_one_and_counts(
    ws, runner, clock, rejected
):
    """A refused answer cannot replace a real opinion or use the plan a second time."""
    job = add(ws, "Potter")
    value = answer(ws, job, "fits")
    value.model = "claude haiku"
    assert ws.judge_jobs(value)["succeeded"] == 1
    before = ws.get_job(job)["verdict"]
    offer = change(ws, provider="claude", model="opus")["recheck"]
    change(ws, recheck=offer["version"])
    clock.advance(1)
    task = take(ws, runner)
    assert task["job"]["id"] == job
    assert change(ws, provider="claude", model="sonnet")["recheck"] is None
    fallback = answer(ws, job)
    with acting_as(runner):
        if rejected:
            fallback.items[0].reason = ""
            assert ws.judge_jobs(fallback)["failed"] == 1
        queue.report(
            ws,
            queue.MatchingReport(
                harness="claude",
                state="pending_quota",
                job_id=job,
                handout=task["handout"],
                permission=ws.get_settings("matching")["data"]["allowed"]["id"],
                refusal={
                    "code": "validation",
                    "person_version": task["person_version"],
                    "content_version": 1,
                },
            ),
        )
    assert ws.get_job(job)["verdict"] == before
    view = settings.read(ws, None)
    assert view["used_today"] == 1 and view["recheck"] is None


def test_only_new_work_is_offered_and_counted_on_press(ws, runner):
    """A change of model waits for a press. An edit or a single request already queues one."""
    old, due, asked = [add(ws, name) for name in ("Painter", "Driver", "Baker")]
    for job in (old, due, asked):
        judge(ws, job)
    ws.db.execute("UPDATE job_verdicts SET model='claude opus'")
    assert take(ws, runner)["wait"] == "nothing_waiting"
    offer = settings.read(ws, None)["recheck"]
    assert offer["jobs"] == 3
    settings.ask(ws, None, settings.MatchingAsk(job_id=asked))
    ws.db.execute("UPDATE jobs SET content_version=2 WHERE id=?", (due,))
    with pytest.raises(DomainError, match="jobs or the model changed"):
        change(ws, recheck=offer["version"])
    view = settings.read(ws, None)
    assert view["waiting"] == view["recheck"]["jobs"] == 1
    assert change(ws, recheck=view["recheck"]["version"])["waiting"] == 2


def test_a_handout_is_not_offered_until_it_ends(ws, runner, clock):
    """The earlier model can finish before the next request, but cannot spend it."""
    job = add(ws, "Driver")
    value = answer(ws, job)
    value.model = "claude haiku"
    ws.judge_jobs(value)
    offer = change(ws, provider="claude", model="opus", daily_limit=2)["recheck"]
    change(ws, recheck=offer["version"])
    clock.advance(1)
    assert take(ws, runner)["job"]["id"] == job
    assert change(ws, provider="claude", model="sonnet")["recheck"] is None
    value.model = "claude opus"
    with acting_as(runner):
        assert ws.judge_jobs(value)["succeeded"] == 1
    report(ws, runner, "ready", job)
    change(ws, recheck=settings.read(ws, None)["recheck"]["version"])
    assert take(ws, runner)["model"] == "sonnet"
    assert settings.read(ws, None)["used_today"] == 2


def test_already_due_answers_need_no_offer(ws):
    """The new model gets changed ads as usual, with no second request."""
    job = add(ws, "Builder")
    value = answer(ws, job)
    value.model = "claude haiku"
    ws.judge_jobs(value)
    ws.db.execute("UPDATE jobs SET content_version=2 WHERE id=?", (job,))
    view = change(ws, provider="claude", model="opus")
    assert view["waiting"] == 1 and view["recheck"] is None


def test_a_press_covers_only_these_answers_and_this_model(ws, runner, clock, monkeypatch):
    """Another default needs its own press even if the settings version did not change."""
    job = add(ws, "Farmer")
    value = answer(ws, job)
    value.model = "claude haiku"
    assert ws.judge_jobs(value)["succeeded"] == 1
    offer = change(ws, provider="claude", model="")["recheck"]
    with acting_as(runner), pytest.raises(DomainError) as refused:
        change(ws, recheck=offer["version"])
    assert refused.value.status == 403
    monkeypatch.setitem(ai_runs.CHECK_DEFAULTS.models, "claude", "opus")
    with pytest.raises(DomainError, match="jobs or the model changed"):
        change(ws, recheck=offer["version"])
    current = settings.read(ws, None)["recheck"]
    assert change(ws, recheck=current["version"])["waiting"] == 1
    monkeypatch.setitem(ai_runs.CHECK_DEFAULTS.models, "claude", "sonnet")
    assert check_wait(ws, runner, "nothing_waiting")["recheck"] == offer
    change(ws, recheck=offer["version"])
    clock.advance(1)
    assert ws.judge_jobs(value)["succeeded"] == 1
    assert check_wait(ws, runner, "nothing_waiting")["recheck"] is None


def test_another_model_or_effort_keeps_the_permission_and_the_check(ws, runner):
    """The next job gets them. The person allowed the program and the account, not a model."""
    grant = ws.get_settings("matching")["data"]["allowed"]
    jobs = [add(ws, "First"), add(ws, "Second")]
    assert take(ws, runner)["job"]["id"] == jobs[1]
    view = change(ws, provider="claude", model="opus", effort="high")
    assert (view["state"], view["checking"]) == ("judging", True)
    assert ws.get_settings("matching")["data"]["allowed"] == grant
    with acting_as(runner):
        assert ws.judge_jobs(answer(ws, jobs[1]))["succeeded"] == 1
    task = take(ws, runner)
    assert (task["job"]["id"], task["model"], task["effort"]) == (jobs[0], "opus", "high")
    [check] = settings.read(ws, None)["runs"]
    assert (check.model, check.effort) == ("opus", "high")
    # An empty name is chai's own choice for the checks again.
    change(ws, provider="claude", model="", effort="")
    third = add(ws, "Third")
    task = take(ws, runner)
    assert (task["job"]["id"], task["model"], task["effort"]) == (third, "sonnet", "medium")


def test_a_missing_sign_in_is_no_news_without_a_job(ws, runner):
    """It is checked again only for a job, so the owner is not sent to sign in for nothing."""
    job = add(ws, "Role")
    take(ws, runner)
    report(ws, runner, "pending_login", job)
    check_wait(ws, runner, "pending_login")
    ws.set_triage(job, "shortlisted", None)
    check_wait(ws, runner, "nothing_waiting")


def test_login_is_bound_to_one_grant_without_an_account_name_on_the_wire(ws, runner):
    """A same-program switch during login invalidates both ready and a late mismatch report."""
    add(ws, "Waiting")
    change(ws, provider="claude", allowed=True, account="first@example.org")
    with acting_as(runner):
        check = queue.next_job(ws)
    assert check["account_digest"] and "first@example.org" not in str(check)
    change(ws, provider="claude", allowed=True, account="second@example.org")
    with acting_as(runner):
        stale = queue.next_job(ws, check["permission"])
        assert stale["wait"] == "check_cli" and "job" not in stale
        assert stale["permission"] != check["permission"]
        queue.report(
            ws,
            queue.MatchingReport(
                harness="claude", state="account_changed", permission=check["permission"]
            ),
        )
    assert settings.read(ws, None)["state"] == "judging"
    assert take(ws, runner)["job"]


def test_owner_can_reconfirm_original_login_after_a_mismatch(ws, runner):
    """Account holds survive unrelated edits and clear only with a fresh decision."""
    add(ws, "Role")
    grant = {"provider": "claude", "allowed": True, "account": "reader@example.org"}
    change(ws, **grant)
    with acting_as(runner):
        check = queue.next_job(ws)
        queue.report(
            ws,
            queue.MatchingReport(
                harness="claude", state="account_changed", permission=check["permission"]
            ),
        )
    assert check_wait(ws, runner, "account_changed")["used_today"] == 0
    assert change(ws, daily_limit=9)["state"] == "account_changed"
    change(ws, **grant)
    with acting_as(runner):
        assert queue.next_job(ws, check["permission"])["wait"] == "check_cli"
    assert take(ws, runner)["job"]


@pytest.mark.parametrize("hold", ["model_unavailable", "pending_quota"])
@pytest.mark.parametrize(
    ("before", "shown", "press", "allowed", "ends", "keeps_hold"),
    [
        (None, None, "turn on", None, False, True),
        (None, None, "new yes", None, False, True),
        (None, "A", "turn on", "A", True, True),
        (None, "A", "new yes", "A", True, True),
        (None, "B", "turn on", "B", True, True),
        (None, "B", "new yes", "B", True, True),
        ("A", None, "turn on", "A", False, True),
        ("A", None, "new yes", "A", False, True),
        ("A", "A", "turn on", "A", False, True),
        ("A", "A", "new yes", "A", False, True),
        ("A", "B", "turn on", "A", False, True),
        ("A", "B", "new yes", "B", True, False),
    ],
)
def test_which_workspace_can_check_the_next_job(
    ws, runner, clock, monkeypatch, before, shown, press, allowed, ends, keeps_hold, hold
):
    """Only a new yes to a different known workspace moves the checks and drops a hold."""
    account = "owner@example.org"
    place = before

    def probe(name, *, details):
        """Show the same address, sometimes without a workspace."""
        return detection._empty("signed_in") | {"account": account, "workspace": place}

    def allow(*, agree=True):
        """Turn on checks for the sign-in shown, with or without a new yes."""
        login = ws.ai.read(True, ws.demo)["codex"]
        yes = {"person_version": person_version(ws), "model": "gpt-6.1-terra", "effort": "medium"}
        fields = {"agreed": yes} if agree else {}
        value = settings.MatchingUpdate(
            expected_version=ws.get_settings("matching")["version"],
            enabled=True,
            provider="codex",
            account=account,
            login_version=login["login_version"],
            allowed=True,
            daily_limit=150,
            **fields,
        )
        return settings.update(ws, None, value)

    monkeypatch.setattr(detection, "probe", probe)
    allow()
    career_entry(ws.career, "Teacher", kind="experience", narrative="Taught chemistry")
    untick(ws)
    first = add(ws, "Instructor")
    assert "Taught chemistry" not in take(ws, runner)["background"]
    refused = add(ws, "Tutor")
    task = take(ws, runner)
    assert task["job"]["id"] == refused
    report(ws, runner, hold, refused, harness="codex", model=task["model"])
    assert settings.read(ws, None)["state"] == hold
    old = ws.get_settings("matching")["data"]["allowed"]["id"]

    place = shown
    view = allow(agree=press == "new yes")
    grant = ws.get_settings("matching")["data"]["allowed"]
    assert grant.get("workspace") == allowed
    assert (grant["id"] != old) == ends
    history = ws.get_settings("matching_runtime")["data"]
    assert set(history["pending"]) == (set() if ends else {first})
    assert view["used_today"] == 1
    assert ("codex" in history["reports"]) == keeps_hold
    if keeps_hold:
        assert view["state"] == take(ws, runner)["wait"] == hold
        clock.advance(86400 if hold == "model_unavailable" else 3600)

    job = add(ws, "Math teacher")
    with acting_as(runner):
        challenge = queue.next_job(ws, old if ends else None)
    assert challenge["wait"] == "check_cli" and "job" not in challenge
    permission = challenge["permission"]
    for workspace in (None, "A", "B"):
        matches = challenge["account_digest"] in login_ids(account, workspace, permission)
        assert matches == (allowed is None or workspace == allowed)
    with acting_as(runner):
        handout = queue.next_job(ws, permission)
    assert handout["job"]["id"] == job
    assert ("Taught chemistry" in handout["background"]) == (press == "new yes")

    if before and not shown and press == "new yes":
        # On the next check Codex names no workspace again. The runner cannot confirm A.
        another = add(ws, "Chemistry teacher")
        with acting_as(runner):
            assert queue.next_job(ws)["permission"] == permission
        report(ws, runner, "account_changed", harness="codex")
        check_wait(ws, runner, "account_changed")
        assert allow()["state"] == "judging"
        with acting_as(runner):
            again = queue.next_job(ws, permission)
        assert again["wait"] == "check_cli"
        assert again["account_digest"] in login_ids(account, None, again["permission"])
        with acting_as(runner):
            assert queue.next_job(ws, again["permission"])["job"]["id"] == another


@pytest.mark.parametrize("late", [False, True])
def test_new_account_ignores_the_previous_permission_quota(ws, runner, late):
    """Neither an existing hold nor a stale report can pin another account."""
    job = add(ws, "Care assistant")
    change(ws, provider="claude", account="first@example.org", allowed=True)
    old = ws.get_settings("matching")["data"]["allowed"]["id"]
    take(ws, runner)
    failure = queue.MatchingReport(
        harness="claude", state="pending_quota", job_id=job, permission=old
    )
    if not late:
        with acting_as(runner):
            queue.report(ws, failure)
        assert settings.read(ws, None)["state"] == "pending_quota"
    change(ws, provider="claude", account="next@example.org", allowed=True)
    if late:
        with acting_as(runner):
            queue.report(ws, failure)
    assert settings.read(ws, None)["state"] != "pending_quota"


def test_automatic_verdict_quotes_the_filtered_line(app, ws, runner):
    """The runner can cite what it saw, with the original ad beside it."""
    from chai.cli.match_prompt import build
    from chai.web.responses import MatchingInput

    app.state.career.update_profile(ProfileUpdate(expected_version=1, name="Will Koch"))
    earlier = add(ws, "Earlier job")
    judge(ws, earlier, "fits")
    ws.set_triage(earlier, "dismissed", None, "Too far for Koch, 0170 555 0189")
    ws.preferences.update_preferences(
        "looking_for",
        {"expected_version": 1, "items": [{"text": "Will Koch Nights mail@example.org only"}]},
    )
    job = add(ws, "Nurse", posting="Day shifts only. jobs@example.org")
    task = MatchingInput.model_validate(take(ws, runner))
    prompt = build(task)
    assert "jobs@example.org" in prompt and "Too far" in prompt
    for private in ("Koch", "Will", "0170", "mail@example.org"):
        assert private not in prompt
    assert task.looking_for == ["Nights only"]
    result = answer(ws, job, "no_fit")
    result.items[0].rules_out = [BrokenLine(quote="Day shifts only.", line=1)]
    with acting_as(runner):
        assert ws.judge_jobs(result)["succeeded"] == 1
    assert ws.get_job(job)["verdict"]["against"] == "Nights only"


def untick(ws):
    """The owner takes a line out of the background."""
    with ws.db.transaction() as conn:
        seen = background.view(conn)
        line = next(line["id"] for line in seen["lines"] if line["id"])
        background.take_out(conn, {line})


def hide(ws):
    """The owner hides an entry of Profile."""
    ws.db.execute("UPDATE knowledge SET visibility='hidden'")


def rule_out(ws, line="On-call", version=0):
    """The owner writes the line of I rule out."""
    ws.preferences.update_preferences(
        "ruled_out", {"expected_version": version, "items": [{"text": line}]}
    )


def explain(ws):
    """The owner puts another job aside with a reason."""
    [job] = ws.list_jobs(q="Earlier role")["items"]
    ws.set_triage(job["id"], "dismissed", None, "Too far")


@pytest.mark.parametrize("asked", [False, True])
@pytest.mark.parametrize("change_person", [untick, hide, rule_out, explain])
def test_what_changed_since_the_handout_does_not_leave(ws, runner, clock, change_person, asked):
    """The runner sees it before it sends anything, and the next handout has what is true now."""
    career_entry(ws.career, "Ward nurse", organization="Example Works", narrative="Robotics trial.")
    judge_other = add(ws, "Earlier role")
    ws.judge_jobs(answer(ws, judge_other, "fits"))
    job = add(ws, "Nurse")
    if asked:
        settings.ask(ws, None, settings.MatchingAsk(job_id=job))
    task = take(ws, runner)

    def now_told():
        """What the runner asks before it starts the program."""
        with acting_as(runner):
            return queue.next_job(ws, "0" * 32)["person_version"]

    assert now_told() == task["person_version"]
    clock.advance(1)
    change_person(ws)
    assert now_told() != task["person_version"]
    report(ws, runner, "unsent", job)
    view = settings.read(ws, None)
    assert view["used_today"] == 0
    assert view["asked"] == ([{"job_id": job, "state": "waiting"}] if asked else [])
    again = take(ws, runner)
    assert again["job"]["id"] == job and again["person_version"] == now_told()
    if change_person in (untick, hide):
        assert "Robotics" in task["background"] and "Robotics" not in again["background"]


def test_a_company_with_the_name_of_a_domain_stays_in_what_the_owner_wrote(ws, runner, clock):
    """Without it, "No jobs at Example.org" would rule out nothing. Another name is another wish."""
    rule_out(ws, "No jobs at Example.org")
    earlier = add(ws, "Earlier role")
    judge(ws, earlier, "fits")
    ws.set_triage(earlier, "dismissed", None, "Too close to Example.com")
    job = add(ws, "Nurse")
    task = take(ws, runner)
    assert task["ruled_out"] == ["No jobs at Example.org"]
    assert task["examples"][0]["reason"] == "Too close to Example.com"
    rule_out(ws, "No jobs at Example.net", 1)
    late = answer(ws, job, "no_fit").model_copy(update={"person_version": task["person_version"]})
    with acting_as(runner), pytest.raises(DomainError) as refused:
        ws.judge_jobs(late)
    assert refused.value.code == "person_changed"
    rest(ws, clock)
    assert take(ws, runner)["ruled_out"] == ["No jobs at Example.net"]


@pytest.mark.parametrize(
    "contact",
    [
        "ada@example.org",
        "0341 5550199",
        "https://example.org",
        "www.example.org",
        "example.org/jobs",
        "example.org:8080",
        # The person's own page, as it stands in the profile, and another part of it.
        "ada-fern.example.test",
        "blog.ada-fern.example.test",
    ],
)
def test_a_contact_in_what_the_owner_wrote_does_not_go(ws, runner, contact):
    profile = ProfileUpdate(
        expected_version=1, links=[{"label": "Me", "url": "https://ada-fern.example.test"}]
    )
    ws.career.update_profile(profile)
    rule_out(ws, f"No calls from {contact}")
    earlier = add(ws, "Earlier role")
    judge(ws, earlier, "fits")
    ws.set_triage(earlier, "dismissed", None, f"Not {contact}")
    add(ws, "Nurse")
    task = take(ws, runner)
    assert task["ruled_out"] == ["No calls from"]
    assert task["examples"][0]["reason"] == "Not"


def note(ws):
    """The owner adds a line to Profile, and it goes from then on."""
    [entry] = ws.career.list_entries()["items"]
    highlight(ws.career, entry["id"], "Trained two new colleagues")


@pytest.mark.parametrize(
    ("change_person", "stored"),
    [(untick, False), (hide, False), (rule_out, False), (note, False), (explain, True)],
)
def test_an_answer_is_refused_only_if_what_it_rests_on_changed(
    ws, runner, clock, change_person, stored
):
    """The lines on the search and the background as they went, whatever else the owner did."""
    career_entry(ws.career, "Ward nurse", organization="Example Works", narrative="Robotics trial.")
    judge(ws, add(ws, "Earlier role"), "fits")
    job = add(ws, "Nurse")
    read = take(ws, runner)["person_version"]
    change_person(ws)
    assert person_version(ws) != read
    late = answer(ws, job).model_copy(update={"person_version": read})
    with acting_as(runner):
        if stored:
            assert ws.judge_jobs(late)["succeeded"] == 1
        else:
            with pytest.raises(DomainError) as refused:
                ws.judge_jobs(late)
            assert refused.value.code == "person_changed"
    report(ws, runner, "ready", job)
    assert bool(ws.get_job(job)["verdict"]) is stored
    assert settings.read(ws, None)["used_today"] == 1


def test_who_goes_through_jobs_during_the_checks_loses_none(ws, runner, clock):
    """The first evening: a decision about another job falls into each of ten runs."""
    others = [add(ws, f"Earlier role {n}") for n in range(10)]
    for n, other in enumerate(others):
        judge(ws, other, "no_fit" if n % 3 == 2 else "fits")
    jobs = {add(ws, f"Nurse {n}") for n in range(10)}
    checked = set()
    for n, other in enumerate(others):
        task = take(ws, runner)
        job = task["job"]["id"]
        clock.advance(1)
        match n % 3:
            case 0:
                ws.set_triage(other, "shortlisted", None)
            case 1:
                ws.set_triage(other, "dismissed", None, "Too far")
            case _:
                ws.keep_job(other, True)
        late = answer(ws, job).model_copy(update={"person_version": task["person_version"]})
        with acting_as(runner):
            assert ws.judge_jobs(late)["succeeded"] == 1
        report(ws, runner, "ready", job)
        checked.add(job)
    assert checked == jobs and all(ws.get_job(job)["verdict"] for job in jobs)
    view = settings.read(ws, None)
    assert (view["used_today"], view["waiting"]) == (10, 0)


@pytest.mark.parametrize("decision", ["dismissed", "shortlisted"])
def test_a_decision_about_the_job_itself_stays(ws, runner, decision):
    """The word of the owner wins over an answer that was on its way."""
    job = add(ws, "Nurse")
    task = take(ws, runner)
    ws.set_triage(job, decision, None)
    late = answer(ws, job, "no_fit").model_copy(update={"person_version": task["person_version"]})
    with acting_as(runner):
        [item] = ws.judge_jobs(late)["items"]
    assert item["error"]["code"] == "job_not_new"
    report(ws, runner, "ready", job)
    after = ws.get_job(job)
    assert (after["triage"], after["verdict"]) == (decision, None)
    assert settings.read(ws, None)["used_today"] == 1


def test_the_languages_go_once(ws, runner):
    """In the background, and not among the lines on the search."""
    ws.preferences.update_settings({"expected_version": 0, "spoken_languages": ["en"]})
    add(ws, "Nurse")
    task = take(ws, runner)
    assert task["looking_for"] == ["Nights"]
    assert "Languages: English" in task["background"]


def test_a_pasted_contact_stays_out_of_the_ad_and_an_earlier_title(ws, runner):
    """The copy for the program omits wrapped contacts without changing the saved ad."""
    ws.career.update_profile(
        ProfileUpdate(
            expected_version=1,
            phone="+4915123456789",
            email="lea@example.org",
            location="Fiktiver Straße 12",
        )
    )
    earlier = add(ws, "Earlier job on Fiktiver Straße 12")
    judge(ws, earlier, "fits")
    ws.set_triage(earlier, "dismissed", None, "Too far")
    posting = "Day shifts only. Call +49 151 234\n56789 Work"
    job = add(ws, "Nurse", company="Elm lea@example.org", posting=posting)
    task = take(ws, runner)
    assert task["examples"][0]["title"] == "Earlier job on"
    assert task["job"]["company"] == "Elm"
    assert " ".join(task["job"]["posting"].split()) == "Day shifts only. Call Work"
    assert ws.db.one("SELECT posting FROM jobs WHERE id=?", (job,))["posting"] == posting


def test_only_the_facts_allowed_word_for_word_go_to_a_job_check(ws, runner, clock, client):
    """Old permissions still work, and deleting a line ends its tick even after re-adding it."""
    from chai.cli.match_prompt import build
    from chai.web.responses import MatchingInput

    def write(version, *lines):
        """Edit Facts about me the way the owner does."""
        ws.preferences.update_preferences(
            "facts", {"expected_version": version, "items": [{"text": line} for line in lines]}
        )

    permit = "I need a work permit. mail@example.org"
    pay = "At least EUR 45,000 a year"
    notice = "Three months of notice"
    before = went(person_version(ws))
    write(0, permit, pay, notice)
    assert went(person_version(ws)) == before
    first = add(ws, "First")
    assert take(ws, runner)["looking_for"] == ["Nights"]
    report(ws, runner, "ready", first)
    seen = client.get("/api/v1/career/background").json()
    assert [fact["text"] for fact in seen["facts"]] == ["I need a work permit.", pay, notice]
    assert not any(fact["goes"] for fact in seen["facts"])
    facts = [fact["id"] for fact in seen["facts"][:2]]
    yes = {"person_version": seen["person_version"], "facts": facts}
    with pytest.raises(DomainError, match="Choose only facts"):
        change(ws, agreed=yes | {"facts": ["not-shown"]})
    change(ws, agreed=yes)
    second = add(ws, "Second")
    rest(ws, clock)
    task = MatchingInput.model_validate(take(ws, runner))
    assert task.job.id == second
    assert task.looking_for == ["Nights", "I need a work permit.", pay]
    assert notice not in build(task) and "mail@example.org" not in build(task)
    result = answer(ws, second)
    result.items[0].points[0].facts = [2, 3]
    with acting_as(runner):
        assert ws.judge_jobs(result)["succeeded"] == 1
    assert ws.get_job(second)["verdict"]["rows"][0]["line"] == "I need a work permit."
    report(ws, runner, "ready", second)
    write(1, "Permit changed", notice)
    with pytest.raises(DomainError, match="changed"):
        change(ws, agreed=yes)
    write(2, permit, pay, notice)
    assert went(person_version(ws)) == before
    assert ws.get_job(second)["verdict"]["rows"][0]["line"] == ""
    assert not any(fact["goes"] for fact in client.get("/api/v1/career/background").json()["facts"])
    rest(ws, clock)
    assert take(ws, runner)["looking_for"] == ["Nights"]


def test_a_long_ad_cut_by_the_runner_cannot_fit(ws, runner):
    """Even a complete ad in the database may be incomplete in the request."""
    job = add(ws, "Nurse", posting="Day shifts only. " + "x" * POSTING_CHARS)
    assert not take(ws, runner)["job"]["complete"]
    with acting_as(runner):
        [result] = ws.judge_jobs(answer(ws, job, "fits"))["items"]
    assert result["error"]["code"] == "posting_incomplete"


def test_a_language_quote_cannot_come_from_beyond_the_end_of_the_ad_sent(ws, runner):
    """The check cannot rely on words only in the part chai cut off."""
    job = add(ws, "Nurse", posting="Day shifts only. " + "x" * POSTING_CHARS + " German required.")
    assert "German" not in take(ws, runner)["job"]["posting"]
    item = answered("maybe") | {"job_id": job, "content_version": 1}
    item["ad"] = item["ad"] | {
        "written_in": [{"tag": "en", "quote": "German required."}],
        "languages": [
            {
                "language": "German",
                "tag": "de",
                "choice": 1,
                "need": "required",
                "level": None,
                "quote": "German required.",
            }
        ],
    }
    with acting_as(runner):
        assert (
            ws.judge_jobs(JobJudge(person_version=person_version(ws), items=[item]))["succeeded"]
            == 1
        )
    ad = ws.get_job(job)["verdict"]["ad"]
    assert ad["written_in"] == [] and ad["languages"][0]["quote"] == ""


def test_adding_a_private_fact_needs_no_new_check(ws, runner):
    """The first two version parts stay the same without an explicit tick."""
    job = add(ws, "Earlier")
    judge(ws, job, "fits")
    ws.preferences.update_preferences(
        "facts", {"expected_version": 0, "items": [{"text": "My lowest pay is EUR 45,000."}]}
    )
    verdict = ws.get_job(job)["verdict"]
    assert not verdict["outdated"]
    check_wait(ws, runner, "nothing_waiting")
    add(ws, "Another")
    assert take(ws, runner)["looking_for"] == ["Nights"]


def test_taking_permission_back_does_not_schedule_a_second_check(ws, runner, clock, client):
    """A later grant with no ticks sends no fact and does not repeat an earlier check."""
    ws.preferences.update_preferences(
        "facts", {"expected_version": 0, "items": [{"text": "I need a work permit."}]}
    )
    seen = client.get("/api/v1/career/background").json()
    change(ws, agreed={"person_version": seen["person_version"], "facts": [seen["facts"][0]["id"]]})
    job = add(ws, "Already checked")
    judge(ws, job, "fits")
    change(ws, allowed=False)
    change(ws, allowed=True, provider="claude")
    rest(ws, clock)
    check_wait(ws, runner, "nothing_waiting")
    fresh = add(ws, "Never checked")
    sent = take(ws, runner)
    assert sent["job"]["id"] == fresh and sent["looking_for"] == ["Nights"]
    ws.preferences.update_preferences(
        "looking_for", {"expected_version": 1, "items": [{"text": "Days"}]}
    )
    rest(ws, clock)
    assert take(ws, runner)["job"]["id"] == job


def test_a_wanted_role_in_the_posting_counts_but_the_company_does_not(ws, runner):
    """The runner can find related work behind an unexpected title."""
    look_for(ws, "Roles: Glassblower")
    wanted = add(ws, "Craft worker", posting="Glassblower")
    add(ws, "Clerk", company="Glassblower")
    assert take(ws, runner)["job"]["id"] == wanted


def test_only_visible_background_words_can_order_jobs_without_a_role(ws, runner):
    """Hidden entries, hidden highlights and lines taken out cannot influence a check."""
    career_entry(ws.career, "Potter", visibility="hidden")
    career_entry(ws.career, "Tailor", kind="award")
    entry = career_entry(ws.career, "Maker", narrative="Carpenter", skills=["Weaving"])
    highlight(ws.career, entry, "Tailor", visibility="hidden")
    ws.set_settings("background", {"taken_out": [entry]})
    for title in ("Potter", "Tailor", "Carpenter", "Weaving", "Clerk"):
        add(ws, title)
    assert take(ws, runner)["job"]["title"] == "Weaving"
    career_entry(ws.career, "Clerk")
    assert take(ws, runner)["job"]["title"] == "Clerk"
    assert take(ws, runner)["job"]["title"] == "Potter"


def test_only_a_ready_runner_searches_and_a_new_ad_joins_the_order(ws, runner, monkeypatch):
    """Dashboard reads, permission checks and a draining pool need no fresh search."""
    calls = []
    rank = order.ranked

    def counted(*args):
        """Count local searches without changing which jobs are returned."""
        calls.append(True)
        return rank(*args)

    monkeypatch.setattr(order, "ranked", counted)
    look_for(ws, "Roles: Welder")
    for title in ("Driver", "Nurse", "Baker"):
        add(ws, title)
    with acting_as(runner):
        assert queue.next_job(ws)["wait"] == "check_cli"
    settings.read(ws, None)
    assert not calls
    assert take(ws, runner)["job"]["title"] == "Driver"
    assert take(ws, runner)["job"]["title"] == "Nurse"
    assert len(calls) == 1
    add(ws, "Welder")
    assert take(ws, runner)["job"]["title"] == "Welder"
    assert len(calls) == 2


def test_each_search_counts_only_its_first_500_eligible_hits(ws):
    """Ineligible hits cannot spend a place, and the rest keep their arrival order."""
    look_for(ws, "Roles: Mechanic")
    with ws.db.transaction() as conn:
        conn.executemany(
            "INSERT INTO jobs(id,title,company,posting,created_at,updated_at) "
            "VALUES(?,?,'Example',?,'2026-12-20','2026-12-20')",
            [(str(i), "Mechanic", "Shop") for i in range(501)]
            + [("other", "Baker", "Shop"), ("text", "Shop", "Mechanic")],
        )
        ids = [row[0] for row in conn.execute("SELECT rowid FROM jobs ORDER BY rowid")]
        searches = order.queries(conn)
        assert order.ranked(conn, set(ids[1:]), searches) == ids[1:]
        assert order.ranked(conn, set(ids[2:]), searches) == [*ids[2:-2], ids[-1], ids[-2]]


def test_contacts_in_roles_and_saved_titles_leave_no_search_words(ws):
    """Use current profile contacts even for suggestions saved earlier."""
    look_for(ws, "Roles: Baker, bakery@example.org, +1 202 555 0142, https://example.org/flour")
    near(ws, "Cook", "Ari Fiction", "A: kitchen@example.org")
    ws.career.update_profile(
        ProfileUpdate(expected_version=ws.career.get_profile()["version"], name="Ari Fiction")
    )
    with ws.db.connect() as conn:
        assert order.queries(conn) == ('"baker"', "", '"cook"')


def test_no_job_goes_out_until_the_helper_has_ended_its_child(ws, runner, clock, monkeypatch):
    """The owner paused and went on at once. Agents of the child still read what they ended."""
    helper = token_actor(HELPER, "chai", "agent", "matching")
    ws.db.execute("UPDATE api_tokens SET id=? WHERE id=?", (HELPER, runner.id))
    child = SimpleNamespace(
        process=True, asked=int, retry=int, running={}, state="starting", cancelled=0
    )
    monkeypatch.setattr(ws, "helper", child)
    for number in range(3):
        add(ws, f"Depot {number}")
    assert "job" in take(ws, helper)
    ws.discovery.set_automation(True)
    ws.discovery.set_automation(False)
    assert take(ws, helper)["wait"] == "check_cli"
    assert settings.read(ws, None)["used_today"] == 1
    child.cancelled = settings.helper_task(ws)[0]  # as the helper does when it starts another
    assert "job" in take(ws, helper)


def test_an_automatic_turn_is_not_told_of_a_check_the_owner_asks_for(ws, runner, clock):
    """An earlier try of the same job had one."""
    job_id = add(ws, "Depot")
    assert take(ws, runner)["job"]["id"] == job_id
    report(ws, runner, "ready", job_id)
    clock.advance(60)
    settings.ask(ws, None, settings.MatchingAsk(job_id=job_id))
    assert take(ws, runner)["job"]["id"] == job_id
    assert ws.get_settings("matching_runtime")["data"]["turns"] == {}


def test_each_agent_that_finds_another_account_gives_its_job_back(ws, runner, clock):
    """Nobody read the jobs. Only the first report ends the permission."""
    for number in range(3):
        add(ws, f"Depot {number}")
    jobs = [take(ws, runner)["job"]["id"] for _ in range(3)]
    assert settings.read(ws, None)["used_today"] == 3
    for job_id in jobs:
        report(ws, runner, "account_changed", job_id)
        version = ws.get_settings("matching")["version"]
        if job_id == jobs[0]:
            first = version
    assert version == first
    view = settings.read(ws, None)
    assert (view["state"], view["used_today"]) == ("account_changed", 0)
