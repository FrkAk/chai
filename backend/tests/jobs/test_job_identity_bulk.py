"""Read-only identity lookup, duplicate candidates and bulk application changes."""

import threading

import pytest
from pydantic import ValidationError

from chai.errors import DomainError
from chai.workspace import Workspace

BODY = " ".join(
    f"Design reliable Python services and review practical API change number {index}."
    for index in range(30)
)


def ingest(workspace, url, title="Backend Engineer", company="Example Labs", **extra):
    return workspace.ingest_job(
        {"url": url, "title": title, "company": company, "posting": BODY, **extra}
    )


def count(workspace, table):
    return workspace.db.one(f"SELECT count(*) n FROM {table}")["n"]


def test_resolve_matches_identities_without_ingesting_and_reports_conflicts(workspace):
    job = ingest(
        workspace,
        "https://jobs.lever.co/example/abc-123?utm_source=feed",
        source_key="linkedin:4242",
    )
    attempt = workspace.create_application({"job_id": job["id"]})
    before = (count(workspace, "jobs"), count(workspace, "postings"), count(workspace, "events"))

    by_url = workspace.resolve_jobs({"url": "https://JOBS.lever.co/example/abc-123/#apply"})
    assert by_url["url"] == "https://jobs.lever.co/example/abc-123"
    assert [item["id"] for item in by_url["items"]] == [job["id"]]
    match = by_url["items"][0]
    assert "lever:example:abc-123" in match["matched_by"] and "job_url" in match["matched_by"]
    assert match["triage"] == "shortlisted" and match["application"]["id"] == attempt["id"]
    assert match["applications"] == [
        {
            "id": attempt["id"],
            "stage": "shortlisted",
            "outcome": None,
            "version": attempt["version"],
            "applied_at": None,
        }
    ]
    assert not by_url["identity_conflict"]

    by_key = workspace.resolve_jobs({"source_key": "linkedin:4242"})
    assert by_key["items"][0]["matched_by"] == ["linkedin:4242"]
    assert workspace.resolve_jobs({"url": "https://example.test/unknown"})["items"] == []
    after = (count(workspace, "jobs"), count(workspace, "postings"), count(workspace, "events"))
    assert after == before

    # A URL and a source key that name two different jobs are a conflict.
    other = ingest(workspace, "https://example.test/careers/2")
    result = workspace.resolve_jobs(
        {"url": "https://example.test/careers/2", "source_key": "linkedin:4242"}
    )
    assert {item["id"] for item in result["items"]} == {job["id"], other["id"]}
    assert result["identity_conflict"]


@pytest.mark.parametrize(
    ("base", "route", "other_route"),
    [
        ("https://example.org/careers", "#/job/1", "#/job/2"),
        ("https://example.org/", "#!/Job%2F1", "#!/Job%2F2"),
        ("https://example.org/", "#/jobs?id=1", "#/jobs?id=2"),
        ("https://example.org/careers", "#/jobs/1-baker-(m-w-d)", "#/jobs/2-florist-(m-w-d)"),
        ("https://example.org/", "#!/jobs/DE:123", "#!/jobs/DE:124"),
        ("https://example.org/", "#/job/1+2", "#/job/1+3"),
    ],
)
def test_vacancy_routes_keep_separate_jobs_and_resolve_repeat_pastes(
    workspace, base, route, other_route
):
    """Two routes on one page own separate content and URL aliases."""
    first = ingest(workspace, base + route, "Baker", posting="Bake bread.")
    second = ingest(workspace, base + other_route, "Florist", posting="Arrange flowers.")
    assert first["id"] != second["id"]
    saved = workspace.get_job(first["id"])
    assert (saved["title"], saved["posting"]) == ("Baker", "Bake bread.")
    repeat = ingest(
        workspace, base + "?utm_source=feed" + other_route, "Florist", posting="Arrange flowers."
    )
    assert (repeat["created"], repeat["id"]) == (False, second["id"])
    for job, fragment in ((first, route), (second, other_route)):
        assert job["url"] == base + fragment
        result = workspace.resolve_jobs({"url": job["url"]})
        assert [item["id"] for item in result["items"]] == [job["id"]]
        assert "url:" + job["url"] in result["items"][0]["matched_by"]


