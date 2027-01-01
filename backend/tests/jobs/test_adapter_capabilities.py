"""Boards detected from URLs, applicable adapter options and honest public-board failures."""

import httpx
import pytest
from pydantic import ValidationError

from chai.errors import DomainError
from chai.jobs.discovery import DiscoveryService, SourceCreate, SourcePreview
from chai.jobs.discovery.resolution import detect_source, resolve_source
from chai.store.operations import restore_database
from chai.workspace import Workspace
from discovery_fixtures import mock_http, patch_discovery


@pytest.fixture
def service(collection):
    return collection[1]


def run(service, source):
    service.queue_collection(source["id"])
    task = service.claim_task("test", kind="collect")
    service.run_task(task, "test")
    return service.get_task(task["id"])


def test_source_options_follow_actual_adapter_workflow(service):
    schemas = {row["kind"]: row for row in service.source_schemas()["items"]}
    for kind in ["lever", "ashby", "recruitee", "personio", "workable", "breezy"]:
        assert "max_details" not in schemas[kind]["config_schema"]["properties"]
        assert not schemas[kind]["capabilities"]["details"]
    assert schemas["greenhouse"]["capabilities"]["description_mode"] == "separate"
    assert schemas["breezy"]["capabilities"]["description_mode"] == "metadata"
    assert "max_details" not in schemas["greenhouse"]["config_schema"]["properties"]
    assert schemas["greenhouse"]["capabilities"]["automatic_collection"]
    assert not schemas["breezy"]["capabilities"]["automatic_collection"]
    assert "region" in schemas["lever"]["config_schema"]["properties"]
    assert "region" not in schemas["greenhouse"]["config_schema"]["properties"]
    with pytest.raises(DomainError) as invalid:
        service.create_source(
            SourceCreate(
                name="Example", kind="lever", config={"board": "example", "max_details": 3}
            )
        )
    assert invalid.value.code == "source_config"
    inline = service.create_source(
        SourceCreate(name="Example", kind="lever", config={"board": "example"})
    )
    with pytest.raises(ValidationError):
        service.queue_collection(inline["id"], overrides={"max_details": 1})
    assert not service.list_tasks()["items"]


def test_metadata_only_source_can_be_previewed_but_not_saved_as_an_automatic_watch(
    service, monkeypatch
):
    mock_http(
        monkeypatch,
        lambda request: httpx.Response(
            200, json=[{"id": "1", "name": "Engineer", "url": "https://example.com/1"}]
        ),
    )
    preview = service.preview_source(
        SourcePreview(name="Example", kind="breezy", config={"board": "example"})
    )
    assert preview["total"] == 1 and not preview["automatic_collection"]
    with pytest.raises(DomainError) as error:
        service.create_source(
            SourceCreate(name="Example", kind="breezy", config={"board": "example"})
        )
    assert error.value.code == "source_description_unavailable"
    assert service.list_sources()["total"] == service.workspace.list_jobs()["total"] == 0


def test_ashby_unavailable_board_empty_board_and_transient_failure_are_distinct(
    tmp_path, monkeypatch
):
    patch_discovery(monkeypatch, "public_url", lambda url: url)
    responses = {}
    mock_http(monkeypatch, lambda request: responses["send"](request))
    for status, body, state, code in (
        (404, None, "failed", "board_unavailable"),
        (200, {"jobs": []}, "succeeded", None),
        (503, None, "queued", "source_http"),
        (429, None, "queued", "provider_cooldown"),
    ):
        workspace = Workspace(tmp_path / f"ashby-{status}.sqlite")
        service = workspace.discovery = DiscoveryService(workspace)
        calls = []

        def send(request, status=status, body=body, calls=calls):
            calls.append(str(request.url))
            return httpx.Response(
                status, json=body, headers={"Retry-After": "60"} if status == 429 else {}
            )

        responses["send"] = send
        source = service.create_source(
            SourceCreate(name="Example", kind="ashby", config={"board": "example"})
        )
        task = run(service, source)
        assert task["state"] == state, status
        assert len(calls) == 1 and task["result"]["http_requests"] == 1, status
        assert service.workspace.list_jobs()["total"] == 0
        if code:
            assert task["result"]["attempt_history"][-1]["reason"] == code, status
        if status == 404:
            assert "Check the address of their careers page" in task["error"]
            assert task["attempts"] == 1
        if status == 200:
            assert task["error"] is None


