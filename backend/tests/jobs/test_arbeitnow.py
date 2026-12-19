"""Arbeitnow: the German jobs of the board's newest pages, through the gate, never unlisted."""

import json
from pathlib import Path

import httpx
import pytest

from chai.errors import DomainError
from chai.jobs.collectors.arbeitnow import collect, in_germany
from chai.jobs.discovery import SourceCreate, SourceTest
from chai.jobs.discovery.visible import html_text
from discovery_fixtures import mock_http, open_gate, patch_discovery
from jobs.test_matching_queue import clock, judge, runner, take, ws  # noqa: F401

API = "https://www.arbeitnow.com/api/job-board-api"
HOME = "https://www.arbeitnow.com"
ENGLISH = HOME + "/english-speaking-jobs"
PAGE = json.loads((Path(__file__).parents[1] / "fixtures" / "arbeitnow-page.json").read_text())
ROWS = PAGE["data"]
GERMAN = {
    "Platform Engineer (m/w/d)",  # Munich, on the German site
    "Data Analyst",  # Gilching: no country, on the German site
    "Site Reliability Engineer",  # "Munich, Germany" on the British site
    "ML Engineer",  # remote
}


def posted(slug, title, location, created_at):
    """A synthetic job of the German site."""
    return {
        **ROWS[0],
        "slug": slug,
        "title": title,
        "location": location,
        "url": f"https://www.arbeitnow.com/jobs/companies/example-gmbh/{slug}",
        "created_at": created_at,
    }


def board(pages, calls):
    """Answer ``?page=N`` with the rows of ``pages[N - 1]``; ``links.next`` always points on."""

    def send(request):
        calls.append(str(request.url))
        number = int(request.url.params["page"])
        rows = pages[number - 1] if number <= len(pages) else []
        links = {**PAGE["links"], "next": f"{API}?search=rotating&page={number + 1}"}
        return httpx.Response(200, json={**PAGE, "data": rows, "links": links})

    return send


def check(service, source):
    """Queue one check of ``source`` and run its task to the end."""
    queued = service.queue_collection(source["id"])
    service.run_task(service.claim_task("test", kind="collect"), "test")
    return service.get_task(queued["task_ids"][0])


def test_a_check_reads_the_newest_pages_and_never_unlists(collection, monkeypatch):
    """A check reads the first pages by number, keeps one job per slug and unlists none."""
    workspace, service = collection
    open_gate(service, "arbeitnow")
    calls = []
    berlin = posted("frontend-developer-berlin-10009", "Frontend Developer", "Berlin", 1797613000)
    pages = [ROWS, [berlin]]
    mock_http(monkeypatch, board(pages, calls))
    source = service.create_source(SourceCreate(name="Arbeitnow", kind="arbeitnow"))
    assert source["config"] == {
        "max_pages": 2,
        "visa_sponsorship": False,
        "url": "",
        "filters": source["filters"],
    }

    first = check(service, source)
    assert first["state"] == "succeeded", first
    # Pages are built from their number, never from links.next.
    assert calls == [f"{API}?page=1", f"{API}?page=2"]
    assert first["result"]["created"] == 5
    jobs = {job["title"]: job for job in workspace.list_jobs()["items"]}
    assert set(jobs) == GERMAN | {"Frontend Developer"}
    platform = workspace.get_job(jobs["Platform Engineer (m/w/d)"]["id"])
    assert platform["url"] == ROWS[0]["url"] and platform["company"] == "Example GmbH"
    assert platform["posting"].startswith("Synthetic posting for the Platform Engineer")
    assert jobs["Platform Engineer (m/w/d)"]["source"] == "arbeitnow"
    metadata = platform["metadata"]
    assert metadata["via"] == "arbeitnow" and metadata["attribution_url"] == ROWS[0]["url"]
    assert metadata["published_at"] == "2026-12-18T20:00:33Z"
    assert metadata["is_remote"] is False and metadata["job_type"] == "fulltime"
    # Only the newest pages were read: the run is partial.
    assert first["result"]["candidate_capped"] is True
    assert service.list_runs(source_id=source["id"])["items"][0]["partial"] is True

    # A new job pushes the Munich one to page 2: it stays one job.
    hamburg = posted("werkstudent-hamburg-10010", "Werkstudent Data", "Hamburg", 1797625000)
    pages[:] = [[hamburg, *ROWS[1:]], [ROWS[0], berlin]]
    second = check(service, source)["result"]
    assert (second["created"], second["existing"]) == (1, 5)
    assert workspace.list_jobs()["total"] == 6

    # A page that no longer shows a job says nothing about whether it is still listed.
    pages[:] = [[hamburg]]
    assert check(service, source)["state"] == "succeeded"
    assert (
        workspace.db.one("SELECT count(*) AS n FROM postings WHERE unlisted_at IS NOT NULL")["n"]
        == 0
    )


