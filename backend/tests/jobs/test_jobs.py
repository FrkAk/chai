"""Jobs: triage and list filters before totals, identities across URLs, and merges."""

import pytest
from pydantic import ValidationError

from answers import answered, person_version
from chai.common import now
from chai.demo.postings import NOTHING_STATED
from chai.errors import DomainError
from chai.language_signals import primary_language, required_languages, spoken_codes
from chai.models import JobInput, JobJudge, JobPatch, JobQuery, JobResolve
from chai.web.interfaces.operation import without_empty
from jobs.test_verdicts import describe


def job(workspace, **updates):
    return workspace.ingest_job(
        {
            "url": "https://jobs.lever.co/example/abc-123",
            "title": "API engineer",
            "company": "Example",
            "posting": "Build Python APIs.",
            **updates,
        }
    )


def add(workspace, title):
    return job(workspace, title=title, url="https://example.test/jobs/" + title.replace(" ", "-"))


@pytest.mark.parametrize(
    "model,fields", [(JobInput, {}), (JobPatch, {"expected_version": 1}), (JobResolve, {})]
)
@pytest.mark.parametrize(
    "userinfo", [":sample", "", "user"], ids=["password-only", "empty", "username"]
)
def test_job_url_rejects_userinfo(model, fields, userinfo):
    """Reject explicit userinfo even when the username is empty."""
    with pytest.raises(ValidationError, match="without credentials"):
        model(url=f"https://{userinfo}@example.org/jobs", **fields)


@pytest.mark.parametrize("url", ["", "https://example.org/@team/jobs"], ids=["empty", "path"])
def test_job_url_accepts_optional_and_plain_links(url):
    """An at sign in the path is unrelated to credentials."""
    assert JobInput(url=url).url == url
    assert JobPatch(expected_version=1, url=url).url == url
    assert JobResolve(source_key="posting", url=url).url == url


@pytest.mark.parametrize(
    "link",
    [
        None,
        {"href": "https://example.org"},
        "http://BOARD.example.org:8080/apply",
        "file://jobs.example.org/apply",
        "https://name@jobs.example.org",
        "https://good.example.org\\.other.example.org/",
        "https://%65xample.org",
        "http://localhost",
        "http://printer.local",
        "http://router.home.arpa",
        "http://192.168.1.1",
        "http://[::1]",
        "http://127.1",
    ],
)
def test_a_second_link_needs_a_clear_host_outside_the_board(workspace, link):
    """The ad remains readable even when its second link cannot be used."""
    ad = job(workspace, url="https://board.example.org/1", raw={"job_url_direct": link})
    assert workspace.get_job(ad["id"])["employer_url"] == ""


def test_a_merged_job_takes_the_other_address_from_the_latest_listed_ad(workspace):
    """An older ad can be seen again or outlast the other board's ad."""
    first = "https://board.example.org/1"
    old = job(workspace, url=first, raw={"job_url_direct": "https://example.org/1"})
    other = job(
        workspace, url="https://other.example.org/2", raw={"job_url_direct": "http://example.org/2"}
    )
    merged = workspace.merge_jobs(other["id"], old["id"], other["version"], old["version"])
    assert merged["employer_url"] == "http://example.org/2"
    job(workspace, url=first, raw={"job_url_direct": " https://bücher.example.org/a b "})
    assert workspace.get_job(old["id"])["employer_url"] == "https://bücher.example.org/a%20b"
    workspace.db.execute("UPDATE postings SET unlisted_at=? WHERE url=?", (now(), first))
    assert workspace.get_job(old["id"])["employer_url"] == "http://example.org/2"
    workspace.db.execute("UPDATE postings SET unlisted_at=? WHERE job_id=?", (now(), old["id"]))
    assert workspace.get_job(old["id"])["employer_url"] == ""


def test_a_person_adds_a_job_with_a_title_or_a_text_alone(client):
    """A person can note a job before its text is there; nothing at all is refused."""
    added = client.post("/api/v1/jobs", json={"title": "Night baker"})
    assert added.status_code == 200
    assert (added.json()["title"], added.json()["needs_text"]) == ("Night baker", True)
    untitled = client.post("/api/v1/jobs", json={"posting": "We need one more hand at night."})
    assert untitled.status_code == 200
    refused = client.post("/api/v1/jobs", json={"title": " ", "company": "Example"})
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "job_content"


def test_a_source_never_adds_a_title_alone(workspace):
    """An automatic candidate without an address and a text is not archived."""
    with pytest.raises(DomainError, match="job URL"):
        workspace.ingest_job({"title": "Night baker"}, metadata_origin="provider")


