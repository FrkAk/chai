"""Structured posting fields in the archive and on the two job interfaces."""

import json

import pytest

from chai.career.preferences import PreferencesService
from chai.jobs.discovery import feeds
from chai.jobs.evidence import extract
from chai.jobs.fetching import ats_posting, structured_posting
from chai.jobs.job_signals import FORMAT
from chai.store.operations import restore_database
from chai.store.snapshots import export_records
from chai.web.responses import Evidence
from conftest import McpClient
from jobs.test_company_boards import smartrecruiters_row, teamtailor_feed, teamtailor_item
from jobs.test_metadata_origin import origin
from large_fixtures import seed_large, seed_signals

URL = "https://careers.example.org/jobs/27"
LEVER_PAY = {"min": 38_000, "currency": "EUR", "interval": "per-year-salary"}
SITE_PAY = {"min_amount": 38_000, "currency": "EUR", "interval": "yearly"}


def facts(metadata):
    """Read only the structured fields of a provider's job."""
    return extract("", metadata, metadata_origin="provider")


def collect(monkeypatch, kind, listing, previous=None):
    """Run one synthetic listing through the board's collector and normalization."""

    def fetch(url, **kwargs):
        """Serve the listing and any separate SmartRecruiters job description."""
        if kind == "smartrecruiters" and "/postings/" in url:
            return b'{"jobAd":{"sections":{"jobDescription":{"text":"Customer service"}}}}'
        return listing if isinstance(listing, bytes) else json.dumps(listing).encode()

    source = {"kind": kind, "name": "Example", "config": {"board": "example"}}
    if previous:
        source["known"] = {previous["source_key"]: previous["metadata"]}
    monkeypatch.setattr(feeds, "fetch_bytes", fetch)
    (posting,) = feeds.fetch_postings(source)
    assert posting["company"] == source["name"]
    return posting


@pytest.mark.parametrize(
    "identity",
    [
        {"source": "arbeitnow"},
        {"source": "indeed", "collector": "sites"},
        {"source": "glassdoor", "collector": "sites"},
        {"extraction": "jobposting-jsonld"},
        {"source": "recruitee", "ats": "recruitee"},
        {"source": "workable", "ats": "workable"},
        {"source": "breezy", "ats": "breezy"},
        {"source": "bamboohr", "ats": "bamboohr"},
        {"source": "joincom", "ats": "joincom"},
        {"source": "smartrecruiters", "ats": "smartrecruiters"},
    ],
)
def test_stated_remote_flags(identity):
    """A positive flag states remote work. A negative flag does not state onsite work."""
    mode, countries = facts(identity | {"is_remote": True})
    assert mode == {
        "fact": "work_mode",
        "value": "remote",
        "field": "is_remote",
        "origin": "provider",
        "excerpt": "true",
        "span": None,
        "negated": False,
        "disputed": False,
    }
    assert countries == {**mode, "fact": "remote_countries", "value": "unknown"}
    for flag in (None, False, 1, "true", [], {}):
        assert facts(identity | {"is_remote": flag}) == []


@pytest.mark.parametrize(
    ("identity", "mode", "expected"),
    [
        ({"ats": "lever"}, "on-site", "onsite"),
        ({"source": "lever", "extraction": "lever-api"}, "remote", "remote"),
        ({"ats": "ashby"}, "Hybrid", "hybrid"),
        ({"ats": "bamboohr"}, "hybrid", "hybrid"),
        ({"ats": "joincom"}, "remote", "remote"),
    ],
)
def test_workplace_type(identity, mode, expected):
    """Hybrid and onsite have their own fields, even when the remote flag is false."""
    item, *countries = facts(identity | {"is_remote": False, "workplace_type": mode})
    assert countries == (
        [{**item, "fact": "remote_countries", "value": "unknown"}] if expected == "remote" else []
    )
    assert (item["field"], item["value"], item["excerpt"]) == ("workplace_type", expected, mode)


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({}, []),
        ({"isRemote": True}, []),
        ({"isRemote": False}, []),
        ({"isRemote": True, "workplaceType": "OnSite"}, []),
        ({"isRemote": True, "workplaceType": "Hybrid"}, ["hybrid"]),
        ({"isRemote": True, "workplaceType": "Remote"}, ["remote", "unknown"]),
        ({"workplaceType": "OnSite"}, ["onsite"]),
    ],
)
def test_ashby_feed_and_url_need_the_workplace_type(monkeypatch, fields, expected):
    """Ashby's isRemote also covers hybrid roles."""
    body = {"jobs": [{"id": "27", "title": "Translator", **fields}]}
    listing = collect(monkeypatch, "ashby", body)
    imported = ats_posting("ashby", json.dumps(body), "27")
    for job in (listing, imported):
        assert [item["value"] for item in facts(job["metadata"])] == expected