@pytest.fixture
def listing(ws, monkeypatch):  # noqa: F811
    """One ad whose description the board can change between visits."""
    service = ws.discovery
    patch_discovery(monkeypatch, "public_url", lambda url: url)
    open_gate(service, "arbeitnow")
    source = service.create_source(SourceCreate(name="Arbeitnow", kind="arbeitnow"))
    row = ROWS[0].copy()
    mock_http(monkeypatch, board([[row]], []))
    return source, row


def test_a_different_arbeitnow_link_costs_no_second_check(ws, runner, listing):  # noqa: F811
    """Only the text of the ad counts when the link at the end changes."""
    source, row = listing
    text = "Day shifts only."
    link = f"Find <a href='{HOME}'>Jobs in Germany</a> on Arbeitnow"
    row["description"] = f"<p>{text}</p><p>{link}</p>"
    assert check(ws.discovery, source)["result"]["created"] == 1
    (first,) = ws.list_jobs()["items"]
    job_id = first["id"]
    judge(ws, job_id)

    row["description"] = (
        f"{text}Find more <a href='{ENGLISH}'>English Speaking Jobs in Germany</a> on Arbeitnow"
    )
    assert check(ws.discovery, source)["result"]["existing"] == 1
    again = ws.get_job(job_id)
    assert again["content_version"] == 1
    assert again["version"] == first["version"]
    assert again["posting"] == text
    assert again["metadata"]["attribution_url"] == row["url"]
    assert not ws.db.all("SELECT 1 FROM events WHERE kind='job_refreshed'")
    assert take(ws, runner)["wait"] == "nothing_waiting"

    row["description"] = f"Night shifts only. {link}"
    assert check(ws.discovery, source)["result"]["existing"] == 1
    changed = take(ws, runner)["job"]
    assert changed["id"] == job_id and changed["recheck"]
    assert changed["content_version"] == 2 and changed["posting"] == "Night shifts only."


@pytest.mark.parametrize(
    "place", ["Frankfurt a. M.", "Halle (Saale)", "St. Lucia", "Frankfurt/Oder"]
)
def test_a_footer_can_name_the_place_of_the_job(place):
    """The end of the last sentence survives both forms, also without www and with a slash."""
    for link in (
        f"Find <a href='https://arbeitnow.com/'>Jobs in {place}</a> on Arbeitnow",
        f"Find more <a href='{ENGLISH}/'>English Speaking Jobs in {place}</a> on Arbeitnow",
    ):
        row = ROWS[0] | {"location": place, "description": "Work here." + link}
        [item] = collect(lambda url, row=row: json.dumps({"data": [row]}), html_text, {}, {})
        assert item["posting"] == "Work here."


def test_only_the_last_link_goes_even_if_the_ad_uses_the_same_words():
    """Keep earlier words when the footer names a country different from the ad's city."""
    footer = f"Find <a href='{HOME}'>Jobs in Switzerland</a> on Arbeitnow"
    text = f"{footer} and help us test the site"
    row = ROWS[0] | {"description": text + footer}
    [item] = collect(lambda url: json.dumps({"data": [row]}), html_text, {}, {})
    assert item["posting"] == html_text(text)