def test_vacancy_route_edits_respect_historical_aliases(workspace):
    """An old fragmentless alias stays owned when a new route is added."""
    base = "https://example.org/careers"
    old = ingest(workspace, base, "Baker")
    other = ingest(workspace, base + "#/job/2", "Florist")
    workspace.update_job(old["id"], {"expected_version": old["version"], "url": base + "#/job/1"})
    assert workspace.resolve_jobs({"url": base + "#apply"})["items"][0]["id"] == old["id"]
    with pytest.raises(DomainError) as error:
        workspace.update_job(
            other["id"], {"expected_version": other["version"], "url": base + "#/job/1"}
        )
    assert error.value.code == "identity_conflict"


def test_shared_url_keeps_each_feed_post_and_requires_a_key_for_refresh(workspace):
    """Replay follows the feed key even when several jobs retain the same URL."""
    url = "https://example.org/careers"
    jobs = {
        key: ingest(workspace, url, title="Baker", source_key=key)
        for key in ("rss:111", "rss:222", "rss:333")
    }
    ids = {job["id"] for job in jobs.values()}
    assert len(ids) == count(workspace, "postings") == 3
    assert jobs["rss:222"]["signals"]["duplicate"]["job_id"] == jobs["rss:111"]["id"]
    for key in reversed(jobs):
        again = ingest(workspace, url, title="Baker", source_key=key)
        assert (again["id"], again["created"]) == (jobs[key]["id"], False)

    result = workspace.resolve_jobs({"url": url})
    assert result["identity_conflict"] and {item["id"] for item in result["items"]} == ids
    with pytest.raises(DomainError) as error:
        ingest(workspace, url, title="Florist")
    assert error.value.code == "identity_conflict" and set(error.value.details["job_ids"]) == ids

    first, second, _ = jobs.values()
    workspace.merge_jobs(second["id"], first["id"], second["version"], first["version"])
    before = workspace.db.one("SELECT * FROM postings WHERE identity='rss:111'")
    assert ingest(workspace, url, title="Baker", source_key="rss:222")["id"] == first["id"]
    assert workspace.db.one("SELECT * FROM postings WHERE identity='rss:111'") == before
    assert count(workspace, "postings") == 3


def test_different_sources_can_share_a_job_but_refresh_their_own_postings(workspace):
    """Corroboration through a URL must preserve both source keys."""
    url = "https://example.org/careers"
    first = ingest(workspace, url, "Nurse", source_key="rss:111")
    second = ingest(workspace, url, "Nurse", source_key="indeed:222")
    assert first["id"] == second["id"]
    assert count(workspace, "postings") == 2
    before = workspace.db.one("SELECT * FROM postings WHERE identity='rss:111'")
    moved = ingest(workspace, url + "/2", "Nurse", source_key="indeed:222")
    assert moved["id"] == first["id"]
    assert workspace.db.one("SELECT * FROM postings WHERE identity='rss:111'") == before


@pytest.mark.parametrize("source_key", ["rss:111", "url:https://example.org/careers"])
def test_a_provider_post_url_cannot_join_different_strong_owners(workspace, source_key):
    """The provider key in another spelling of the URL still identifies its own job."""
    first = ingest(workspace, "https://boards.greenhouse.io/example/jobs/1", "Baker")
    second = ingest(workspace, "https://example.org/careers", "Florist", source_key=source_key)
    url = "https://job-boards.greenhouse.io/example/jobs/1"
    assert ingest(workspace, url, "Baker")["id"] == first["id"]
    with pytest.raises(DomainError) as error:
        ingest(workspace, url, "Florist", source_key=source_key)
    assert set(error.value.details["job_ids"]) == {first["id"], second["id"]}


def test_reassigning_a_post_to_another_known_job_requires_review(workspace):
    """Only posts without a job key may be assigned one."""
    post = {"url": "https://example.org/careers", "source_key": "greenhouse:example:1"}
    first = workspace.ingest_job(post, job_key="greenhouse:example:job:10")
    second = workspace.ingest_job(
        {**post, "source_key": "greenhouse:example:2"}, job_key="greenhouse:example:job:20"
    )
    with pytest.raises(DomainError) as error:
        workspace.ingest_job(post, job_key="greenhouse:example:job:20")
    assert error.value.code == "identity_conflict"
    assert set(error.value.details["job_ids"]) == {first["id"], second["id"]}