@pytest.mark.parametrize(
    ("status", "workplace", "expected"),
    [
        ("none", "onsite", None),
        ("temporary", "hybrid", None),
        ("onsite", "onsite", "onsite"),
        ("hybrid", "hybrid", "hybrid"),
        ("fully", "remote", "remote"),
    ],
)
def test_teamtailor_evidence_reads_the_original_status(monkeypatch, status, workplace, expected):
    """The filter label alone cannot distinguish temporary remote work from hybrid."""
    posting = collect(monkeypatch, "teamtailor", teamtailor_feed(teamtailor_item(1, status)))
    metadata = posting["metadata"]
    assert metadata["workplace_type"] == workplace
    values = [expected] if expected else []
    if expected == "remote":
        values.append("unknown")
    assert [(item["field"], item["excerpt"], item["value"]) for item in facts(metadata)] == [
        ("remote_status", status, value) for value in values
    ]
    missing = teamtailor_item(1).replace("<remoteStatus>hybrid</remoteStatus>", "")
    refreshed = collect(monkeypatch, "teamtailor", teamtailor_feed(missing), posting)
    assert facts(refreshed["metadata"]) == []


@pytest.mark.parametrize(
    ("kind", "group", "field", "row", "raw"),
    [
        (
            "greenhouse",
            "jobs",
            "application_deadline",
            {"id": 1, "title": "Engineer", "content": "Design rail bridges."},
            "2026-03-01T00:30:00+01:00",
        ),
        (
            "recruitee",
            "offers",
            "close_at",
            {"id": 2, "title": "Pflegefachkraft", "description": "Sie betreuen unsere Patienten."},
            "2026-03-01 18:00:00 UTC",
        ),
    ],
)
def test_board_refresh_replaces_or_removes_the_closing_day(
    monkeypatch, kind, group, field, row, raw
):
    """A missing or invalid field withdraws the previous closing day."""
    first = collect(monkeypatch, kind, {group: [{**row, field: raw}]})
    assert first["metadata"]["application_deadline"] == "2026-03-01"
    changed = collect(monkeypatch, kind, {group: [{**row, field: "2026-03-07"}]}, first)
    assert changed["metadata"]["application_deadline"] == "2026-03-07"
    for fields in ({}, {field: None}, {field: "2026-02-30"}, {field: 42}):
        current = collect(monkeypatch, kind, {group: [{**row, **fields}]}, changed)
        assert "application_deadline" not in current["metadata"]


@pytest.mark.parametrize("kind", ["recruitee", "smartrecruiters"])
def test_board_refresh_replaces_work_flags_and_employment(monkeypatch, kind):
    """Withdrawn hybrid work and earlier employment labels must not survive a refresh."""

    def listing(hybrid, remote, term):
        """Use the listing fields each board supplies before the detail read."""
        if kind == "recruitee":
            offer = {
                "id": 1,
                "title": "Customer service",
                "description": "Answer customer queries",
                "hybrid": hybrid,
                "remote": remote,
                "employment_type_code": term,
            }
            return {"offers": [offer]}
        row = smartrecruiters_row(1, hybrid=hybrid, remote=remote)
        row.pop("releasedDate")
        row["typeOfEmployment"]["label"] = term
        return {"content": [row]}

    old = collect(monkeypatch, kind, listing(True, False, "Part-time"))
    assert old["metadata"]["hybrid"] is True
    assert [item["value"] for item in facts(old["metadata"])] == ["hybrid", "part_time"]
    assert old["metadata"]["job_type_raw"] == "Part-time"
    old["metadata"]["published_at"] = "2026-10-27T12:11:34Z"
    for flag in (False, "false", 1):
        current = collect(monkeypatch, kind, listing(flag, True, "fulltime"), old)
        metadata = current["metadata"]
        assert [item["value"] for item in facts(metadata)] == ["remote", "full_time", "unknown"]
        assert "job_type_raw" not in metadata and "workplace_type" not in metadata
        assert metadata["published_at"] == old["metadata"]["published_at"]
    withdrawn = collect(monkeypatch, kind, listing(False, False, "fulltime"), old)
    assert [item["value"] for item in facts(withdrawn["metadata"])] == ["full_time"]