def test_rejected_job_url_edit_preserves_stored_job(app, client):
    """Reject a password-only URL before changing the job or its version."""
    workspace = app.state.workspace
    original = job(workspace, url="https://example.org/original")
    response = client.patch(
        f"/api/v1/jobs/{original['id']}",
        json={"expected_version": original["version"], "url": "https://:sample@example.org/new"},
    )
    assert response.status_code == 422
    stored = workspace.get_job(original["id"])
    assert stored["url"] == original["url"]
    assert stored["version"] == original["version"]


def test_rest_triage_filters_before_totals_and_pagination(app, client):
    ws = app.state.workspace
    for title in ["C role", "A role", "B role"]:
        job = add(ws, title)
        if title != "B role":
            ws.set_triage(job["id"], "shortlisted", job["version"])
    result = client.get("/api/v1/jobs?triage=shortlisted&sort=title&limit=1&offset=1").json()
    assert result["total"] == 2 and result["items"][0]["title"] == "C role"
    assert client.get("/api/v1/jobs?queue=shortlist").status_code == 422
    job = result["items"][0]
    stale = client.post(
        "/api/v1/jobs/bulk",
        json={
            "action": "dismissed",
            "items": [{"id": job["id"], "expected_version": job["version"] + 1}],
        },
    ).json()
    assert stale["failed"] == 1
    assert client.get("/api/v1/jobs?triage=shortlisted").json()["total"] == 2


def test_completeness_and_active_filters_match_page_totals(app, client):
    workspace = app.state.workspace
    complete = job(workspace)
    incomplete = job(workspace, url="https://jobs.lever.co/example/missing-text", posting="   ")
    preview = job(
        workspace,
        url="https://jobs.lever.co/example/preview",
        posting="Python, SQL, cloud",
        metadata={"description_complete": False},
    )
    placeholder = job(workspace, url="https://jobs.lever.co/example/placeholder", posting=" — - … ")
    short = job(workspace, url="https://jobs.lever.co/example/short", posting="Build APIs.")
    non_latin = job(
        workspace, url="https://jobs.lever.co/example/non-latin", posting="開発者を募集"
    )
    missing_ids = {incomplete["id"], preview["id"], placeholder["id"]}
    missing = client.get("/api/v1/jobs?complete=false&limit=1").json()
    assert missing["total"] == 3
    assert missing["items"][0]["id"] in missing_ids
    assert not missing["items"][0]["complete"]
    assert client.get("/api/v1/jobs?complete=false&offset=3").json()["items"] == []
    present = client.get("/api/v1/jobs?complete=true").json()
    assert present["total"] == 3
    assert {row["id"] for row in present["items"]} == {complete["id"], short["id"], non_latin["id"]}
    for item in (complete, incomplete, preview, placeholder, short, non_latin):
        assert client.get(f"/api/v1/jobs/{item['id']}").json()["complete"] == (
            item["id"] not in missing_ids
        )
    assert client.get("/api/v1/jobs?complete=invalid").status_code == 422

    # Active means not dismissed; it matches the attention counts.
    workspace.set_triage(incomplete["id"], "shortlisted", incomplete["version"])
    workspace.set_triage(preview["id"], "dismissed", preview["version"])
    result = client.get("/api/v1/jobs?triage=active&complete=false").json()
    assert result["total"] == 2
    assert {row["triage"] for row in result["items"]} == {"new", "shortlisted"}
    assert client.get("/api/v1/jobs?triage=dismissed&complete=false").json()["total"] == 1


def test_list_filters_previews_and_a_stale_bulk_change(app, client):
    workspace = app.state.workspace
    first = job(
        workspace,
        posting="Detailed Python work. " * 2000,
        metadata={"source": "linkedin", "is_remote": True, "job_type": "fulltime"},
    )
    other = job(workspace, url="https://jobs.lever.co/example/second", company="Other")
    workspace.update_job(other["id"], {"expected_version": 1, "location": "London"})
    query = JobQuery(
        remote=True, source="linkedin", job_type="fulltime", created_since="2026-01-01"
    )
    page = workspace.list_jobs(**query.model_dump())
    assert page["total"] == 1 and page["items"][0]["complete"]
    assert "posting" not in page["items"][0] and len(page["items"][0]["posting_preview"]) == 240
    assert client.get("/api/v1/jobs?created_since=not-a-date").status_code == 422
    result = workspace.bulk_jobs(
        {
            "action": "shortlisted",
            "items": [
                {"id": first["id"], "expected_version": 1},
                {"id": other["id"], "expected_version": 1},
            ],
        }
    )
    assert result["succeeded"] == result["failed"] == 1
    assert result["items"][1]["error"]["status"] == 409


