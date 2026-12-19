"""Ingest signals, duplicate jobs and who put them aside."""

import pytest

from chai.actors import OWNER, acting_as, token_actor
from chai.jobs.discovery import SourceCreate
from chai.workspace import Workspace
from discovery_fixtures import patch_discovery

AGENT = token_actor("agent-token", "Synthetic agent", "agent")

ENGLISH = (
    "You will build data pipelines in Python and work with a small team of analysts. "
    "We are looking for three years of experience and fluent English. We offer a yearly "
    "learning budget and flexible hours in our Zurich office. Your days start with a short "
    "planning meeting, then you design, test and run the jobs that load measurement data "
    "into our warehouse, review the changes of your colleagues and help the analysts who "
    "depend on clean, documented tables every week."
)


@pytest.fixture
def services(tmp_path):
    return Workspace(tmp_path / "signals.sqlite")


def job(workspace, title, posting, number, **extra):
    return workspace.ingest_job(
        {
            "title": title,
            "company": extra.pop("company", f"Example {number}"),
            "location": "Zurich, Switzerland",
            "url": f"https://example.test/jobs/{number}",
            "posting": posting,
            **extra,
        }
    )


def test_a_likely_duplicate_is_flagged_against_the_earlier_job_and_never_merged(services):
    workspace = services
    first = job(workspace, "Data Engineer", ENGLISH, 1, company="Northstar Labs")
    copy = job(workspace, "Data Engineer", ENGLISH, 2, company="Northstar Labs AG")
    other = job(workspace, "Gardener", "Plant trees in the park every morning.", 3)
    assert first["signals"]["duplicate"] is None
    duplicate = copy["signals"]["duplicate"]
    assert duplicate["job_id"] == first["id"] and duplicate["confidence"] >= 0.85
    assert duplicate["tier"] == "high" and other["signals"]["duplicate"] is None
    assert workspace.db.one("SELECT count(*) n FROM jobs")["n"] == 3
    assert [item["id"] for item in workspace.list_jobs(signal="likely_duplicate")["items"]] == [
        copy["id"]
    ]
    # "Different": the flag goes and stays gone when signals are computed again.
    cleared = workspace.mark_distinct(copy["id"], first["id"])
    assert cleared["signals"]["duplicate"] is None
    workspace.db.execute("UPDATE job_signals SET format=0,duplicate_checked=0")
    assert workspace.signals.backfill() == {"text": 3, "duplicates": 3}
    assert workspace.get_job(copy["id"])["signals"]["duplicate"] is None
    assert (
        workspace.db.one("SELECT count(*) n FROM events WHERE kind='duplicate_cleared'")["n"] == 1
    )
    # Merging the earlier job into another keeps flags pointing at the kept record.
    third = job(workspace, "Data Engineer", ENGLISH, 4, company="Northstar Labs")
    assert third["signals"]["duplicate"]["job_id"] == first["id"]
    merged_into = workspace.merge_jobs(
        first["id"], other["id"], workspace.get_job(first["id"])["version"], other["version"]
    )
    assert workspace.get_job(third["id"])["signals"]["duplicate"]["job_id"] == merged_into["id"]


def test_triage_reasons_and_who_dismissed(services):
    workspace = services
    first, second, third = (job(workspace, "Engineer", ENGLISH + str(n), n) for n in (1, 2, 3))
    with acting_as(AGENT):
        result = workspace.bulk_jobs(
            {
                "action": "dismissed",
                "reason": "Junior role; the policy targets senior roles.",
                "items": [{"id": first["id"], "expected_version": first["version"]}],
            }
        )
    assert result["succeeded"] == 1
    dismissal = workspace.get_job(first["id"])["dismissal"]
    assert dismissal["category"] == "agent" and dismissal["reason"].startswith("Junior")
    with acting_as(OWNER):
        owner = workspace.set_triage(second["id"], "dismissed", second["version"], "Too far.")
    assert owner["dismissal"]["category"] == "owner" and owner["dismissal"]["reason"] == "Too far."
    counts = workspace.list_jobs(include_counts=True)["counts"]
    assert counts["dismissed"] == 2 and counts["new"] == 1
    assert counts["dismissed_by"] == {"agent": 1, "owner": 1, "system": 0, "unknown": 0}
    # A dismissal without an author belongs under unknown.
    with workspace.db.transaction() as connection:
        connection.execute("UPDATE jobs SET dismissed_by=NULL WHERE id=?", (second["id"],))
    assert workspace.get_job(second["id"])["dismissal"]["category"] == "unknown"
    unknown = workspace.list_jobs(dismissed_by="unknown", include_counts=True)
    assert [job["id"] for job in unknown["items"]] == [second["id"]]
    assert unknown["counts"]["dismissed_by"]["unknown"] == 1
    with pytest.raises(Exception, match="reason"):
        workspace.set_triage(third["id"], "shortlisted", third["version"], "Nice")


def test_a_board_that_stops_listing_a_posting_marks_it_and_dismisses_nothing(
    collection, monkeypatch
):
    workspace, service = collection
    source = service.create_source(
        SourceCreate(name="Example board", kind="greenhouse", config={"board": "example"})
    )
    listed = {"value": ["1", "2", "3"]}

    def collect(snapshot):
        snapshot["listed_keys"] = {f"greenhouse:example:{number}" for number in listed["value"]}
        for number in listed["value"]:
            snapshot["on_item"](
                {
                    "title": f"Engineer {number}",
                    "company": "Example",
                    "url": f"https://boards.greenhouse.io/example/jobs/{number}",
                    "source_key": f"greenhouse:example:{number}",
                    "posting": ENGLISH,
                    "metadata": {"ats": "greenhouse", "board": "example", "external_id": number},
                }
            )
        snapshot["streamed"] = True
        snapshot["on_checkpoint"]({"complete": True, "pending_details": 0})
        return []

    patch_discovery(monkeypatch, "fetch_postings", collect)

    def run():
        service.queue_collection(source["id"])
        task = service.claim_task("worker", "collect")
        service.run_task(task, "worker")
        return service.get_task(task["id"])

    assert run()["state"] == "succeeded"
    jobs = {item["title"]: item for item in workspace.list_jobs()["items"]}
    assert not any(item["signals"]["no_longer_listed"] for item in jobs.values())
    workspace.set_triage(jobs["Engineer 3"]["id"], "shortlisted", jobs["Engineer 3"]["version"])
    listed["value"] = ["1"]
    second = run()
    assert second["state"] == "succeeded" and second["result"]["unlisted"] == 2
    after = {item["title"]: item for item in workspace.list_jobs()["items"]}
    assert after["Engineer 2"]["signals"]["no_longer_listed"]
    # A label only: the job stays New.
    assert after["Engineer 2"]["triage"] == "new"
    assert (
        after["Engineer 3"]["triage"] == "shortlisted"
        and after["Engineer 3"]["signals"]["no_longer_listed"]
    )
    assert not after["Engineer 1"]["signals"]["no_longer_listed"]
    # Listed again: the observation is listed again.
    listed["value"] = ["1", "3"]
    run()
    assert not workspace.get_job(after["Engineer 3"]["id"])["signals"]["no_longer_listed"]
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 1