@pytest.mark.parametrize(
    ("board", "terms", "expected"),
    [
        ("recruitee", "fulltime_fixed_term", ["full_time", "fixed_term"]),
        ("recruitee", "parttime_permanent", ["part_time", "permanent"]),
        ("personio", ["working_student", "part-time"], ["working_student", "part_time"]),
        ("personio", ["intern", "full-or-part-time"], ["internship", "full_time", "part_time"]),
        ("personio", ["apprenticeship", "full-time"], ["full_time"]),
        ("workable", "Contractor", ["freelance"]),
        ("breezy", "Full Time", ["full_time"]),
        ("bamboohr", "Part-Time", ["part_time"]),
        ("joincom", "FULL_TIME", ["full_time"]),
        ("smartrecruiters", "Full-time", ["full_time"]),
        ("rippling", "SALARIED_FT", ["full_time"]),
        ("workday", "Full time", ["full_time"]),
        ("oracle", "Part time", ["part_time"]),
    ],
)
def test_board_terms(board, terms, expected):
    """Read the board's labels before the filter vocabulary loses distinctions."""
    metadata = {"source": board, "ats": board, "job_type": terms}
    stored = feeds.normalize_posting({"metadata": metadata})["metadata"]
    assert [item["value"] for item in facts(stored)] == expected


@pytest.mark.parametrize(
    ("metadata", "field", "expected"),
    [
        ({"source": "arbeitnow", "job_type": "parttime"}, "job_type", ["part_time"]),
        (
            {"source": "arbeitnow", "job_types": ["fulltime", "parttime"]},
            "job_types",
            ["full_time", "part_time"],
        ),
        (
            {"source": "arbeitnow", "job_types": ["Werkstudent"]},
            "job_type_raw",
            ["working_student"],
        ),
        (
            {"source": "arbeitnow", "job_types": ["fulltime permanent"]},
            "job_type_raw",
            ["full_time", "permanent"],
        ),
        (
            {"ats": "lever", "categories": {"commitment": "Internship"}},
            "categories.commitment",
            ["internship"],
        ),
        ({"ats": "ashby", "employment_type": "FullTime"}, "job_type_raw", ["full_time"]),
        ({"ats": "ashby", "employment_type": "Trainee"}, "job_type_raw", []),
        ({"ats": "ashby", "employment_type": "Contract"}, "job_type_raw", []),
    ],
)
def test_feed_terms(metadata, field, expected):
    """Exercise the actual normalization used before storage."""
    evidence = facts(feeds.normalize_posting({"metadata": metadata})["metadata"])
    assert [(item["field"], item["value"]) for item in evidence] == [
        (field, value) for value in expected
    ]