def test_source_identity_keeps_dismissal_across_url_changes_and_detects_conflicts(workspace):
    value = {"title": "Engineer", "posting": "Build APIs", "source_key": "rss:stable-guid"}
    first = workspace.ingest_job({**value, "url": "https://example.org/old"})
    dismissed = workspace.set_triage(first["id"], "dismissed", first["version"])
    refreshed = workspace.ingest_job({**value, "url": "https://example.org/new"})
    assert refreshed["id"] == first["id"] and refreshed["triage"] == "dismissed"
    assert workspace.db.one("SELECT count(*) n FROM postings")["n"] == 1
    assert workspace.ingest_job({"url": "https://example.org/old"})["id"] == first["id"]
    other = workspace.ingest_job({"url": "https://example.org/other"})
    with pytest.raises(DomainError) as error:
        workspace.ingest_job({**value, "url": "https://example.org/other"})
    assert error.value.code == "identity_conflict"
    assert set(error.value.details["job_ids"]) == {first["id"], other["id"]}
    # Merging is the owner's: the refusal says who acts, so an agent asks instead of trying.
    assert "the owner merges the verified duplicates in the dashboard" in error.value.message
    with pytest.raises(DomainError) as error:
        workspace.update_job(
            other["id"], {"expected_version": other["version"], "url": "https://example.org/new"}
        )
    assert error.value.code == "identity_conflict"
    assert "the owner merges the verified duplicates in the dashboard" in error.value.message
    workspace.merge_jobs(
        other["id"], first["id"], other["version"], workspace.get_job(first["id"])["version"]
    )
    merged = workspace.ingest_job({**value, "url": "https://example.org/other"})
    assert merged["id"] == first["id"] and merged["triage"] == dismissed["triage"]
    workspace.forget_job(first["id"], workspace.get_job(first["id"])["version"])
    assert not workspace.db.all("SELECT * FROM job_identities")
    assert workspace.ingest_job(value)["id"] != first["id"]


def test_merge_cancels_old_work(workspace):
    source = job(workspace)
    target = job(workspace, url="https://jobs.lever.co/example/duplicate")
    workspace.db.execute(
        "INSERT INTO tasks(id,kind,job_id,state,next_run_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
        ("old-work", "collect", source["id"], "running", now(), now(), now()),
    )
    merged = workspace.merge_jobs(source["id"], target["id"], source["version"], target["version"])
    assert merged["id"] == target["id"]
    assert workspace.db.one("SELECT state FROM tasks WHERE id='old-work'")["state"] == "cancelled"


def test_ad_day_precedes_found_time_and_id_before_paging(workspace):
    """Missing, impossible and future publication days fall back to the day found."""
    rows = [
        ("Baker", "10T11", None),
        ("Nurse", "10T10", "2026-02-30"),
        ("Welder", "10T09", "2027-01-01"),
        ("Editor", "10T08", "2026-12-10"),
        ("Florist", "10T12", "2026-12-09"),
        ("Painter", "09T11", "2026-12-09"),
        ("Pilot", "10T13", "2026-11-01"),
        ("Diver", "10T13", "2026-11-01"),
    ]
    expected = []
    for title, found, posted in rows:
        record = job(
            workspace,
            title=title,
            url=f"https://example.org/{title}",
            metadata={"date_posted": posted} if posted else {},
        )
        expected.append(record["id"])
        workspace.db.execute(
            "UPDATE jobs SET created_at=? WHERE id=?",
            (f"2026-12-{found}:00:00.000000+00:00", record["id"]),
        )
    expected[-2:] = sorted(expected[-2:])
    assert [
        item["id"]
        for offset in (0, 5)
        for item in workspace.list_jobs(sort="newest", limit=5, offset=offset)["items"]
    ] == expected
    assert [item["id"] for item in workspace.list_jobs(sort="oldest")["items"]] == expected[::-1]
    assert [item["id"] for item in workspace.list_jobs(q="Example")["items"]] == expected


