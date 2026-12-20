"""The group of a new job and why: one answer for lists, counts, filters and each job."""

import pytest

from chai.actors import OWNER, acting_as
from chai.career.preferences import PreferencesService
from chai.common import encode
from chai.jobs import reads
from chai.jobs.groups import waiting_jobs
from chai.jobs.judging.person import still_so
from chai.store import events
from chai.store.operations import SET_SETTING
from jobs.test_verdicts import LOOKING_FOR, RULED_OUT, add_job, describe, item, judge

NOW = "2026-12-24T23:59:59.000000+00:00"
KEPT = "2026-12-20T08:00:00.000000+00:00"
RELEVANT, HIDDEN, UNCHECKED = "relevant", "hidden", "unchecked"
# Each job with its verdict, the day of its ad, and the group and reason it must have.
EXPECTED = {
    "fits": ("fits", "2026-12-20", (RELEVANT, "fits", None)),
    "maybe": ("maybe", "2026-12-20", (RELEVANT, "maybe", None)),
    "old and fits": ("fits", "2026-11-01", (RELEVANT, "fits", None)),
    "kept": ("no_fit", "2026-12-20", (RELEVANT, "kept", KEPT)),
    "hidden": ("no_fit", "2026-12-20", (HIDDEN, "no_fit", None)),
    "hidden and gone": ("no_fit", "2026-12-20", (HIDDEN, "no_fit", None)),
    "14 days old": (None, "2026-12-10", (UNCHECKED, "waiting", None)),
    "15 days old": (None, "2026-12-09", (UNCHECKED, "old", None)),
    "gone": (None, "2026-12-20", (UNCHECKED, "waiting", None)),
    "circled": ("fits", "2026-12-20", None),
    "put aside": ("no_fit", "2026-12-20", None),
}


@pytest.fixture
def jobs(workspace, monkeypatch):
    """The jobs of ``EXPECTED`` by name, read on 24 December."""
    monkeypatch.setattr(reads, "now", lambda: NOW)
    with acting_as(OWNER):
        for section, lines in (("looking_for", LOOKING_FOR), ("ruled_out", RULED_OUT)):
            describe(PreferencesService(workspace), section, 0, lines)
    jobs = {
        name: add_job(
            workspace,
            name,
            company=f"{name} GmbH",
            url=f"https://example.org/{name.replace(' ', '-')}",
            metadata={"date_posted": day},
        )
        for name, (_, day, _) in EXPECTED.items()
    }
    judge(workspace, *(item(jobs[name], is_) for name, (is_, *_) in EXPECTED.items() if is_))
    with acting_as(OWNER):
        workspace.keep_job(jobs["kept"]["id"], True)
        workspace.set_triage(jobs["circled"]["id"], "shortlisted", None)
        workspace.set_triage(jobs["put aside"]["id"], "dismissed", None)
    workspace.db.execute("UPDATE job_verdicts SET kept_at=? WHERE kept_at IS NOT NULL", (KEPT,))
    workspace.db.execute(
        "UPDATE postings SET unlisted_at=last_seen_at WHERE job_id IN (?,?)",
        (jobs["gone"]["id"], jobs["hidden and gone"]["id"]),
    )
    return {name: job["id"] for name, job in jobs.items()}


def test_each_new_job_says_its_group_and_why(workspace, jobs):
    """A row, the job in full, the answer to a change and a job found by its address say the same."""
    rows = {row["id"]: row["group"] for row in workspace.list_jobs()["items"]}
    for name, (_, _, expected) in EXPECTED.items():
        group = expected and dict(zip(("name", "why", "kept_at"), expected, strict=True))
        assert rows[jobs[name]] == group, name
        job = workspace.get_job(jobs[name])
        assert job["group"] == group, name
        assert workspace.job_summary(jobs[name])["group"] == group, name
        [found] = workspace.list_jobs(url=job["url"])["items"]
        assert found["group"] == group, name


def test_the_counts_and_the_filter_follow_the_groups(workspace, jobs):
    """The groups add up to the new jobs. A job no longer listed is in its group as well."""
    page = workspace.list_jobs(triage="new", include_counts=True)
    counts, rows = page["counts"], page["items"]
    names = (RELEVANT, HIDDEN, UNCHECKED)
    assert sum(counts["verdicts"][name] for name in names) == counts["new"] == len(rows) == 9
    for name in names:
        listed = {row["id"] for row in workspace.list_jobs(verdict=name)["items"]}
        assert listed == {row["id"] for row in rows if row["group"]["name"] == name}
        assert len(listed) == counts["verdicts"][name]
    gone = {row["id"] for row in workspace.list_jobs(verdict="unlisted")["items"]}
    assert gone == {jobs["gone"], jobs["hidden and gone"]}


def test_rows_and_counts_use_the_same_day_across_midnight(workspace, jobs, monkeypatch):
    """The ad at the cutoff must not age out between reading it and counting it."""
    before = [NOW]
    monkeypatch.setattr(reads, "now", lambda: before.pop() if before else "2026-12-25T00:00:00Z")
    page = workspace.list_jobs(q="14 days old", include_counts=True)
    assert [row["id"] for row in page["items"]] == [jobs["14 days old"]]
    assert page["items"][0]["group"]["why"] == "waiting"
    assert page["counts"]["verdicts"]["unchecked_old"] == 0


def test_a_job_called_old_is_one_that_no_ai_checks_by_itself(workspace, jobs):
    """Both read the same day of the ad."""
    counts = workspace.list_jobs(include_counts=True, limit=1)["counts"]["verdicts"]
    assert counts["unchecked"] == 3
    assert counts["unchecked_old"] == counts["unchecked_unlisted_fresh"] == 1
    with workspace.db.connect() as conn:
        assert [job["id"] for job in waiting_jobs(conn, NOW[:10])] == [jobs["14 days old"]]