@pytest.mark.parametrize(
    "metadata",
    [
        {"source": "linkedin", "collector": "sites", "is_remote": True},
        {"source": "linkedin", "collector": "sites", "salary": SITE_PAY},
        {"source": "indeed", "collector": "sites", "salary": SITE_PAY},
        {"source": "glassdoor", "collector": "sites", "salary": SITE_PAY},
        {
            "source": "glassdoor",
            "collector": "sites",
            "salary": {**SITE_PAY, "source": "direct_data"},
        },
        {
            "source": "linkedin",
            "collector": "sites",
            "salary": {**SITE_PAY, "source": "description"},
        },
        {"source": "hnhiring", "is_remote": True},
        {"source": "hnhiring", "workplace_type": "remote"},
        {"source": "hnhiring", "salary": "60k"},
        {"source": "hnhiring", "job_type": "fulltime"},
        {"ats": "lever", "seniority": "senior"},
        {"ats": "lever", "years_of_experience": "5"},
        {"ats": "greenhouse", "workplace_type": "hybrid"},
        {"ats": "teamtailor", "workplace_type": "onsite"},
        {"ats": "teamtailor", "workplace_type": "hybrid"},
        {"ats": "teamtailor", "is_remote": True},
        {"ats": "recruitee", "workplace_type": "hybrid"},
        {"ats": "smartrecruiters", "workplace_type": "hybrid"},
        {"ats": "recruitee", "workplace_type": "hybrid", "is_remote": True},
        {"ats": "smartrecruiters", "workplace_type": "hybrid", "is_remote": True},
        {"ats": "ashby", "workplace_type": "On-site", "is_remote": True},
        {"ats": "recruitee", "source": "linkedin", "collector": "sites", "is_remote": True},
        {"ats": "ashby", "source": "lever", "workplace_type": "hybrid"},
        {"ats": "indeed", "is_remote": True},
        {"extraction": "lever-api", "source": "ashby", "job_type": "FULL_TIME"},
        {"extraction": "jobposting-jsonld", "ats": "lever", "is_remote": True},
        {"ats": ["ashby"], "source": {}, "workplace_type": []},
        {"ats": "lever", "categories": [], "salary": {}},
        {
            "ats": "ashby",
            "job_type_raw": [{"name": "Intern"}, 3, None],
            "salary": {"summary": "€70k"},
        },
        {
            "ats": "ashby",
            "salary": {
                "summaryComponents": [
                    1,
                    {},
                    {"compensationType": "Bonus", "minValue": 50000, "interval": "1 YEAR"},
                ]
            },
        },
        {"ats": "lever", "salary": {**LEVER_PAY, "min": 0, "max": 0}},
        {"ats": "lever", "salary": {**LEVER_PAY, "min": 0}},
        {"ats": "lever", "salary": {**LEVER_PAY, "min": False, "max": 1000}},
        {"ats": "lever", "salary": {**LEVER_PAY, "max": 30000}},
        {"ats": "lever", "salary": {**LEVER_PAY, "interval": []}},
        {"ats": "lever", "salary": {**LEVER_PAY, "currency": {}}},
        {"ats": "lever", "salary": {**LEVER_PAY, "min": True}},
        {"ats": "lever", "salary": {**LEVER_PAY, "min": float("inf")}},
        {"ats": "lever", "salary": {**LEVER_PAY, "min": 2**53}},
        {"ats": "lever", "salary": {"interval": "per-month-salary", "min": 123_456_789_012_345.55}},
        {"ats": "lever", "salary": SITE_PAY},
        {"ats": "lever", "salary": {**LEVER_PAY, "interval": "per-week-salary"}},
        {"source": "unknown", "job_type": "fulltime", "is_remote": True},
        [],
        None,
    ],
)
def test_unreliable_fields_give_no_evidence(metadata):
    """Leave inferred, malformed, unknown and conflicting values unread."""
    assert facts(metadata) == []


def test_caller_cannot_assert_provider_facts():
    """A caller may name a known board and use its vocabulary."""
    metadata = {"ats": "lever", "workplace_type": "remote", "is_remote": True, "salary": LEVER_PAY}
    assert extract("", metadata, metadata_origin="caller") == []


def test_lever_zero_lower_bound_keeps_a_real_ceiling(monkeypatch):
    """A positive maximum with a zero floor states only an upper limit."""
    pay = {"interval": "per-month-salary", "currency": "EUR", "min": 0, "max": 880.50}
    posting = collect(monkeypatch, "lever", [{"id": "27", "text": "Florist", "salaryRange": pay}])
    (salary,) = facts(posting["metadata"])
    assert json.loads(salary["excerpt"]) == pay
    assert salary["value"] == {
        "min": None,
        "max": 880.50,
        "annual_min": None,
        "annual_max": 10_566,
        "period": "month",
        "currency": "EUR",
    }