DETECTED = [
    ("https://boards.greenhouse.io/example/jobs/1", "greenhouse", "example"),
    ("https://job-boards.greenhouse.io/embed/job_board?for=example", "greenhouse", "example"),
    ("https://boards-api.greenhouse.io/v1/boards/example/jobs", "greenhouse", "example"),
    ("https://jobs.lever.co/example/abc", "lever", "example"),
    ("https://jobs.eu.lever.co/example", "lever", "example"),
    ("https://api.eu.lever.co/v0/postings/example", "lever", "example"),
    ("https://jobs.ashbyhq.com/example/1", "ashby", "example"),
    ("https://api.ashbyhq.com/posting-api/job-board/example", "ashby", "example"),
    ("https://example.recruitee.com/o/role", "recruitee", "example"),
    ("https://example.jobs.personio.de/job/1", "personio", "example"),
    ("https://example.teamtailor.com/jobs/1-platform-engineer", "teamtailor", "example"),
    ("https://apply.workable.com/example/j/1", "workable", "example"),
    ("https://example.breezy.hr/p/1", "breezy", "example"),
    ("https://example.bamboohr.com/careers", "bamboohr", "example"),
    ("https://careers.smartrecruiters.com/Example", "smartrecruiters", "Example"),
    ("https://ats.rippling.com/example/jobs", "rippling", "example"),
    ("https://join.com/companies/example", "joincom", "example"),
    (
        "https://example.wd5.myworkdayjobs.com/en-US/Careers/job/1",
        "workday",
        "example.wd5.myworkdayjobs.com/Careers",
    ),
    (
        "https://example.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX/jobs",
        "oracle",
        "example.fa.ocs.oraclecloud.com/CX",
    ),
]


@pytest.mark.parametrize(
    ("host", "recruiting"),
    [
        ("example.fa.oraclecloud.com", True),
        ("example.fa.us2.oraclecloud.com", True),
        ("example-saasfaprod1.fa.ocs.oraclecloud.com", True),
        ("objectstorage.eu-frankfurt-1.oraclecloud.com", False),
        ("example.objectstorage.eu-frankfurt-1.oraclecloud.com", False),
        ("example.fa.eu-frankfurt-1.oraclecloud.com", False),
        ("alex.example.fa.ocs.oraclecloud.com", False),
        ("fa.oraclecloud.com", False),
    ],
)
def test_an_oracle_board_is_on_a_host_of_its_recruiting_service(host, recruiting):
    """Other services of Oracle's cloud hold content of anybody."""
    url = f"https://{host}/sites/CX/jobs"
    given = {"kind": "oracle", "config": {"board": f"{host}/CX"}}
    if recruiting:
        assert detect_source(url)["config"]["board"] == f"{host}/CX"
        assert resolve_source(given)["config"]["board"] == f"{host}/CX"
        return
    for name, code in (
        (lambda: detect_source(url), "unsupported_source"),
        (lambda: resolve_source(given), "invalid_board"),
    ):
        with pytest.raises(DomainError) as refused:
            name()
        assert refused.value.code == code


def test_a_restored_oracle_board_on_another_host_is_not_asked(collection, monkeypatch, tmp_path):
    """A backup can hold one. The rest of the workspace works, and its check says why not."""
    asked = []
    mock_http(monkeypatch, lambda request: asked.append(request) or httpx.Response(200, json={}))
    workspace, service = collection
    source = service.create_source(
        SourceCreate(
            name="Bakery", kind="oracle", config={"board": "example.fa.oraclecloud.com/CX"}
        )
    )
    workspace.db.execute(
        "UPDATE sources SET config=json_set(config,'$.board',?),enabled=1 WHERE id=?",
        ("objectstorage.eu-frankfurt-1.oraclecloud.com/CX", source["id"]),
    )
    workspace.db.backup(tmp_path / "backup.sqlite")
    restore_database(workspace, tmp_path / "backup.sqlite")
    service.complete_recovery()
    assert [item["name"] for item in service.list_sources()["items"]] == ["Bakery"]
    task = run(service, source)
    assert task["state"] == "failed" and asked == []
    assert task["error"].startswith("Check the job page address.")
    assert service.get_source(source["id"])["last_error"] == task["error"]


def test_a_board_url_names_its_kind_board_and_region():
    for url, kind, board in DETECTED:
        detected = detect_source(url)
        found = (detected["kind"], detected["config"]["board"], detected["url"])
        assert found == (kind, board, url)
        if kind == "lever":
            assert detected["config"]["region"] == ("eu" if ".eu." in url else "global")
        else:
            assert "region" not in detected["config"], url
    for url, code in (
        ("https://example.org/careers", "unsupported_source"),
        ("https://jobs.lever.co/", "unsupported_source"),
        ("https://join.com/example", "unsupported_source"),
        ("https://jobs.lever.co/exa%20mple", "invalid_board"),
    ):
        with pytest.raises(DomainError) as refused:
            detect_source(url)
        assert refused.value.code == code, url


def test_source_schemas_name_what_each_sites_terms_allow(client):
    """The schemas name each site's terms; the scraped portals stay on with a risk."""
    terms = {row["name"]: row for row in client.get("/api/v1/sources/schemas").json()["terms"]}
    providers = {row["id"]: row for row in client.get("/api/v1/providers").json()["items"]}
    # The scraped portals stay on by default; their terms are a named risk.
    for site in ("linkedin", "indeed", "glassdoor", "arbeitsagentur", "eleman"):
        assert providers[site]["policy"]["enabled"]
        assert terms[providers[site]["name"]]["status"] == "risk"
    assert terms["Arbeitnow"]["status"] == "ok"
    assert terms["Arbeitnow"]["url"] == "https://www.arbeitnow.com/terms"
    # The sites whose terms forbid automated reading have no source.
    blocked = {name: row for name, row in terms.items() if row["status"] == "blocked"}
    assert set(blocked) == {"StepStone"}
    assert all(row["site"] is None and row["url"] for row in blocked.values())
    assert all(row["site"] in providers for row in terms.values() if row["site"])