# Each job with the day of its ad, newest first. They are found in this order. "Köchin" is close
# to the first line, "Bäckerei" and "Buchhalterin" are what the names page wrote behind it and a
# second line of the person.
TITLED = {
    "Accountant": "2026-12-23",
    "Köchin": "2026-12-22",
    "Busfahrer": "2026-12-21",
    "Leitung Bäckerei": "2026-12-20",
    "Pflegehelfer": "2026-12-19",
    "Buchhalterin (m/w/d)": "2026-12-18",
    "Koch": "2026-11-01",
}
CLOSE = ["Köchin", "Leitung Bäckerei", "Buchhalterin (m/w/d)", "Koch"]
TITLES = ["Roles: Koch;\nBäcker", "Only by day", "Roles: Buchhalter"]
NEAR = ["Köchin", "Leitung Bäckerei", "Buchhalterin"]


@pytest.fixture
def titled(workspace):
    """The jobs of ``TITLED``, unchecked, with the job titles a person looks for and those that
    the agent named for them."""
    workspace.db.execute(SET_SETTING, ("search_proposal", encode({"near_titles": NEAR}), NOW))
    with acting_as(OWNER):
        describe(PreferencesService(workspace), "looking_for", 0, TITLES)
    return {
        title: add_job(workspace, title, company=f"{title} AG", metadata={"date_posted": day})
        for title, day in TITLED.items()
    }


def titles_of(workspace, **query):
    """The titles of a list in its order."""
    return [row["title"] for row in workspace.list_jobs(**query)["items"]]


def test_close_titles_stand_first_and_the_last_found_first_among_them(workspace, titled):
    """An old ad with such a title too: the order says nothing about what the AI checks."""
    found = list(reversed(TITLED))
    others = [title for title in found if title not in CLOSE]
    assert titles_of(workspace, sort="best") == CLOSE[::-1] + others
    assert titles_of(workspace, sort="best", verdict="unchecked") == CLOSE[::-1] + others
    assert titles_of(workspace, sort="best", q="Buchhalterin") == ["Buchhalterin (m/w/d)"]
    assert titles_of(workspace, sort="found") == found
    # The day of the ad is another order.
    assert titles_of(workspace) == titles_of(workspace, sort="newest") == list(TITLED)


def test_the_pages_of_close_titles_have_each_job_once(workspace):
    """Also where the title, the day and the hour of many jobs are the same."""
    with acting_as(OWNER):
        describe(PreferencesService(workspace), "looking_for", 0, TITLES)
    for number in range(12):
        add_job(workspace, "Koch" if number % 3 else "Busfahrer", company=f"Firma {number}")
    workspace.db.execute("UPDATE jobs SET created_at=?", (NOW,))
    whole = [row["id"] for row in workspace.list_jobs(sort="best")["items"]]
    pages = [
        row["id"]
        for offset in range(0, 15, 5)
        for row in workspace.list_jobs(sort="best", limit=5, offset=offset)["items"]
    ]
    assert pages == whole and len(set(whole)) == 12


def test_the_count_of_close_titles_is_that_of_the_unchecked_jobs(workspace, titled):
    """It follows the filters of the list; a checked, circled or put aside job is not in it."""

    def close(**query):
        """The count beside the unchecked jobs of a list."""
        counts = workspace.list_jobs(include_counts=True, limit=1, **query)["counts"]
        return counts["close"], counts["verdicts"]["unchecked"]

    assert close() == close(sort="best") == close(verdict="hidden") == (4, 7)
    assert close(company="Koch AG") == (1, 1)
    assert close(company="Busfahrer AG") == (0, 1)
    assert close(company="Nobody AG") == (0, 0)
    checked = [item(titled[title], "maybe") for title in ("Koch", "Busfahrer")]
    judge(workspace, *checked)
    with acting_as(OWNER):
        workspace.set_triage(titled["Köchin"]["id"], "shortlisted", None)
        workspace.set_triage(titled["Leitung Bäckerei"]["id"], "dismissed", None)
    assert close() == (1, 3)


@pytest.mark.parametrize(
    ("line", "count"),
    [("Work outdoors", None), ("Roles: ,", None), ("Roles: Lighthouse keeper", 0)],
)
def test_without_a_close_title_the_last_found_stands_first(workspace, titled, line, count):
    """No job title to go by has no number, which is not the same as no such job."""
    workspace.db.execute("DELETE FROM settings WHERE key='search_proposal'")
    with acting_as(OWNER):
        describe(PreferencesService(workspace), "looking_for", 1, [line])
    page = workspace.list_jobs(sort="best", include_counts=True)
    assert [row["title"] for row in page["items"]] == list(reversed(TITLED))
    assert page["counts"]["close"] == count


def test_an_old_or_unlisted_failure_counts_only_once(workspace, jobs):
    """The failed checks do not also count as too old or as fresh unlisted ads."""
    failed = [jobs["15 days old"], jobs["gone"]]
    with acting_as(OWNER), workspace.db.transaction() as conn:
        for job in failed:
            events.record(
                conn,
                "job_check_refused",
                job_id=job,
                payload={
                    "refusal": "validation",
                    "content_version": 1,
                    "background": still_so(conn),
                },
            )
    page = workspace.list_jobs(verdict="unchecked", include_counts=True)
    counts = page["counts"]["verdicts"]
    assert counts["unchecked"] == 3
    assert counts["unchecked_failed"] == 2
    assert counts["unchecked_old"] == counts["unchecked_unlisted_fresh"] == 0
    assert [row["id"] for row in page["items"] if row["group"]["why"] == "waiting"] == [
        jobs["14 days old"]
    ]