def test_salary_periods_and_open_bounds():
    """Monthly pay uses twelve months. Hourly pay leaves annual amounts unknown."""
    lever = {"min": 600.54, "interval": "per-month-salary", "currency": "eur"}
    (monthly,) = facts(
        feeds.normalize_posting({"metadata": {"ats": "lever", "salary_range": lever}})["metadata"]
    )
    assert monthly["field"] == "salary" and json.loads(monthly["excerpt"]) == lever
    assert monthly["value"] == {
        "min": 600.54,
        "max": None,
        "currency": "EUR",
        "period": "month",
        "annual_min": 7206.48,
        "annual_max": None,
    }
    part = {
        "compensationType": "Salary",
        "interval": "1 HOUR",
        "maxValue": 24,
        "currencyCode": "EUR",
    }
    ashby = {"ats": "ashby", "compensation": {"summaryComponents": [part]}}
    (hourly,) = facts(feeds.normalize_posting({"metadata": ashby})["metadata"])
    assert hourly["field"] == "salary.summaryComponents" and json.loads(hourly["excerpt"]) == part
    assert hourly["value"] == {
        "min": None,
        "max": 24,
        "currency": "EUR",
        "period": "hour",
        "annual_min": None,
        "annual_max": None,
    }


def test_salary_uses_the_stated_currency_and_precision():
    """Keep high nominal amounts in other currencies and fractional hourly rates."""
    component = {
        "compensationType": "Salary",
        "interval": "1 YEAR",
        "minValue": 4_000_000,
        "maxValue": 6_000_000,
        "currencyCode": "JPY",
    }
    (pay,) = facts({"ats": "ashby", "salary": {"summaryComponents": [component]}})
    assert pay["value"]["annual_min"] == 4_000_000 and pay["value"]["annual_max"] == 6_000_000
    assert pay["value"]["currency"] == "JPY"
    (rate,) = facts({"ats": "lever", "salary": {"interval": "per-hour-wage", "min": 15.375}})
    assert rate["value"]["min"] == 15.375 and rate["value"]["currency"] is None


def test_list_keeps_multiple_employment_types_in_metadata(client, monkeypatch):
    """JSON-LD accepts several employment types. The list's job_type is a string."""

    async def read(url, discovery):
        """Read a synthetic page in place of the provider request."""
        return structured_posting(
            '<script type="application/ld+json">'
            '{"@type":"JobPosting","description":"Pflegefachkraft für die Tagespflege",'
            '"employmentType":["FULL_TIME","PART_TIME"]}</script>'
        )

    monkeypatch.setattr("chai.jobs.fetching.read_posting", read)
    job = client.post("/api/v1/jobs", json={"url": URL}).json()
    summary = client.get("/api/v1/jobs").json()["items"][0]
    assert summary["metadata"]["job_type"] == ["FULL_TIME", "PART_TIME"]
    assert summary["job_type"] == job["job_type"] == "full_or_part_time"
    assert "evidence" not in summary["signals"]
    assert [item["value"] for item in job["signals"]["evidence"]] == ["full_time", "part_time"]