def test_filters_use_only_stated_undisputed_facts(workspace):
    """The normalized filters use the detail's evidence while raw filters keep their values."""
    workspace.ingest_job(
        {
            "title": "Translator",
            "posting": "Homeoffice möglich. Stundenlohn: 20 €.",
            "metadata": {"extraction": "jobposting-jsonld", "job_type": ["FULL_TIME", "PART_TIME"]},
        },
        metadata_origin="provider",
    )
    job(
        workspace,
        title="Mechanic",
        posting="Präsenzpflicht. Keine Teilzeit. 12 €/Std. 13 €/Std. Stundenlohn: 14 €.",
        metadata={"is_remote": False, "job_type": "temporary"},
    )
    workspace.ingest_job({"title": "Painter", "posting": "This role is not remote."})
    workspace.ingest_job(
        {"title": "Dentist", "posting": "Remote in Austria. This role is not remote."}
    )
    workspace.ingest_job({"title": "Driver", "posting": "Deliver groceries."})

    def titles(**filters):
        """Return each matching job once in title order."""
        return [row["title"] for row in workspace.list_jobs(sort="title", **filters)["items"]]

    assert titles(work_mode="remote_or_hybrid") == titles(work_mode="onsite") == []
    assert len(titles(work_mode="unknown")) == 5
    assert len(titles(employment="unknown")) == 4
    assert len(titles(only_with_pay="unknown")) == 5
    assert titles(employment="part_time") == titles(employment="full_time") == ["Translator"]
    assert titles(only_with_pay=True) == []
    assert titles(remote=False, job_type="temporary") == ["Mechanic"]
    assert titles(remote=False, employment="part_time") == []
    assert len(titles(only_with_pay=False)) == 5


def test_site_fields_take_priority_and_an_edit_expires_only_the_checks_fields(app):
    """The site gives a work place. Only the current check gives contract and pay."""
    ws = app.state.workspace
    describe(app.state.preferences, "looking_for", 0, ["Day shifts"])
    row = ws.ingest_job(
        {
            "title": "Baker",
            "posting": "Day shifts.",
            "metadata": {"ats": "lever", "workplace_type": "onsite"},
        },
        metadata_origin="provider",
    )
    ad = NOTHING_STATED | {
        "home_office": {"value": "some_days", "quote": ""},
        "contract": {"value": "permanent", "quote": ""},
        "pay": {"from": 16, "to": None, "per": "hour", "currency": "EUR", "quote": ""},
        "languages": [{"language": "French", "need": "required", "level": None, "quote": ""}],
    }
    item = answered("maybe", ad=ad) | {"job_id": row["id"], "content_version": 1}
    assert (
        ws.judge_jobs(JobJudge(person_version=person_version(ws), items=[item]))["succeeded"] == 1
    )
    assert ws.list_jobs(work_mode="remote_or_hybrid")["total"] == 0
    assert (
        ws.list_jobs(work_mode="onsite", employment="permanent", only_with_pay=True, requires="fr")[
            "total"
        ]
        == 1
    )
    ws.update_job(row["id"], {"expected_version": row["version"], "posting": "Evenings."})
    assert (
        ws.list_jobs(
            work_mode="onsite", employment="unknown", only_with_pay="unknown", requires="unknown"
        )["total"]
        == 1
    )
    assert ws.get_job(row["id"])["signals"]["required"] == []


def test_checked_hours_follow_site_hours_in_filters_and_job_details(app, owner_token, mcp):
    """Either schedule matches both filters, and missing hours stay readable and countable."""
    ws = app.state.workspace
    describe(app.state.preferences, "looking_for", 0, ["Day shifts"])
    ids = {}
    items = []
    offered = {"value": "full_or_part_time", "quote": "Vollzeit oder Teilzeit"}
    for title, posting, hours, metadata in (
        ("Either", "Vollzeit oder Teilzeit", offered, {}),
        (
            "Site first",
            "Vollzeit oder Teilzeit",
            offered,
            {"source": "arbeitnow", "job_type": "parttime"},
        ),
        ("Part time", "30 Stunden pro Woche", {"value": "part_time", "quote": "30 Stunden"}, {}),
        ("Not said", "Plan day shifts.", {"value": "not_said", "quote": ""}, {}),
        ("Older answer", "Plan day shifts.", None, {}),
    ):
        row = ws.ingest_job(
            {
                "title": title,
                "posting": posting,
                "metadata": metadata,
            },
            metadata_origin="provider",
        )
        ids[title] = row["id"]
        ad = NOTHING_STATED | ({"hours": hours} if hours is not None else {})
        items.append(answered("maybe", ad=ad) | {"job_id": row["id"], "content_version": 1})
    result, error = mcp.call("jobs_judge", {"person_version": person_version(ws), "items": items})
    assert error is None and result["succeeded"] == len(items)

    detail = mcp.client.get(f"/api/v1/jobs/{ids['Either']}", headers=owner_token["headers"]).json()
    assert detail["verdict"]["ad"]["hours"] == offered
    batch, error = mcp.call("jobs_get", {"ids": [ids["Either"], ids["Older answer"]]})
    assert error is None
    ads = {row["title"]: row["verdict"]["ad"] for row in batch["items"]}
    assert ads["Either"]["hours"] == offered
    assert "hours" not in ads["Older answer"]

    def filtered(value):
        """Return the matching titles and any counts of missing details."""
        page = ws.list_jobs(employment=value, include_counts=True)
        return {row["title"] for row in page["items"]}, page.get("unknown_fields", [])

    assert filtered("full_time") == ({"Either"}, [{"fields": ["employment"], "count": 2}])
    assert filtered("part_time")[0] == {"Either", "Part time", "Site first"}
    assert filtered("unknown")[0] == {"Not said", "Older answer"}