@pytest.mark.parametrize(
    "markup",
    [
        f"Find <a href='{HOME}/companies/example'>Jobs in Germany</a> on Arbeitnow",
        f"Find <a href='{ROWS[0]['url']}'>Jobs in Germany</a> on Arbeitnow",
        f"Find <a href='{HOME}/other'>Jobs in Germany</a> on Arbeitnow",
        f"Find <a href='{HOME}/?ref=example'>Jobs in Germany</a> on Arbeitnow",
        "Find <a href='https://arbeitnow.com.example.org'>Jobs in Germany</a> on Arbeitnow",
        f"Find <a href='{ENGLISH}'>Jobs in Germany</a> on Arbeitnow",
        f"Find more <a href='{HOME}'>English Speaking Jobs in Germany</a> on Arbeitnow",
        f"Read <a href='{HOME}'>Jobs in Germany</a> on Arbeitnow",
        f"We teach you to <a href='{HOME}'>Find Jobs in Germany</a> on Arbeitnow",
        f"We teach you to Find <a href='{HOME}'>Jobs in Germany</a> on Arbeitnow",
        f"Find <a href='{HOME}'>Jobs in Germany and book interviews</a> on Arbeitnow",
        f"Find <a href='{HOME}'>Jobs in Germany</a> on Arbeitnow and read them.",
    ],
)
def test_an_employers_words_and_other_links_stay(markup):
    """A link to the home page alone cannot identify the footer."""
    row = ROWS[0] | {"description": markup}
    [item] = collect(lambda url: json.dumps({"data": [row]}), html_text, {}, {})
    assert item["posting"] == html_text(markup)


@pytest.mark.parametrize(
    "markup",
    ["<strong>{}</strong>", "<a href='https://arbeitnow.com/companies/example'>{}</a>"],
)
def test_a_change_to_the_employers_last_sentence_counts(ws, runner, listing, markup):  # noqa: F811
    """A link to a company can carry a requirement that changes the answer."""
    source, row = listing
    for version, work in enumerate(("book interviews", "screen applications"), 1):
        row["description"] = "<p>Day shifts only.</p>We teach people how to " + markup.format(
            f"Find Jobs in Germany and {work} on Arbeitnow"
        )
        assert check(ws.discovery, source)["state"] == "succeeded"
        (job,) = ws.list_jobs()["items"]
        saved = ws.get_job(job["id"])
        assert saved["posting"] == html_text(row["description"])
        assert saved["content_version"] == version
        if version == 1:
            judge(ws, job["id"])
    changed = take(ws, runner)["job"]
    assert changed["id"] == job["id"] and changed["recheck"]
    assert changed["content_version"] == 2 and "screen applications" in changed["posting"]


def test_a_test_reads_one_page_and_a_closed_gate_refuses_it(collection, monkeypatch):
    """Test reads one page, asking for visa sponsors only when the config does."""
    _, service = collection
    open_gate(service, "arbeitnow")
    calls = []
    mock_http(monkeypatch, board([ROWS], calls))
    preview = service.preview_source(
        SourceTest(kind="arbeitnow", config={"visa_sponsorship": True})
    )
    assert calls == [f"{API}?page=1&visa_sponsorship=true"]
    assert {item["title"] for item in preview["items"]} == GERMAN
    assert preview["listed"] == 4
    assert preview["request_estimate"]["total"] == 1
    assert preview["full_request_estimate"]["total"] == 2
    service.preview_source(SourceTest(kind="arbeitnow", config={"visa_sponsorship": False}))
    assert calls[-1] == f"{API}?page=1"
    with pytest.raises(DomainError) as invalid:
        service.create_source(
            SourceCreate(name="Arbeitnow", kind="arbeitnow", config={"max_pages": 4})
        )
    assert invalid.value.code == "source_config"
    service.providers.closed = True
    with pytest.raises(DomainError) as refused:
        service.preview_source(SourceTest(kind="arbeitnow"))
    assert refused.value.code == "providers_closed" and len(calls) == 2


def test_a_cooldown_defers_the_check(collection, monkeypatch):
    """A 429 with Retry-After pauses the provider and leaves the task queued."""
    workspace, service = collection
    calls = []

    def send(request):
        calls.append(str(request.url))
        return httpx.Response(429, headers={"Retry-After": "60"})

    mock_http(monkeypatch, send)
    source = service.create_source(SourceCreate(name="Arbeitnow", kind="arbeitnow"))
    task = check(service, source)
    assert task["state"] == "queued" and len(calls) == 1
    assert task["result"]["attempt_history"][-1]["reason"] == "provider_cooldown"
    assert workspace.list_jobs()["total"] == 0