@pytest.mark.parametrize(
    ("board", "body", "expected"),
    [
        (
            "lever",
            {
                "text": "Bookkeeper",
                "descriptionPlain": "Maintain records",
                "workplaceType": "hybrid",
                "categories": {"commitment": "Full-time"},
            },
            ["hybrid", "full_time"],
        ),
        (
            "ashby",
            {
                "jobs": [
                    {
                        "id": "27",
                        "title": "Translator",
                        "descriptionPlain": "Translate reports",
                        "employmentType": "PartTime",
                        "isRemote": True,
                        "workplaceType": "Remote",
                    }
                ]
            },
            ["remote", "part_time", "unknown"],
        ),
    ],
)
def test_full_jobs_over_rest_and_mcp(client, agent_token, monkeypatch, board, body, expected):
    """URL imports return the provider's facts. Metadata corrections remove them."""

    async def read(url, discovery):
        """Parse a synthetic ATS response with the URL import reader."""
        return ats_posting(board, json.dumps(body), "27")

    monkeypatch.setattr("chai.jobs.fetching.read_posting", read)
    mcp = McpClient(client, agent_token)
    created = client.post("/api/v1/jobs", json={"url": URL}).json()
    job_id = created["id"]
    path = f"/api/v1/jobs/{job_id}"
    detail = client.get(path).json()
    batch = client.get("/api/v1/jobs/batch", params={"ids": job_id}).json()["items"][0]
    read_back, error = mcp.call("jobs_get", {"ids": [job_id]})
    assert error is None
    for job in (created, detail, batch, read_back["items"][0]):
        assert "metadata_origin" not in job
        evidence = job["signals"]["evidence"]
        assert [item["value"] for item in evidence] == expected
        assert all(item["disputed"] is False for item in evidence)

    updated = client.patch(
        path,
        json={
            "expected_version": created["version"],
            "metadata": {**created["metadata"], "job_type": "INTERN"},
        },
    ).json()
    assert "evidence" not in updated["signals"] and "metadata_origin" not in updated
    assert client.get(path).json()["signals"]["evidence"] == []
    read_back, error = mcp.call("jobs_get", {"ids": [job_id]})
    assert error is None and "evidence" not in read_back["items"][0]["signals"]

    patch = {"expected_version": updated["version"], "location": "Berlin"}
    assert "evidence" not in client.patch(path, json=patch).json()["signals"]
    place, country = client.get(path).json()["signals"]["evidence"]
    assert place["value"] == {"name": "berlin", "alias_of": None}
    assert place["span"] == [0, 6] and country["value"] == "DE"
    read_back, error = mcp.call("jobs_get", {"ids": [job_id]})
    assert error is None
    assert read_back["items"][0]["signals"]["evidence"] == [
        {**place, "value": {"name": "berlin"}},
        country,
    ]


def test_rest_keeps_open_bounds_and_mcp_compacts_them(app, client, agent_token):
    """The compact result omits unknown limits but preserves the explicit false flag."""
    job = app.state.workspace.ingest_job(
        {"posting": "Paketdienst", "metadata": {"ats": "lever", "salary": LEVER_PAY}},
        metadata_origin="provider",
    )
    detail = client.get(f"/api/v1/jobs/{job['id']}").json()
    (rest,) = detail["signals"]["evidence"]
    assert rest["value"]["max"] is None and rest["value"]["annual_max"] is None
    assert rest["value"]["annual_min"] == 38_000
    assert rest.pop("disputed") is False
    assert Evidence.model_validate(rest).disputed is False
    batch, error = McpClient(client, agent_token).call("jobs_get", {"ids": [job["id"]]})
    assert error is None
    (compact,) = batch["items"][0]["signals"]["evidence"]
    assert compact["disputed"] is False
    assert compact["value"] == {
        "min": 38_000,
        "annual_min": 38_000,
        "currency": "EUR",
        "period": "year",
    }

    path = f"/api/v1/jobs/{job['id']}"
    patch = {"expected_version": job["version"], "posting": "Paketdienst. Gehalt bis 3.000 €."}
    assert client.patch(path, json=patch).status_code == 200
    assert client.get(path).json()["signals"]["evidence"] == [{**rest, "disputed": False}]
    batch, error = McpClient(client, agent_token).call("jobs_get", {"ids": [job["id"]]})
    assert error is None and batch["items"][0]["signals"]["evidence"] == [compact]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (
            {"ats": "ashby", "workplace_type": "OnSite", "is_remote": 1},
            {"ats": "ashby", "workplace_type": "OnSite", "is_remote": True},
        ),
        (
            {"ats": "lever", "salary": {"interval": "per-month-salary", "min": 0, "max": 880.50}},
            {
                "ats": "lever",
                "salary": {"interval": "per-month-salary", "min": False, "max": 880.50},
            },
        ),
    ],
)
def test_refresh_distinguishes_numbers_from_flags(workspace, before, after):
    """A boolean and the corresponding number have different meanings in provider fields."""
    data = {"url": URL, "posting": "Verkauf", "metadata": before}
    original = workspace.ingest_job(data, metadata_origin="provider")
    assert original["signals"]["evidence"]
    changed = workspace.ingest_job({**data, "metadata": after}, metadata_origin="provider")
    assert changed["version"] == original["version"] + 1
    assert changed["signals"]["evidence"] == []
    restored = workspace.ingest_job(data, metadata_origin="provider")
    assert restored["version"] == changed["version"] + 1
    assert restored["signals"]["evidence"] == original["signals"]["evidence"]


