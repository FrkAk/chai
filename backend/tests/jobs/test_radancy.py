"""Public Radancy location lists, guarded requests and complete job pages."""

import json

import httpx
import pytest

from chai.errors import DomainError
from chai.jobs.collectors import company, radancy
from chai.jobs.discovery.network import HTTP_BUDGET
from chai.jobs.discovery.resolution import resolve_source
from discovery_fixtures import mock_http, open_gate

ORIGIN = "https://careers.example.org"
OFFICE = "bonn-germany-jobs/42/11-22-33/4"
FIRST = ORIGIN + "/en/location/" + OFFICE
NEXT = ORIGIN + "/en/location/bonn-jobs/42/11-22-33/4/2"
JOB = ORIGIN + "/en/job/bonn/au%c3%9fendienst/45/15"


def source():
    """Choose one of two reviewed locations and one detail per turn."""
    return {
        "name": "Example",
        "kind": "radancy",
        "checkpoint": {},
        "config": {
            "board": "careers.example.org/en",
            "max_results": 1,
            "filters": {"only_cities": ["Bonn"]},
            "offices": {"Bonn": OFFICE, "Berlin": "berlin-jobs/42/11-55-66/4"},
        },
    }


def listing(number, url):
    """Serve one link per page, with a shorter slug on the second."""
    link = f'<a class="next" href="{NEXT.removeprefix(ORIGIN)}">Next</a>' if number == 1 else ""
    return f"""<html lang="en"><section id="search-results" data-facet-type="4"
    data-facet-term="11-22-33" data-total-results="2" data-records-per-page="1"
    data-current-page="{number}"><a href="{url.removeprefix(ORIGIN)}"
    data-job-id="{url.rsplit("/", 1)[1]}">Shop manager</a>{link}</section></html>"""


def job():
    """Supply a structured ad and its public posting number."""
    data = {
        "@type": "JobPosting",
        "title": "Shop manager",
        "description": "<p>Run the workshop.</p>",
        "datePosted": "2026-12-19",
        "jobLocation": [{"address": {"addressLocality": "Bonn", "addressCountry": "DE"}}],
        "hiringOrganization": {"name": "Example Shop"},
    }
    return f"""<html lang="en"><script type="application/ld+json">{json.dumps(data)}</script>
    <section data-selector-name="jobdetails" data-job-id="15"></section></html>"""


@pytest.fixture
def board(collection, monkeypatch):
    """Replace the transport while keeping both provider budgets."""
    _, service = collection
    open_gate(service, "manual", "radancy")
    pages = {
        ORIGIN + "/robots.txt": "User-agent: *\nDisallow: /search-jobs/\n",
        FIRST: listing(1, JOB),
        NEXT: listing(2, JOB[:-1] + "6"),
        JOB: job(),
    }
    calls = []

    def serve(request):
        """Refuse unexpected requests."""
        url = str(request.url)
        calls.append(url)
        return httpx.Response(200, text=pages[url])

    mock_http(monkeypatch, serve)
    token = HTTP_BUDGET.set(service.http_budget("radancy"))
    try:
        yield pages, calls
    finally:
        HTTP_BUDGET.reset(token)


def test_one_turn_opens_one_job_and_counts_the_rest(board):
    """Keep the text and date but leave the second job for another turn."""
    _, calls = board
    state = source()
    [ad] = company.collect(state, None, None)
    assert calls == [ORIGIN + "/robots.txt", FIRST, NEXT, JOB]
    assert ad["posting"] == "Run the workshop."
    assert ad["company"] == "Example Shop"
    assert ad["location"] == "Bonn, DE"
    assert ad["metadata"]["date_posted"] == "2026-12-19"
    assert state["listed"] == 2 and state["listed_keys"] is None
    assert state["checkpoint"]["postponed_descriptions"] == 1


def test_duplicate_blocks_completion(board):
    """A repeated job on page two cannot certify a complete list."""
    pages, calls = board
    pages[NEXT] = listing(2, JOB)
    state = source()
    with pytest.raises(DomainError, match="Radancy"):
        company.collect(state, None, None)
    assert JOB not in calls
    assert not state["checkpoint"]["complete"]


def test_resume_reuses_the_first_page(board):
    """Retry a broken page without reading finished ones again."""
    pages, calls = board
    valid = pages[NEXT]
    pages[NEXT] = "<html lang='en'></html>"
    state = source()
    with pytest.raises(DomainError):
        company.collect(state, None, None)
    pages[NEXT] = valid
    [ad] = company.collect(state, None, None)
    assert ad["posting"] and calls.count(FIRST) == 1 and calls.count(NEXT) == 2


