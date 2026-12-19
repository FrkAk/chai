"""Who wrote a job's metadata: a provider (a collector, or a URL import read in full) or a
caller, whose fields are only claims. Set where the service writes metadata, never from
input."""

import json

import httpx
import pytest

from chai.jobs.discovery import SourceCreate
from chai.models import JobInput
from chai.store.operations import restore_database
from chai.store.snapshots import export_records
from chai.web.interfaces.core import jobs_create
from discovery_fixtures import mock_http, open_gate, patch_discovery

BOARD = "https://boards.greenhouse.io/example/jobs"
URL = "https://careers.example.test/jobs/7"
POSTING = (
    "Wir suchen eine Pflegefachkraft (m/w/d) für unsere Station. Du betreust Patientinnen "
    "und Patienten, dokumentierst die Pflege und arbeitest eng mit dem Team zusammen."
)


def origin(workspace, job_id):
    """Read the stored origin, which job responses omit."""
    return workspace.db.one("SELECT metadata_origin FROM jobs WHERE id=?", (job_id,))[
        "metadata_origin"
    ]


def read_giving(metadata):
    """A read of any job URL that finds the posting with ``metadata``."""

    async def read(url, discovery):
        """Return the synthetic posting without contacting the site."""
        return {"title": "Pflegefachkraft (m/w/d)", "posting": POSTING, "metadata": metadata}

    return read


def test_a_collector_writes_a_providers_metadata_until_a_caller_edits_it(collection, monkeypatch):
    """A collector refresh respects a metadata edit, including the origin of that edit."""
    workspace, service = collection
    source = service.create_source(
        SourceCreate(name="Example board", kind="greenhouse", config={"board": "example"})
    )
    board = {"workplace_type": "hybrid"}

    def collect(snapshot):
        """Stream two jobs with the board's current workplace type."""
        for number in ("1", "2"):
            snapshot["on_item"](
                {
                    "title": f"Pflegefachkraft {number}",
                    "company": "Example Klinik",
                    "url": f"{BOARD}/{number}",
                    "source_key": f"greenhouse:example:{number}",
                    "posting": POSTING,
                    "metadata": {"ats": "greenhouse", **board},
                }
            )
        snapshot["streamed"] = True
        snapshot["on_checkpoint"]({"complete": True, "pending_details": 0})
        return []

    patch_discovery(monkeypatch, "fetch_postings", collect)

    def run():
        """Run the board collection to completion."""
        service.queue_collection(source["id"])
        task = service.claim_task("worker", "collect")
        service.run_task(task, "worker")
        return service.get_task(task["id"])["state"]

    claimed = workspace.ingest_job(
        {"url": f"{BOARD}/2", "posting": POSTING, "metadata": {"workplace_type": "remote"}}
    )
    assert origin(workspace, claimed["id"]) == "caller"
    assert run() == "succeeded"
    # A collected job is the provider's, and so is a caller's job the collector writes again.
    jobs = {job["title"]: job["id"] for job in workspace.list_jobs()["items"]}
    assert {title: origin(workspace, job_id) for title, job_id in jobs.items()} == {
        "Pflegefachkraft 1": "provider",
        "Pflegefachkraft 2": "provider",
    }
    # An edit of the metadata is the caller's, and the collector no longer replaces it.
    collected = workspace.get_job(jobs["Pflegefachkraft 1"])
    workspace.update_job(
        collected["id"],
        {
            "expected_version": collected["version"],
            "metadata": {**collected["metadata"], "workplace_type": "remote"},
        },
    )
    assert origin(workspace, collected["id"]) == "caller"
    board["workplace_type"] = "onsite"
    assert run() == "succeeded"
    assert origin(workspace, collected["id"]) == "caller"
    assert workspace.get_job(collected["id"])["metadata"]["workplace_type"] == "remote"
    assert origin(workspace, jobs["Pflegefachkraft 2"]) == "provider"
    # An edit that leaves the metadata as it is changes nothing.
    other = workspace.get_job(jobs["Pflegefachkraft 2"])
    workspace.update_job(
        other["id"], {"expected_version": other["version"], "metadata": other["metadata"]}
    )
    assert origin(workspace, other["id"]) == "provider"