def test_metadata_edits_distinguish_flags_but_ignore_json_layout(workspace):
    """Only a change to the metadata's contents transfers ownership to the caller."""
    metadata = {"is_remote": 1, "ats": "ashby", "workplace_type": "OnSite"}
    data = {"url": URL, "posting": "Verkauf", "metadata": metadata}
    job = workspace.ingest_job(data, metadata_origin="provider")
    job_id, version = job["id"], job["version"]
    workspace.db.execute(
        "UPDATE jobs SET metadata=? WHERE id=?", (json.dumps(metadata, indent=2), job_id)
    )
    reordered = dict(reversed(metadata.items()))
    assert workspace.ingest_job({**data, "metadata": reordered})["version"] == version
    patch = {"expected_version": version, "metadata": reordered}
    assert workspace.update_job(job_id, patch)["version"] == version
    assert origin(workspace, job_id) == "provider"
    assert workspace.get_job(job_id)["signals"]["evidence"][0]["value"] == "onsite"

    patch["metadata"]["is_remote"] = True
    corrected = workspace.update_job(job_id, patch)
    assert corrected["version"] == version + 1
    assert corrected["metadata"]["is_remote"] is True
    assert origin(workspace, job_id) == "caller"
    assert workspace.get_job(job_id)["signals"]["evidence"] == []


def test_refresh_and_backfill_use_the_current_origin_and_fields(workspace):
    """Provider refresh and location edits recompute facts and backfill does so once."""
    data = {
        "url": URL,
        "posting": "Kundenberatung",
        "metadata": {"source": "arbeitnow", "is_remote": True},
    }
    assert workspace.ingest_job(data)["signals"]["evidence"] == []
    data["metadata"]["job_type"] = "parttime"
    job = workspace.ingest_job(data, metadata_origin="provider")
    evidence = job["signals"]["evidence"]
    assert [item["value"] for item in evidence] == ["remote", "part_time", "unknown"]
    patch = {"expected_version": job["version"], "location": "Frankfurt a.M."}
    workspace.update_job(job["id"], patch)
    evidence = workspace.get_job(job["id"])["signals"]["evidence"]
    assert [item["value"] for item in evidence] == [
        "remote",
        "part_time",
        {"name": "frankfurt a m", "alias_of": "frankfurt am main"},
        "DE",
        "unknown",
    ]
    patch = {
        "expected_version": workspace.get_job(job["id"])["version"],
        "posting": "Homeoffice möglich.",
    }
    workspace.update_job(job["id"], patch)
    evidence = workspace.get_job(job["id"])["signals"]["evidence"]
    assert [item["value"] for item in evidence[-2:]] == ["DE", "unknown"]
    workspace.db.execute("UPDATE job_signals SET format=0,evidence='[]'")
    assert workspace.signals.backfill() == {"text": 1, "duplicates": 0}
    assert workspace.db.one("SELECT format FROM job_signals")["format"] == FORMAT
    assert workspace.get_job(job["id"])["signals"]["evidence"] == evidence
    assert workspace.signals.backfill() == {"text": 0, "duplicates": 0}