@pytest.mark.parametrize("failure", ["robots", "access", "wrong_job", "empty", "wrong_city"])
def test_a_denied_or_incomplete_ad_is_never_complete(board, failure):
    """Fail closed at access checks and keep unreadable ads pending."""
    pages, calls = board
    if failure == "robots":
        pages[ORIGIN + "/robots.txt"] = "User-agent: *\nDisallow: /en/job/\n"
    elif failure == "access":
        pages[JOB] = '<html lang="en"><title>Sign in</title></html>'
    else:
        pages[JOB] = pages[JOB].replace(
            *{
                "wrong_job": ('data-job-id="15"', 'data-job-id="17"'),
                "empty": ("Run the workshop.", ""),
                "wrong_city": ("Bonn", "Berlin"),
            }[failure]
        )
    state = source()
    if failure in ("robots", "access"):
        with pytest.raises(DomainError) as error:
            company.collect(state, None, None)
        assert error.value.code == ("robots_denied" if failure == "robots" else "provider_access")
        assert (JOB in calls) == (failure == "access")
    else:
        items = company.collect(state, None, None)
        assert not any(item["posting"] for item in items)
        if failure != "wrong_city":
            assert state["checkpoint"]["pending_details"] == 2
            assert calls[-1] == JOB and not state["checkpoint"]["complete"]


def test_only_selected_city_and_board_paths_are_accepted():
    """A manual source cannot supply its own host or expand the approved locations."""
    config = source()["config"]
    for url in (FIRST, NEXT, JOB):
        assert radancy.allowed(config, url)
    for url in (
        FIRST.replace(OFFICE, config["offices"]["Berlin"]),
        NEXT + "0?x",
        JOB + "#a",
        JOB.replace("bonn", ".."),
        JOB.replace("%c3", "%2f"),
        JOB.replace("careers", "other"),
    ):
        assert not radancy.allowed(config, url)
    with pytest.raises(DomainError) as error:
        resolve_source(source())
    assert error.value.code == "managed_source"


def test_scheduled_check_reads_only_the_confirmed_city(
    board, collection, monkeypatch, discovery_clock
):
    """Use the same gate, city route and identity for confirmation and collection."""
    from chai.jobs.discovery.directory import read_boards
    from chai.jobs.discovery.managed import require_destination
    from jobs.test_managed_sources import confirm, proposal, release

    pages, calls = board
    workspace, service = collection
    [entry] = read_boards(
        json.dumps(
            [
                {
                    "kind": "radancy",
                    "name": "Example",
                    "cities": ["Bonn", "Berlin"],
                    "industries": ["woodwork"],
                    "provenance": ORIGIN + "/en",
                    "reviewed_on": "2026-12-30",
                    "limitations": "Some ads list several cities.",
                    "copyright": "© Example",
                    **{key: value for key, value in source()["config"].items() if key != "filters"},
                }
            ]
        )
    )
    release(monkeypatch, 2, entry)
    choice = proposal(service, kinds=["radancy"], cities=["Bonn"])
    review = service.review_source_confirmation(choice)
    assert [row["city_searches"] for row in review["items"]] == [["Bonn"]]
    confirm(service, choice, review)
    assert not calls
    task = service.claim_task("board-reader")
    service.run_task(task, "board-reader")
    assert calls == [ORIGIN + "/robots.txt", FIRST, NEXT, JOB], service.get_task(task["id"])
    [item] = workspace.list_jobs()["items"]
    assert workspace.get_job(item["id"])["metadata"]["copyright"] == "© Example"
    second = JOB[:-1] + "6"
    pages[second] = job().replace('data-job-id="15"', 'data-job-id="16"')
    discovery_clock.advance(1)
    resumed = service.claim_task("board-reader")
    assert resumed["id"] == task["id"]
    service.run_task(resumed, "board-reader")
    assert calls == [ORIGIN + "/robots.txt", FIRST, NEXT, JOB, second]
    assert service.get_task(task["id"])["state"] == "succeeded"
    assert workspace.list_jobs()["total"] == 2
    with pytest.raises(DomainError, match="reviewed source"):
        require_destination(entry.resolve({"DE": ["Berlin"]}), "GET", FIRST)