def test_a_short_name_in_an_old_answer_is_not_a_tag(app):
    """A name outside the old lookup cannot become a code just by its length."""
    ws = app.state.workspace
    describe(ws.preferences, "looking_for", 0, ["Day shifts"])
    row = ws.ingest_job({"title": "Baker", "posting": "Any language."})
    language = {"language": "Any", "need": "required", "level": None, "quote": "Any language"}
    ad = NOTHING_STATED | {"languages": [language]}
    item = answered("maybe", ad=ad) | {"job_id": row["id"], "content_version": 1}
    assert (
        ws.judge_jobs(JobJudge(person_version=person_version(ws), items=[item]))["succeeded"] == 1
    )
    assert ws.get_job(row["id"])["signals"]["required"] == []


def test_standard_tags_match_profile_codes():
    """Regional, bibliographic and superseded codes all match their preferred language."""
    for tags in (
        "en eng",
        "de deu ger",
        "fr fra fre",
        "zh zho chi",
        "es spa",
        "pt por",
        "it ita",
        "nl nld dut",
        "el ell gre",
        "cs ces cze",
        "cy cym wel",
        "tr tur",
        "ja jpn",
        "ko kor",
        "ar ara",
        "hi hin",
        "sw swa",
        "he heb iw",
        "id ind in",
        "ro ron rum mo",
        "tl fil tgl",
    ):
        profile, *others = tags.split()
        expected = spoken_codes([profile])
        assert expected and "" not in expected
        for tag in others:
            assert {primary_language(tag.upper())} == expected
            row = {"tag": tag, "choice": 1, "need": "required", "quote": "Required"}
            assert required_languages({"languages": [row]}, quoted=True) == [list(expected)]
    for tag in ("", "zzz", "und", "de-", "fr-!", "en_US", "not a tag"):
        assert not primary_language(tag)


def test_aliases_match_the_language_in_profile(app, mcp, owner_token):
    """The check keeps its tags while the list and saved filters share one code."""
    ws = app.state.workspace
    describe(ws.preferences, "looking_for", 0, ["Day shifts"])
    ws.preferences.update_settings({"expected_version": 0, "spoken_languages": ["tl"]})
    quote = "Filipino required."
    job = ws.ingest_job({"title": "Writer", "posting": quote})
    written = [{"tag": tag, "quote": quote} for tag in ("fil-PH", "tl")]
    need = {"language": "Filipino", "need": "required", "level": None, "choice": 1}
    ad = NOTHING_STATED | {"written_in": written, "languages": [need | written[0]]}
    answer = answered("maybe", ad=ad) | {"job_id": job["id"], "content_version": 1}
    _, error = mcp.call("jobs_judge", {"person_version": person_version(ws), "items": [answer]})
    assert error is None
    filters = {
        "posting_language": "tgl",
        "requires": "tl",
        "hide_unspoken_required": True,
        "include_facets": True,
    }
    page, error = mcp.call("jobs_list", filters)
    assert error is None and page["total"] == 1
    assert page["facets"]["posting_languages"] == page["facets"]["required_languages"] == ["fil"]
    assert page["unspoken_required"]["count"] == 0
    response = mcp.client.get("/api/v1/jobs", headers=owner_token["headers"], params=filters)
    assert response.json()["items"][0]["signals"]["required"] == [["fil"]]
    assert ws.get_job(job["id"])["verdict"]["ad"]["written_in"] == written
    ws.preferences.update_settings({"expected_version": 1, "spoken_languages": ["fr"]})
    assert ws.get_job(job["id"])["verdict"]["outdated"]