def test_a_page_that_is_not_the_job_list_is_tried_again(collection, monkeypatch):
    """An answer without a list of jobs is retried later instead of finding nothing."""
    workspace, service = collection
    open_gate(service, "arbeitnow")
    for body in ({"message": "Too Many Attempts."}, {"data": {"rows": []}}):
        mock_http(monkeypatch, lambda request, body=body: httpx.Response(200, json=body))
        source = service.create_source(SourceCreate(name=str(body), kind="arbeitnow"))
        task = check(service, source)
        assert (
            task["state"] == "queued"
            and "could not read the list of jobs from Arbeitnow" in task["error"]
        ), body
        assert task["result"]["attempt_history"][-1]["reason"] == "source_unavailable"
    assert workspace.list_jobs()["total"] == 0


def test_a_place_is_in_germany_by_its_country_or_the_site_that_lists_it():
    """A named country decides, then the site; a remote job without one may be anywhere."""
    table = [  # (location, site, remote): kept
        ("Munich", "www.arbeitnow.com", False, True),
        ("München, Bayern, Deutschland", "www.arbeitnow.com", False, True),
        ("Gilching", "www.arbeitnow.com", False, True),
        ("Wien, Österreich", "www.arbeitnow.com", False, False),
        ("Munich, Germany", "www.arbeitnow.co.uk", False, True),
        ("Basel, Switzerland; Lörrach, Germany", "www.arbeitnow.ch", False, True),
        ("Berlin", "www.arbeitnow.co.uk", False, False),
        ("Berlin", "arbeitnow.com", False, True),  # the German site without www
        ("Remote in Germany", "www.arbeitnow.co.uk", False, True),
        ("DE", "www.arbeitnow.co.uk", False, True),
        ("Wilmington, DE", "www.arbeitnow.co.uk", False, False),  # the British site decides
        # Another country inside a phrase decides too; "us" is a word, not the country.
        ("Remote in France", "www.arbeitnow.fr", True, False),
        ("Remote in the United Kingdom", "www.arbeitnow.com", True, False),
        ("Join us in Berlin", "www.arbeitnow.com", False, True),
        # Of several countries, Germany keeps the job.
        ("Remote in Germany and Austria", "www.arbeitnow.co.uk", True, True),
        ("Remote in Germany or France", "www.arbeitnow.fr", True, True),
        ("Remote in Austria or France", "www.arbeitnow.com", True, False),
        # A French postcode has five digits too.
        ("9th arrondissement of Paris, 75009, Paris", "www.arbeitnow.fr", False, False),
        ("Zürich", "www.arbeitnow.ch", True, True),
        # A remote job in a named country outside Germany is not.
        ("Remote, United States", "www.arbeitnow.com", True, False),
        ("London, United Kingdom", "www.arbeitnow.co.uk", True, False),
        ("", "www.arbeitnow.nl", False, False),
        ("", "www.arbeitnow.nl", True, True),
        ("", "www.arbeitnow.com", False, True),
        ("", "www.arbeitnow.co.uk", False, False),
        ("", "jobs.example.org", False, True),  # no country site: not stated
    ]
    for location, site, remote, kept in table:
        row = {"location": location, "remote": remote, "url": f"https://{site}/jobs/companies/x/y"}
        assert in_germany(row) is kept, (location, site)


@pytest.mark.parametrize(
    "location,remote,shown",
    [("", False, "Germany"), (" ", False, "Germany"), ("", True, ""), ("Munich", False, "Munich")],
)
def test_a_job_without_a_place_shows_the_country_of_its_site(location, remote, shown):
    """A remote job can be open to other countries too, so its place stays empty."""
    row = {**ROWS[0], "location": location, "remote": remote}
    answer = json.dumps({"data": [row], "links": {}})
    [item] = collect(lambda url: answer, str, {}, {})
    assert item["location"] == shown