@pytest.mark.parametrize(
    ("claimed_by", "expected"),
    [
        ("metadata", "caller"),
        ("own_url", "caller"),
        ("alias_first", "provider"),
        ("alias_last", "provider"),
    ],
)
async def test_a_company_board_never_carries_over_unrelated_metadata(
    collection, monkeypatch, claimed_by, expected
):
    """A job may have both a board key and metadata from an unrelated URL import."""
    workspace, service = collection
    open_gate(service, "recruitee")
    offer = {
        "id": 1,
        "title": "Pflegefachkraft (m/w/d)",
        "careers_url": "https://example.recruitee.com/o/pflegefachkraft",
        "location": "Berlin, Germany",
        "description": f"<p>{POSTING}</p>",
        "requirements": "",
        "remote": False,
        "published_at": "2026-10-27 12:11:34 UTC",
    }
    mock_http(monkeypatch, lambda request: httpx.Response(200, json={"offers": [offer]}))
    claims = {
        "workplace_type": "remote",
        "job_type": "fulltime",
        "salary": {"min": 90000, "currency": "EUR", "interval": "yearly"},
    }
    if claimed_by == "metadata":
        claimed = workspace.ingest_job(
            {
                "url": offer["careers_url"],
                "source_key": "recruitee:example:1",
                "posting": POSTING,
                "metadata": {"ats": "recruitee", "board": "example", "external_id": "1", **claims},
            }
        )
    elif claimed_by == "own_url":
        monkeypatch.setattr("chai.jobs.fetching.read_posting", read_giving(claims))
        claimed = await jobs_create(workspace, JobInput(url=URL, source_key="recruitee:example:1"))
    else:
        monkeypatch.setattr(
            "chai.jobs.fetching.read_posting",
            read_giving({"extraction": "jobposting-jsonld", "job_type": "FULL_TIME"}),
        )
        alias = JobInput(url=URL, source_key="recruitee:example:1", posting=POSTING)
        imported = JobInput(url=URL)
        first, last = (alias, imported) if claimed_by == "alias_first" else (imported, alias)
        claimed = await jobs_create(workspace, first)
        assert (await jobs_create(workspace, last))["id"] == claimed["id"]
    assert origin(workspace, claimed["id"]) == expected
    source = service.create_source(
        SourceCreate(name="Example", kind="recruitee", config={"board": "example"})
    )
    service.queue_collection(source["id"])
    task = service.claim_task("worker", "collect")
    service.run_task(task, "worker")
    assert service.get_task(task["id"])["state"] == "succeeded"
    metadata = workspace.get_job(claimed["id"])["metadata"]
    assert metadata["ats"] == "recruitee" and metadata["is_remote"] is False
    assert metadata["job_type"] is None and metadata["salary"] is None
    assert "workplace_type" not in metadata and "extraction" not in metadata
    assert origin(workspace, claimed["id"]) == "provider"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"url": URL}, "provider"),
        ({"url": URL, "posting": "", "metadata": {}, "source_key": "", "raw": {}}, "provider"),
        ({"url": URL, "metadata": {"is_remote": True}}, "caller"),
        ({"url": URL, "source_key": "recruitee:example:1"}, "caller"),
        ({"url": URL, "source_id": "a source"}, "caller"),
        ({"url": URL, "raw": {"id": 7}}, "caller"),
        ({"url": URL, "posting": POSTING}, "caller"),
        (
            {
                "title": "Elektroniker (m/w/d)",
                "posting": POSTING,
                "metadata": {"source": "lever", "workplace_type": "remote"},
            },
            "caller",
        ),
    ],
)
@pytest.mark.parametrize("over", ["client", "mcp"])
def test_a_created_job_is_the_providers_only_when_the_caller_sent_just_its_url(
    app, request, monkeypatch, body, expected, over
):
    """A created job's metadata is the provider's only when the caller sent its URL without a
    posting, metadata, source key, source or raw record. An agent's URL is not opened."""
    if "source_id" in body:
        # A posting refers to its source, which must exist.
        source = app.state.workspace.discovery.create_source(
            SourceCreate(name="Example board", kind="greenhouse", config={"board": "example"})
        )
        body = {**body, "source_id": source["id"]}
    monkeypatch.setattr(
        "chai.jobs.fetching.read_posting",
        read_giving({"extraction": "lever-api", "source": "lever", "workplace_type": "hybrid"}),
    )
    if over == "mcp":
        expected = "caller"
    if over == "client":
        response = request.getfixturevalue("client").post("/api/v1/jobs", json=body)
        assert response.status_code == 200, response.text
        job = response.json()
    else:
        job, error = request.getfixturevalue("mcp").call("jobs_create", body)
        assert error is None, error
    assert origin(app.state.workspace, job["id"]) == expected
    assert "metadata_origin" not in job


def test_a_backup_and_the_export_keep_who_wrote_the_metadata(workspace, tmp_path):
    """A restore and a JSON export retain both kinds of origin."""
    collected = workspace.ingest_job(
        {"url": URL, "posting": POSTING, "metadata": {"source": "lever"}},
        metadata_origin="provider",
    )
    entered = workspace.ingest_job({"title": "Elektroniker (m/w/d)", "posting": POSTING})
    workspace.db.backup(tmp_path / "backup.sqlite")
    workspace.update_job(
        collected["id"], {"expected_version": collected["version"], "metadata": {"note": "x"}}
    )
    assert origin(workspace, collected["id"]) == "caller"
    restore_database(workspace, tmp_path / "backup.sqlite")
    assert origin(workspace, collected["id"]) == "provider"
    assert origin(workspace, entered["id"]) == "caller"
    records = json.loads("".join(export_records(workspace.db)))
    assert {job["id"]: job["metadata_origin"] for job in records["jobs"]} == {
        collected["id"]: "provider",
        entered["id"]: "caller",
    }