def test_one_language_of_each_quoted_choice_is_enough(app, mcp, owner_token):
    """The list, the count and an edit of spoken languages use the same alternatives."""
    ws = app.state.workspace
    describe(ws.preferences, "looking_for", 0, ["Day shifts"])
    ws.preferences.update_settings({"expected_version": 0, "spoken_languages": ["pt"]})
    either = "English or Portuguese"
    english = {"language": "English", "quote": either, "need": "required", "level": None}
    portuguese = english | {"language": "Portuguese"}
    choices = [english | {"tag": "eng", "choice": 0}, portuguese | {"tag": "por-BR", "choice": 0}]
    german = english | {"language": "German", "quote": "German", "tag": "de", "choice": 1}
    items = []
    for title, languages in (
        ("Either", [*choices, german | {"need": "welcome"}]),
        ("Both", [*choices, german]),
        ("Old", [english, portuguese]),
        ("Not quoted", [german | {"quote": "Not in the ad"}]),
        ("Incomplete", [german, english | {"tag": "", "choice": 1}]),
        ("Unreadable", [german, english | {"tag": "zzz", "choice": 1}]),
    ):
        row = ws.ingest_job({"title": title, "posting": f"{either}. German."})
        ad = NOTHING_STATED | {"languages": languages}
        items.append(answered("maybe", ad=ad) | {"job_id": row["id"], "content_version": 1})
    result, error = mcp.call("jobs_judge", {"person_version": person_version(ws), "items": items})
    assert error is None and result["succeeded"] == len(items)
    filters = {"hide_unspoken_required": True, "sort": "best", "include_counts": True}
    page, error = mcp.call("jobs_list", filters)
    assert error is None
    assert {row["title"] for row in page["items"]} == {
        "Either",
        "Old",
        "Not quoted",
        "Incomplete",
        "Unreadable",
    }
    assert page["counts"]["new"] == 5 and page["unspoken_required"]["count"] == 1
    response = mcp.client.get(
        "/api/v1/jobs", headers=owner_token["headers"], params={"requires": "pt-PT"}
    )
    matches = {row["title"]: row["signals"]["required"] for row in response.json()["items"]}
    assert matches == {
        "Either": [["en", "pt"]],
        "Both": [["en", "pt"], ["de"]],
        "Old": [["en"], ["pt"]],
    }
    ws.preferences.update_settings({"expected_version": 1, "spoken_languages": ["en"]})
    assert not ws.get_job(items[0]["job_id"])["verdict"]["outdated"]
    ws.preferences.update_settings({"expected_version": 2, "spoken_languages": ["fr"]})
    assert ws.get_job(items[0]["job_id"])["verdict"]["outdated"]
    ws.preferences.update_settings({"expected_version": 3, "spoken_languages": []})
    assert ws.list_jobs(**filters)["total"] == len(items)


def test_evidence_filters_precede_counts_facets_languages_and_paging(app, owner_token, mcp):
    """REST and MCP count the same filtered jobs, including those hidden by language."""
    workspace = app.state.workspace
    app.state.preferences.update_settings({"expected_version": 0, "spoken_languages": ["en"]})
    describe(app.state.preferences, "looking_for", 0, ["Day shifts"])
    offer = "Fully remote. Full time. Salary: €60,000 per year."
    german = " Fluent German is required."
    for title, posting in (
        ("Accountant", "Check invoices."),
        ("Actor", "Full time. Salary: €60,000 per year." + german),
        ("Baker", offer),
        ("Clerk", "Fully remote. Full time." + german),
        ("Designer", offer + german),
        ("Editor", offer),
        ("Farmer", "Fully remote. Salary: €60,000 per year." + german),
    ):
        row = workspace.ingest_job(
            {
                "title": title,
                "company": title,
                "posting": posting,
                "metadata": {"source": "arbeitnow", "job_type": "fulltime"}
                if "Full time" in posting
                else {},
            },
            metadata_origin="provider",
        )
        if title in {"Baker", "Designer", "Editor"}:
            ad = NOTHING_STATED | {
                "home_office": {"value": "full", "quote": "Fully remote."},
                "pay": {
                    "from": 60000,
                    "to": None,
                    "currency": "EUR",
                    "per": "year",
                    "quote": "€60,000",
                },
                "languages": [
                    {
                        "language": "Deutsch",
                        "need": "required" if title == "Designer" else "welcome",
                        "quote": "Fluent German is required.",
                        "level": None,
                    }
                ],
            }
            item = answered("maybe", ad=ad) | {"job_id": row["id"], "content_version": 1}
            assert (
                workspace.judge_jobs(
                    JobJudge(person_version=person_version(workspace), items=[item])
                )["succeeded"]
                == 1
            )
    assert workspace.list_jobs(requires="de")["total"] == 1
    assert workspace.list_jobs(signal="language_required")["total"] == 1
    assert workspace.list_jobs(requires="unknown")["total"] == 6
    filters = {
        "work_mode": "remote_or_hybrid",
        "employment": "full_time",
        "only_with_pay": True,
        "hide_unspoken_required": True,
        "include_counts": True,
        "include_facets": True,
        "sort": "title",
        "limit": 1,
        "offset": 1,
    }
    response = mcp.client.get("/api/v1/jobs", params=filters, headers=owner_token["headers"])
    assert response.status_code == 200, response.text
    page = response.json()
    assert [row["title"] for row in page["items"]] == ["Editor"]
    assert page["total"] == page["counts"]["new"] == page["counts"]["verdicts"]["relevant"] == 2
    assert page["facets"]["companies"] == ["Baker", "Editor"]
    assert page["unspoken_required"]["count"] == 1
    # Every missing combination leads to exactly that many ads, without
    # losing other filters or including a job twice.
    shown = set()
    for choice in page["unknown_fields"]:
        query = filters | dict.fromkeys(choice["fields"], "unknown")
        rows = workspace.list_jobs(**{**query, "limit": 20, "offset": 0})["items"]
        assert len(rows) == choice["count"]
        assert shown.isdisjoint(row["title"] for row in rows)
        shown.update(row["title"] for row in rows)
    assert shown == {"Accountant", "Actor", "Clerk", "Farmer"}
    listed, error = mcp.call("jobs_list", filters)
    assert error is None and listed == without_empty(page)