def test_jobs_are_visible_while_their_evidence_waits_for_refresh(workspace):
    """The first list need not wait for even one batch of the background rebuild."""
    workspace.ingest_job({"posting": "German B2 is required."})
    seed_large(workspace, jobs=400, applications=0)
    seed_signals(workspace)
    workspace.db.execute("UPDATE job_signals SET format=0")
    PreferencesService(workspace).update_settings(
        {"expected_version": 0, "spoken_languages": ["en"]}
    )
    with workspace.db.lock:
        thread = workspace.warm_duplicates()
        visible = workspace.list_jobs(hide_unspoken_required=True)
        needs_german = workspace.list_jobs(requires="de")["total"]
        needs_language = workspace.list_jobs(signal="language_required")["total"]
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert visible["total"] == 401 and visible["unspoken_required"]["count"] == 0
    assert all(job["signals"]["required"] == [] for job in visible["items"])
    assert needs_german == needs_language == 0
    refreshed = workspace.db.one("SELECT count(*) AS n FROM job_signals WHERE format=?", (FORMAT,))
    assert refreshed["n"] == 401
    assert workspace.list_jobs(hide_unspoken_required=True)["total"] == 401


def test_full_job_reads_evidence_from_the_same_version(workspace, monkeypatch):
    """A provider refresh during a read cannot add its facts to a caller's version."""
    data = {"url": URL, "posting": "Verkauf", "metadata": {"source": "arbeitnow"}}
    job = workspace.ingest_job(data)
    read = workspace.db.one

    def refresh_after_read(sql, params):
        """Let the provider update the job as soon as its current version is read."""
        row = read(sql, params)
        monkeypatch.setattr(workspace.db, "one", read)
        data["metadata"]["is_remote"] = True
        workspace.ingest_job(data, metadata_origin="provider")
        return row

    monkeypatch.setattr(workspace.db, "one", refresh_after_read)
    original = workspace.get_job(job["id"])
    assert original["version"] == job["version"] and original["signals"]["evidence"] == []
    assert workspace.get_job(job["id"])["signals"]["evidence"][0]["value"] == "remote"


def test_export_and_restore_preserve_evidence(workspace, tmp_path):
    """Snapshots preserve open salary bounds, location spans and the site's own fields."""
    job = workspace.ingest_job(
        {
            "title": "Junior Floristin",
            "posting": "2+ Jahre Erfahrung. Kein Homeoffice. Jahresgehalt bis 36.000 €. Keine Zeitarbeit!",
            "location": "Remote (Deutschland)",
            "metadata": {"ats": "lever", "salary": LEVER_PAY, "workplace_type": "onsite"},
        },
        metadata_origin="provider",
    )
    evidence = job["signals"]["evidence"]
    onsite, salary, country = evidence
    assert onsite["value"] == "onsite"
    assert salary["value"]["max"] is None
    assert not salary["disputed"] and country["value"] == "DE"
    backup = tmp_path / "backup.sqlite"
    workspace.db.backup(backup)
    workspace.update_job(
        job["id"],
        {
            "expected_version": job["version"],
            "metadata": {},
            "location": "",
            "title": "Floristin",
            "posting": "Floristin",
        },
    )
    assert workspace.get_job(job["id"])["signals"]["evidence"] == []
    restore_database(workspace, backup)
    assert workspace.get_job(job["id"])["signals"]["evidence"] == evidence
    records = json.loads("".join(export_records(workspace.db)))
    assert records["job_signals"][0]["evidence"] == evidence


def test_backfill_observes_corrections_and_deletions_before_its_write(workspace, monkeypatch):
    """A batch cannot restore provider facts replaced or removed before it gets the lock."""
    data = {"posting": "Verkauf", "metadata": {"source": "arbeitnow", "is_remote": True}}
    edited = workspace.ingest_job(data, metadata_origin="provider")
    deleted = workspace.ingest_job(data, metadata_origin="provider")
    workspace.db.execute("UPDATE job_signals SET format=0")
    transaction = workspace.db.transaction

    def change_then_write():
        """Let the changes commit just before the backfill starts its transaction."""
        monkeypatch.setattr(workspace.db, "transaction", transaction)
        workspace.update_job(edited["id"], {"expected_version": edited["version"], "metadata": {}})
        workspace.forget_job(deleted["id"], deleted["version"])
        return transaction()

    monkeypatch.setattr(workspace.db, "transaction", change_then_write)
    assert workspace.signals.backfill(duplicates=False)["text"] == 0
    assert workspace.get_job(edited["id"])["signals"]["evidence"] == []