def test_a_concurrent_retry_of_an_ingest_gives_the_same_job(workspace, monkeypatch):
    posting = {"title": "Synthetic engineer", "posting": BODY, "idempotency_key": "ingest-1"}
    first = workspace.ingest_job(posting)
    # The check before the write saw no key: another request was still writing it.
    monkeypatch.setattr(workspace, "replayed_job", lambda *_: None)
    again = workspace.ingest_job(posting)
    assert (again["id"], again["created"]) == (first["id"], False)


def test_two_posts_of_one_job_ingested_at_once_give_one_job(tmp_path):
    path = tmp_path / "concurrent.sqlite"
    # Two Database objects: each takes the SQLite write lock, not one shared RLock.
    workspaces = [Workspace(path), Workspace(path)]
    for job in range(5):
        barrier, saved = threading.Barrier(2), []

        def ingest(workspace, post, job=job, barrier=barrier, saved=saved):
            """Ingest one post of ``job`` once both threads are ready."""
            value = {
                "url": f"https://example.org/careers/?gh_jid={job}{post}",
                "title": "Platform Engineer",
                "posting": BODY,
                "source_key": f"greenhouse:example:{job}{post}",
            }
            barrier.wait()
            saved.append(workspace.ingest_job(value, job_key=f"greenhouse:example:job:{job}"))

        threads = [
            threading.Thread(target=ingest, args=(workspace, post))
            for post, workspace in enumerate(workspaces)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert len(saved) == 2 and saved[0]["id"] == saved[1]["id"]
        assert sorted(item["created"] for item in saved) == [False, True]
        postings = workspaces[0].db.one(
            "SELECT count(*) n FROM postings WHERE job_id=?", (saved[0]["id"],)
        )
        assert postings["n"] == 2


def test_duplicate_groups_are_annotated_filtered_and_read_only(workspace):
    linkedin = ingest(
        workspace, "https://www.linkedin.com/jobs/view/1", metadata={"source": "linkedin"}
    )
    indeed = ingest(
        workspace,
        "https://www.indeed.com/viewjob?jk=2",
        title="Backend Engineer (m/f/d)",
        company="Example Labs GmbH",
        metadata={"source": "indeed"},
    )
    ats = ingest(
        workspace,
        "https://jobs.lever.co/example/3",
        title="Platform Engineer",
        metadata={"source": "lever"},
    )
    other_city = ingest(
        workspace,
        "https://www.glassdoor.com/job/4",
        location="Berlin",
        posting="Different short body.",
    )
    unrelated = ingest(
        workspace, "https://example.test/5", title="Designer", posting="Brand design work."
    )
    attempt = workspace.create_application({"job_id": ats["id"]})
    before = (count(workspace, "jobs"), count(workspace, "events"))

    # Shared text under another title, or company and title alone, stay in the low
    # tier, hidden unless asked for.
    likely = workspace.duplicate_jobs({})
    assert likely["total"] == 1 and likely["min_confidence"] == 0.5
    assert set(likely["items"][0]["job_ids"]) == {linkedin["id"], indeed["id"]}
    assert likely["items"][0]["tier"] == "medium"

    result = workspace.duplicate_jobs({"min_confidence": 0})
    assert result["total"] == 1 and result["limit"] == 20
    group = result["items"][0]
    expected = {linkedin["id"], indeed["id"], ats["id"], other_city["id"]}
    assert set(group["job_ids"]) == expected and unrelated["id"] not in group["job_ids"]
    assert group["signals"] == ["company", "company_title", "posting_text"]
    assert group["confidence"] == 0.32 and group["tier"] == "low"
    assert group["reasons"] == {"matched": group["signals"], "conflicts": []}
    assert group["reference_id"] == ats["id"] and group["items"][0]["id"] == ats["id"]
    assert group["open_application_ids"] == [attempt["id"]] and not group["merge_blocked"]
    assert not group["identical_postings"]
    by_id = {item["id"]: item for item in group["items"]}
    assert by_id[indeed["id"]]["similarity"] == 1.0
    assert by_id[ats["id"]]["confidence"] is None and by_id[ats["id"]]["reasons"] is None
    assert by_id[indeed["id"]]["confidence"] == 0.32
    assert by_id[indeed["id"]]["reasons"] == {
        "matched": ["posting_text", "company"],
        "conflicts": [],
    }
    assert by_id[other_city["id"]]["similarity"] is None
    assert by_id[ats["id"]]["applications"][0]["stage"] == "shortlisted"
    assert by_id[linkedin["id"]]["source"] == "linkedin"

    by_location = workspace.duplicate_jobs({"match_location": True, "min_confidence": 0})
    assert other_city["id"] not in by_location["items"][0]["job_ids"]
    assert workspace.duplicate_jobs({"job_id": unrelated["id"]})["total"] == 0
    assert workspace.duplicate_jobs({"job_id": indeed["id"]})["total"] == 1
    assert workspace.duplicate_jobs({"job_id": other_city["id"]})["total"] == 0
    assert workspace.duplicate_jobs({"triage": "new"})["total"] == 1
    assert workspace.duplicate_jobs({"triage": "dismissed"})["total"] == 0
    assert workspace.duplicate_jobs({"offset": 1})["items"] == []
    assert workspace.duplicate_jobs({"min_confidence": 0.85})["total"] == 0
    assert (count(workspace, "jobs"), count(workspace, "events")) == before


def test_duplicate_groups_flag_blocked_merges(workspace):
    first = ingest(workspace, "https://example.test/a")
    second = ingest(workspace, "https://example.test/b")
    for job in (first, second):
        workspace.create_application({"job_id": job["id"]})
    group = workspace.duplicate_jobs({})["items"][0]
    assert group["identical_postings"] and group["merge_blocked"]
    assert len(group["open_application_ids"]) == 2


def test_bulk_applications_close_reopen_delete_and_validate_their_input(workspace):
    jobs = [ingest(workspace, f"https://example.test/{index}") for index in range(3)]
    attempts = [workspace.create_application({"job_id": job["id"]}) for job in jobs]
    closed = workspace.bulk_applications(
        {
            "action": "close",
            "outcome": "not_pursued",
            "items": [
                {"id": attempts[0]["id"], "expected_version": attempts[0]["version"]},
                {"id": attempts[1]["id"], "expected_version": attempts[1]["version"] + 5},
                {"id": "missing", "expected_version": 1},
            ],
        }
    )
    assert (closed["succeeded"], closed["failed"], closed["total"]) == (1, 2, 3)
    first = closed["items"][0]["result"]
    assert first["stage"] == "closed" and first["outcome"] == "not_pursued"
    conflict = closed["items"][1]["error"]
    assert conflict["status"] == 409 and conflict["details"]["current_version"] == 1
    assert closed["items"][2]["error"]["code"] == "not_found"

    # Reopening must respect one non-Closed attempt per job.
    replacement = workspace.create_application({"job_id": jobs[0]["id"]})
    blocked = workspace.bulk_applications(
        {
            "action": "reopen",
            "stage": "applied",
            "items": [
                {"id": attempts[0]["id"], "expected_version": first["version"]},
                {"id": attempts[2]["id"], "expected_version": attempts[2]["version"]},
            ],
        }
    )
    assert blocked["failed"] == 2
    assert blocked["items"][0]["error"]["code"] == "application_in_progress"
    assert blocked["items"][1]["error"]["code"] == "application_open"
    workspace.delete_application(replacement["id"], replacement["version"])
    reopened = workspace.bulk_applications(
        {
            "action": "reopen",
            "stage": "applied",
            "items": [{"id": attempts[0]["id"], "expected_version": first["version"]}],
        }
    )["items"][0]["result"]
    assert reopened["stage"] == "applied" and reopened["outcome"] is None
    assert workspace.get_application(attempts[0]["id"])["applied_at"]

    deleted = workspace.bulk_applications(
        {
            "action": "delete",
            "items": [
                {"id": attempts[0]["id"], "expected_version": reopened["version"]},
                {"id": attempts[2]["id"], "expected_version": attempts[2]["version"]},
            ],
        }
    )
    assert deleted["succeeded"] == 2
    assert workspace.list_applications(job_id=jobs[2]["id"])["total"] == 0
    assert workspace.get_job(jobs[2]["id"])["id"] == jobs[2]["id"]

    item = {"id": "a", "expected_version": 1}
    for invalid in (
        {"action": "close", "items": [item]},
        {"action": "reopen", "items": [item]},
        {"action": "delete", "outcome": "rejected", "items": [item]},
        {"action": "close", "stage": "shortlisted", "outcome": "rejected", "items": [item]},
        {"action": "delete", "items": [item] * 2},
        {"action": "delete", "items": []},
    ):
        with pytest.raises(ValidationError):
            workspace.bulk_applications(invalid)
    # The message names what is missing.
    for invalid, message in (
        ({"action": "close", "items": [item]}, "Close needs an outcome."),
        ({"action": "reopen", "items": [item]}, "Reopen needs a stage"),
    ):
        with pytest.raises(ValidationError) as error:
            workspace.bulk_applications(invalid)
        assert message in str(error.value)


def store_blob(workspace, job_id, content):
    import hashlib

    from chai.common import new_id, now

    digest = hashlib.sha256(content).hexdigest()
    with workspace.db.transaction() as connection:
        connection.execute(
            "INSERT OR IGNORE INTO blobs(sha256,content,size) VALUES(?,?,?)",
            (digest, content, len(content)),
        )
        connection.execute(
            "INSERT INTO files(id,sha256,name,size,job_id,created_at) VALUES(?,?,?,?,?,?)",
            (new_id(), digest, "note.txt", len(content), job_id, now()),
        )


def test_bulk_deletion_collects_orphan_blobs_once(workspace, monkeypatch):
    jobs = [ingest(workspace, f"https://example.test/{index}") for index in range(4)]
    for index, job in enumerate(jobs):
        store_blob(workspace, job["id"], f"synthetic file {index}".encode())
    calls = []
    original = workspace.db.collect_blobs

    def collect(*, forgot_jobs):
        """Count cleanups and check that forgotten jobs have their index cleared."""
        calls.append(forgot_jobs)
        original(forgot_jobs=forgot_jobs)

    monkeypatch.setattr(workspace.db, "collect_blobs", collect)
    result = workspace.bulk_jobs(
        {
            "action": "forget",
            "items": [{"id": job["id"], "expected_version": job["version"]} for job in jobs[:3]],
        }
    )
    assert result["succeeded"] == 3 and calls == [True]
    assert count(workspace, "blobs") == 1

    attempts = [workspace.create_application({"job_id": jobs[3]["id"]})]
    calls.clear()
    workspace.bulk_applications(
        {
            "action": "close",
            "outcome": "rejected",
            "items": [{"id": attempts[0]["id"], "expected_version": attempts[0]["version"]}],
        }
    )
    assert calls == []
    failed = workspace.bulk_jobs(
        {"action": "forget", "items": [{"id": jobs[3]["id"], "expected_version": 99}]}
    )
    assert failed["failed"] == 1 and calls == []


def test_resolve_duplicates_and_bulk_routes_are_not_read_as_ids(client):
    """``/jobs/resolve``, ``/jobs/duplicates`` and ``/applications/bulk`` sit beside
    ``/{id}`` routes; the behavior itself is tested on the services above."""
    first, second = (
        client.post(
            "/api/v1/jobs",
            json={"url": url, "title": "Data Engineer", "company": "Example", "posting": BODY},
        ).json()
        for url in ("https://example.test/one", "https://example.test/two")
    )
    resolved = client.get("/api/v1/jobs/resolve", params={"url": "https://example.test/one/"})
    assert [item["id"] for item in resolved.json()["items"]] == [first["id"]]
    groups = client.get("/api/v1/jobs/duplicates", params={"job_id": second["id"]}).json()
    assert set(groups["items"][0]["job_ids"]) == {first["id"], second["id"]}
    started = client.post("/api/v1/applications/batch", json={"items": [{"job_id": first["id"]}]})
    attempt = started.json()["items"][0]["result"]
    bulk = client.post(
        "/api/v1/applications/bulk",
        json={
            "action": "close",
            "outcome": "rejected",
            "items": [{"id": attempt["id"], "expected_version": attempt["version"]}],
        },
    )
    assert bulk.status_code == 200 and bulk.json()["succeeded"] == 1