def test_the_ad_host_in_another_alphabet_is_still_the_same_host(workspace):
    """The second link spells the same name as a browser would show."""
    ad = job(
        workspace,
        url="https://bücher.example.org/1",
        raw={"job_url_direct": "https://xn--bcher-kva.example.org/apply"},
    )
    assert workspace.get_job(ad["id"])["employer_url"] == ""


@pytest.mark.parametrize(
    ("zone", "given", "kind", "at"),
    [
        ("Europe/Berlin", {"date_posted": "2026-12-22"}, "posted", "2026-12-22"),
        ("America/New_York", {"date_posted": "2026-12-22"}, "found", None),
        (
            "Europe/Berlin",
            {"published_at": "2026-02-29T11:00:00Z", "date_posted": "2026-12-22"},
            "posted",
            "2026-12-22",
        ),
        (
            "Europe/Berlin",
            {"published_at": "2026-12-21T23:10:00Z", "date_posted": "2026-12-21"},
            "posted",
            "2026-12-21T23:10:00Z",
        ),
        ("Europe/Berlin", {"date_posted": None}, "found", None),
        ("Europe/Berlin", {"date_posted": "soon"}, "found", None),
        ("Europe/Berlin", {"date_posted": "2026-02-30"}, "found", None),
        ("America/New_York", {"source": "indeed"}, "found", None),
        ("America/New_York", {"source": "linkedin"}, "found", None),
    ],
)
def test_a_search_has_only_the_day_found_without_a_valid_publication(
    workspace, zone, given, kind, at
):
    """Use the person's day for a moment, including when both dates are given."""
    from zoneinfo import ZoneInfo

    from chai.dates import day_zone

    found = "2026-12-21T23:30:00Z"
    ad = job(workspace, metadata=given)
    workspace.db.execute("UPDATE jobs SET created_at=? WHERE id=?", (found, ad["id"]))
    workspace.db.execute("UPDATE postings SET first_seen_at=? WHERE job_id=?", (found, ad["id"]))
    with day_zone.set(ZoneInfo(zone)):
        age = workspace.get_job(ad["id"])["ad_age"]
        said = {"undated": True} if not given.get("date_posted") else {}
        assert age == {"kind": kind, "at": at or found, "found_at": found} | said


def test_resolving_an_address_returns_the_same_dates(workspace):
    """The compact response used for a known URL also has the job's age."""
    from chai.web.responses import ResolvedJobs

    ad = job(workspace)
    resolved = workspace.resolve_jobs({"url": ad["url"]})
    assert ResolvedJobs.model_validate(resolved).items[0].ad_age.at == ad["created_at"]


def test_a_source_correcting_a_date_backwards_is_not_a_renewal(workspace):
    """The earliest day wins, even if it is only given on a later check."""
    ad = {"title": "Baker", "url": "https://example.org/1", "posting": "Make bread."}
    for day in ("2026-03-08", "2026-03-01"):
        stored = workspace.ingest_job(
            {**ad, "metadata": {"date_posted": day}}, metadata_origin="provider"
        )
    assert stored["ad_age"]["at"] == "2026-03-01"
    assert "renewed_at" not in stored["ad_age"]


def test_a_second_site_keeps_the_earliest_posted_day_in_both_orders(workspace):
    """The search, job page and automatic checks agree after the metadata changes."""
    from chai.jobs.groups import waiting_jobs

    for source, day in (("linkedin", "2026-03-01"), ("indeed", "2026-03-24")):
        stored = workspace.ingest_job(
            {
                "title": "Baker",
                "url": "https://example.org/1",
                "posting": "Make bread.",
                "source_key": source + ":123",
                "metadata": {"source": source, "date_posted": day},
            },
            metadata_origin="provider",
        )
    fresh = job(workspace, metadata={"date_posted": "2026-03-22"})
    assert len(stored["postings"]) == 2 and stored["ad_age"]["at"] == "2026-03-01"
    new, old = workspace.list_jobs(sort="newest")["items"]
    assert new["id"] == fresh["id"] and old["ad_age"] == stored["ad_age"]
    with workspace.db.connect() as conn:
        assert [row["id"] for row in waiting_jobs(conn, "2026-03-25")] == [fresh["id"]]


@pytest.mark.parametrize(
    ("source", "renewed"),
    [("indeed", "2026-03-09"), ("linkedin", "2026-03-09"), ("glassdoor", None)],
)
def test_a_day_counted_back_from_an_age_is_never_a_renewal(workspace, source, renewed):
    """Glassdoor says "1 day ago", which can name another day at the next look."""
    for day in ("2026-03-08", "2026-03-09"):
        stored = workspace.ingest_job(
            {
                "title": "Baker",
                "url": "https://example.org/1",
                "posting": "Make bread.",
                "metadata": {"source": source, "date_posted": day},
            },
            metadata_origin="provider",
        )
    assert stored["ad_age"]["at"] == "2026-03-08"
    assert stored["ad_age"].get("renewed_at") == renewed


def test_an_ad_has_no_date_only_if_no_posting_of_it_names_one(workspace):
    """A day after the ad was found is not its age, but the site did give a date."""
    for source, day in (("linkedin", "2099-01-01"), ("indeed", None)):
        stored = workspace.ingest_job(
            {
                "title": "Baker",
                "url": "https://example.org/1",
                "posting": "Make bread.",
                "source_key": source + ":123",
                "metadata": {"source": source, "date_posted": day},
            },
            metadata_origin="provider",
        )
        assert stored["ad_age"]["kind"] == "found" and "undated" not in stored["ad_age"]
    assert job(workspace)["ad_age"]["undated"]


@pytest.mark.parametrize(
    ("given", "at"),
    [
        ({"date_posted": "2026-03-20"}, "2026-03-20"),
        # Sent back with what the site had said beside it.
        ({"date_posted": "2026-03-20", "published_at": "2016-12-03T09:00:00Z"}, "2026-03-20"),
        # A correction of something else keeps the earliest day.
        ({"date_posted": "2016-12-03", "salary": {"min_amount": 10}}, "2016-12-03"),
        ({"salary": {"min_amount": 10}}, "2016-12-03T09:00:00Z"),
    ],
)
def test_a_corrected_date_wins_over_every_site(workspace, given, at):
    """The page, the order and the automatic checks use it, also after the next look."""
    from chai.jobs.groups import waiting_jobs

    def look(**metadata):
        """The site names these dates."""
        return workspace.ingest_job(
            {
                "title": "Baker",
                "url": "https://example.org/1",
                "posting": "Make bread.",
                "metadata": metadata,
            },
            metadata_origin="provider",
        )

    ad = look(date_posted="2016-12-03", published_at="2016-12-03T09:00:00Z")
    other = job(workspace, metadata={"date_posted": "2026-03-19"})
    workspace.update_job(ad["id"], JobPatch(expected_version=ad["version"], metadata=given))
    for _ in range(2):
        assert workspace.get_job(ad["id"])["ad_age"]["at"] == at
        first = workspace.list_jobs(sort="newest")["items"][0]
        corrected = at == "2026-03-20"
        assert first["id"] == (ad if corrected else other)["id"]
        with workspace.db.connect() as conn:
            waiting = [row["id"] for row in waiting_jobs(conn, "2026-03-25")]
        assert (ad["id"] in waiting) == corrected
        look(date_posted="2015-01-01" if corrected else "2026-03-24")


def test_a_likely_copy_is_a_new_ad_but_not_a_new_job(workspace):
    """The board did not have this ad before, but chai knew the job."""
    from chai.jobs.ad_age import ad_age

    ad = {
        "created_at": "2026-12-26T12:00:00+00:00",
        "metadata": {},
        "ad_dates": '[["2026-12-26T12:00:00+00:00",0,"2026-12-24T12:00:00+00:00",null,null]]',
    }
    new = ad_age({**ad, "signals": {"duplicate": None}})
    copy = ad_age({**ad, "signals": {"duplicate": {"job_id": "earlier"}}})
    assert (new["kind"], copy["kind"]) == ("new_since", "found")
