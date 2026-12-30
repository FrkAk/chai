"""A company's careers page: finding its one board, also when the page itself is the board.

Every page and answer is synthetic and mirrors the public shape of its vendor's.
"""

import errno
import gzip
import sqlite3
import zlib
from functools import partial

import httpx
import pytest

from chai.actors import acting_as, token_actor
from chai.errors import DomainError
from chai.jobs.collectors import policy
from chai.jobs.collectors.policy import ProviderDeferred, ProviderPatch
from chai.jobs.discovery import SourceCreate, SourcePatch, SourcePreview, resolution
from chai.jobs.discovery.models import SourceTest
from chai.jobs.discovery.service import DiscoveryService
from discovery_fixtures import mock_http, open_gate, synthetic_resolver

HOST = "careers.example.org"
BOARD = f"{HOST}/"  # the slash: a host, not a name at recruitee.com
PAGE = f"https://{HOST}/"
OFFERS = f"https://{HOST}/api/offers/"
RECRUITEE_PAGE = (
    '<link rel="stylesheet" href="https://careers.recruiteecdn.com/assets/main.css">'
    f'<a href="{PAGE}o/nurse">Nurse</a><a href="https://www.recruitee.com">Recruitee</a>'
)
LEVER_LINK = b'<a href="https://jobs.lever.co/example">Jobs</a>'
OTHER_LINK = b'<a href="https://jobs.lever.co/other">More</a>'


def offer(number, title, host=HOST):
    """One job as Recruitee lists it."""
    return {
        "id": number,
        "title": title,
        "careers_url": f"https://{host}/o/{number}",
        "city": "Bonn",
        "country": "Germany",
        "description": "<p>Care for synthetic patients on one ward.</p>",
    }


@pytest.fixture
def site(collection, monkeypatch):
    """The answers of the site by address, and every address that was asked."""
    _, service = collection
    answers, asked = {}, []

    def send(request):
        asked.append(str(request.url))
        answer = answers.get(str(request.url), httpx.Response(404))
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, text=answer)

    mock_http(monkeypatch, send)
    open_gate(service, "manual", "recruitee", "lever", "teamtailor")
    return answers, asked


def test_a_long_careers_page_is_read_up_to_8_mb(collection, site):
    """What stands after that is not read, and the page is not refused."""
    _, service = collection
    answers, _ = site
    link = '<a href="https://jobs.lever.co/{}">Jobs</a>'
    answers[PAGE] = " " * 5_000_000 + link.format("example") + " " * 4_000_000 + link.format("late")
    source = service.create_source(SourceCreate(name="Example", url=PAGE))
    assert (source["kind"], source["config"]["board"]) == ("lever", "example")


@pytest.mark.parametrize(
    ("encoding", "data"),
    [
        pytest.param("gzip", gzip.compress(LEVER_LINK) + b"\x00", id="padding"),
        pytest.param("gzip", gzip.compress(LEVER_LINK) + gzip.compress(OTHER_LINK), id="second"),
        pytest.param("deflate", zlib.compress(LEVER_LINK), id="deflate"),
        pytest.param("deflate", zlib.compress(LEVER_LINK, wbits=-zlib.MAX_WBITS), id="raw"),
    ],
)
def test_a_compressed_page_names_one_board(collection, site, encoding, data):
    """Read the first stream even with a split header or another member after it."""
    _, service = collection
    answers, asked = site
    answers[PAGE] = httpx.Response(
        200, headers={"Content-Encoding": encoding}, content=iter([data[:1], data[1:]])
    )
    source = service.create_source(SourceCreate(name="Example", url=PAGE))
    assert (source["kind"], source["config"]["board"]) == ("lever", "example")
    assert asked == [PAGE]


@pytest.mark.parametrize("extra", [0, 500_000])
def test_a_page_is_cut_by_decoded_size(collection, site, monkeypatch, extra):
    """A small preview can read a board even when the gzip itself exceeds the limit."""
    _, service = collection
    answers, _ = site
    data = gzip.compress(LEVER_LINK + b" " * extra + OTHER_LINK)
    assert len(data) > len(LEVER_LINK)
    monkeypatch.setattr(
        resolution, "fetch_bytes", partial(resolution.fetch_bytes, maximum=len(LEVER_LINK))
    )
    answers[PAGE] = httpx.Response(200, headers={"Content-Encoding": "gzip"}, content=iter([data]))
    source = service.create_source(SourceCreate(name="Example", url=PAGE))
    assert (source["kind"], source["config"]["board"]) == ("lever", "example")


def test_raw_deflate_can_finish_after_a_full_output_chunk(collection, site):
    """The last byte can still be in the decoder after the last input byte."""
    _, service = collection
    answers, _ = site
    page = b"a" * 65537
    answers[PAGE] = httpx.Response(
        200,
        headers={"Content-Encoding": "deflate"},
        content=iter([zlib.compress(page, wbits=-zlib.MAX_WBITS)]),
    )
    assert service.fetch_bytes(PAGE) == page


@pytest.mark.parametrize("encoding", ["gzip", "deflate", "unknown"])
def test_unreadable_compression_names_the_page(collection, site, encoding):
    """A careers page can fail before chai has even found a job list."""
    _, service = collection
    answers, _ = site
    answers[PAGE] = httpx.Response(
        200, headers={"Content-Encoding": encoding}, content=iter([b"\xff" * 10])
    )
    with pytest.raises(DomainError, match="page") as refused:
        service.create_source(SourceCreate(name="Example", url=PAGE))
    assert refused.value.code == "source_encoding"


@pytest.mark.parametrize(
    "named",
    [
        '<a href="https://jobs.lever.co/example/1">A job</a>',
        '<script src="https://boards.greenhouse.io/embed/job_board/js?for=example"></script>',
    ],
)
def test_a_board_is_found_behind_many_links_and_in_a_script(collection, site, named):
    """A link that is no address and the maker's own site in the footer name no board."""
    _, service = collection
    answers, _ = site
    links = "".join(f'<a href="/page/{number}">Page</a>' for number in range(300))
    footer = '<a href="https://www.teamtailor.com/">Teamtailor</a><a href="https://[broken">Map</a>'
    answers[PAGE] = links + footer + named
    assert service.create_source(SourceCreate(name="Example", url=PAGE))["config"]["board"] == (
        "example"
    )


def test_two_boards_on_a_page_are_not_chosen_between(collection, site):
    """Neither is the page's own board asked then."""
    _, service = collection
    answers, asked = site
    other = '<a href="https://jobs.lever.co/example">Jobs of our sister company</a>'
    answers[PAGE] = RECRUITEE_PAGE + other
    with pytest.raises(DomainError) as refused:
        service.create_source(SourceCreate(name="Example", url=PAGE))
    assert refused.value.code == "unsupported_source"
    assert asked == [PAGE]


def test_a_recruitee_board_on_the_companys_own_domain_is_followed(collection, site):
    """The Test reads the page and the list once, each check the list, an edit nothing."""
    workspace, service = collection
    answers, asked = site
    answers[PAGE] = RECRUITEE_PAGE
    answers[OFFERS] = httpx.Response(200, json={"offers": [offer(1, "Nurse"), offer(2, "Cook")]})
    tested = service.preview_source(SourceTest(name="Example", url=PAGE, details=False))
    assert (tested["kind"], tested["config"]["board"], tested["url"]) == ("recruitee", BOARD, PAGE)
    assert [item["title"] for item in tested["items"]] == ["Nurse", "Cook"]
    # The dashboard asks for the texts from the board that the first step found.
    board = {key: tested[key] for key in ("kind", "url", "config")}
    only = [tested["items"][0]["source_key"]]
    texts = service.preview_source(SourceTest(name="Example", **board, only=only))["items"]
    assert texts[0]["posting"]
    assert asked == [PAGE, OFFERS]

    source = service.create_source(SourceCreate(name="Example", url=PAGE, enabled=True))
    asked.clear()
    task = service.claim_task("test")
    service.run_task(task, "test")
    assert service.get_task(task["id"])["result"]["created"] == 2
    job = workspace.db.one("SELECT url FROM jobs WHERE title='Nurse'")
    assert job["url"] == f"https://{HOST}/o/1"
    assert workspace.db.one(
        "SELECT 1 FROM job_identities WHERE identity=?", (f"recruitee:{BOARD}:1",)
    )
    # The next edit keeps the board. The page is not opened again for it.
    source = service.update_source(
        source["id"],
        SourcePatch(
            expected_version=service.get_source(source["id"])["version"],
            filters={**source["filters"], "titles": ["nurse"]},
        ),
    )
    assert source["config"]["board"] == BOARD
    assert asked == [OFFERS]


def test_a_page_that_leads_to_the_companys_own_domain_is_followed_there(collection, site):
    """Its links count from where it stands, and the source keeps that address."""
    _, service = collection
    answers, asked = site
    first = "https://www.example.org/jobs"
    answers[first] = httpx.Response(301, headers={"location": PAGE})
    answers |= {
        PAGE: RECRUITEE_PAGE,
        OFFERS: httpx.Response(200, json={"offers": [offer(1, "Nurse")]}),
    }
    source = service.create_source(SourceCreate(name="Example", url=first))
    assert (source["config"]["board"], source["url"]) == (BOARD, PAGE)
    assert asked == [first, PAGE, OFFERS]


def test_filters_do_not_confirm_a_board(collection, site):
    """A list whose jobs are elsewhere is refused, also when no title is wanted."""
    _, service = collection
    answers, _ = site
    elsewhere = httpx.Response(200, json={"offers": [offer(1, "Nurse", "other.example.org")]})
    answers |= {PAGE: RECRUITEE_PAGE, OFFERS: elsewhere}
    with pytest.raises(DomainError) as refused:
        service.create_source(SourceCreate(name="Example", url=PAGE, filters={"titles": ["cook"]}))
    assert refused.value.code == "unsupported_source"


@pytest.mark.parametrize(
    "named", ["karriere.b\u00fccher.example.test", "karriere.xn--bcher-kva.example.test"]
)
def test_an_umlaut_domain_is_the_same_in_both_spellings(collection, site, named):
    _, service = collection
    answers, _ = site
    host, typed = (
        "karriere.xn--bcher-kva.example.test",
        "https://karriere.b\u00fccher.example.test/",
    )
    answers[f"https://{host}/"] = RECRUITEE_PAGE
    listed = httpx.Response(200, json={"offers": [offer(1, "Nurse", named)]})
    answers[f"https://{host}/api/offers/"] = listed
    source = service.create_source(SourceCreate(name="Example", url=typed))
    assert (source["config"]["board"], source["url"]) == (f"{host}/", typed)


def test_a_dotted_name_from_an_older_version_is_no_host(collection, site):
    """A program could save one that chai asked for at recruitee.com. Now chai asks nobody."""
    workspace, service = collection
    _, asked = site
    source = service.create_source(
        SourceCreate(name="Example", kind="recruitee", config={"board": "example"}, enabled=True)
    )
    workspace.db.execute(
        "UPDATE sources SET config=json_set(config,'$.board',?) WHERE id=?", (HOST, source["id"])
    )
    service.cancel_task(service.list_tasks()["items"][0]["id"])
    task = service.queue_collection(source["id"])
    service.run_task(service.claim_task("test"), "test")
    assert "careers page (url)" in service.get_task(task["id"])["error"]
    assert asked == []
    with pytest.raises(DomainError) as refused:
        service.update_source(
            source["id"],
            SourcePatch(expected_version=source["version"], config={"board": HOST}),
        )
    assert refused.value.code == "invalid_board" and "careers page (url)" in str(refused.value)


def test_a_page_without_a_sign_of_recruitee_is_not_asked_for_a_list(collection, site):
    _, service = collection
    answers, asked = site
    answers[PAGE] = '<a href="/o/nurse">Nurse</a> We used recruiteecdn.com before.'
    with pytest.raises(DomainError) as refused:
        service.preview_source(SourcePreview(url=PAGE))
    assert refused.value.code == "unsupported_source"
    assert asked == [PAGE]


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (httpx.Response(404), "board_unavailable"),
        (httpx.Response(302, headers={"location": "/"}), "board_unavailable"),
        (httpx.Response(200, json={"offers": "none"}), "source_format"),
        (httpx.Response(200, text="<p>Our jobs</p>"), "source_unavailable"),
        (
            httpx.Response(200, json={"offers": [offer(1, "Nurse", "other.example.org")]}),
            "unsupported_source",
        ),
        (httpx.Response(200, json={"offers": [{"id": 1, "title": "Sale"}]}), "unsupported_source"),
    ],
)
def test_a_page_that_only_looks_like_recruitee_is_not_saved(collection, site, answer, code):
    """The list has to answer on the same domain and name its jobs there."""
    _, service = collection
    answers, asked = site
    answers |= {PAGE: RECRUITEE_PAGE, OFFERS: answer}
    with pytest.raises(DomainError) as refused:
        service.create_source(SourceCreate(name="Example", url=PAGE, enabled=True))
    assert refused.value.code == code
    if code == "board_unavailable":
        assert f"for “{HOST}” at Recruitee" in refused.value.message
    assert asked == [PAGE, OFFERS]
    assert service.list_sources()["total"] == 0


def test_a_request_to_a_board_on_its_own_domain_counts_for_both(collection):
    """For Recruitee, whose servers answer, and for the pages of the site itself."""
    _, service = collection
    budget = service.http_budget("recruitee")
    budget.before("GET", OFFERS)
    budget.after(429, {"Retry-After": "900"})
    assert budget.blocked.provider == "recruitee"
    for provider in ("recruitee", "manual"):
        runtime = service.providers.get(provider)["runtime"]
        assert (runtime["total_requests"], runtime["last_status"]) == (1, 429)
        assert runtime["cooldown_until"]


@pytest.mark.parametrize("held", ["recruitee", "manual"])
def test_a_board_on_its_own_domain_waits_for_the_limits_of_both(collection, held):
    _, service = collection
    service.http_budget(held).after(429, {"Retry-After": "900"})
    with pytest.raises(ProviderDeferred) as waits:
        service.http_budget("recruitee").before("GET", OFFERS)
    assert (waits.value.code, waits.value.provider) == ("provider_cooldown", held)
    if held == "manual":  # Recruitee's own addresses do not wait for other sites.
        service.http_budget("recruitee").before("GET", "https://example.recruitee.com/api/offers/")
    requests = [
        service.providers.get(provider)["runtime"]["total_requests"]
        for provider in ("recruitee", "manual")
    ]
    assert requests == [int(held == "manual"), 0]


LEVER = "https://jobs.lever.co/example"
POSTINGS = "https://api.lever.co/v0/postings/example?mode=json"


@pytest.fixture
def check_beside(collection, site, discovery_clock, monkeypatch):
    """Let a running check take two turns before each turn of a test, 5 seconds apart."""
    _, service = collection
    answers, _ = site
    answers |= {
        PAGE: RECRUITEE_PAGE,
        OFFERS: httpx.Response(200, json={"offers": [offer(1, "Nurse")]}),
        POSTINGS: httpx.Response(200, json=[{"id": "1", "text": "Nurse", "hostedUrl": LEVER}]),
    }
    monkeypatch.setattr(policy.time, "monotonic", lambda: discovery_clock.elapsed)

    def start(provider, listing):
        """Begin the check and return who got each turn after its first."""
        for each in ("manual", provider):
            service.update_provider(each, ProviderPatch(expected_version=2, min_interval_seconds=5))
        check, turns = service.http_budget(provider), []
        check.before("GET", listing)

        def sleep(_seconds):
            """Let the next turn come."""
            discovery_clock.advance(5)
            turns.append("test" if len(turns) % 3 == 2 else "check")
            if turns[-1] == "check":
                check.before("GET", listing)

        monkeypatch.setattr(policy.time, "sleep", sleep)
        return turns

    return start


@pytest.mark.parametrize(
    ("url", "provider", "listing"), [(PAGE, "recruitee", OFFERS), (LEVER, "lever", POSTINGS)]
)
def test_a_persons_test_waits_beside_a_check_of_the_same_site(
    collection, site, check_beside, url, provider, listing
):
    _, service = collection
    _, asked = site
    turns = check_beside(provider, listing)
    tested = service.preview_source(SourceTest(name="Example", url=url, details=False))
    assert [item["title"] for item in tested["items"]] == ["Nurse"]
    assert turns == ["check", "check", "test"] * len(asked)


def test_an_agents_test_waits_no_longer_than_a_check(collection, site, check_beside):
    """An agent that tests one board after the other would keep the checks away."""
    _, service = collection
    _, asked = site
    turns = check_beside("lever", POSTINGS)
    with acting_as(token_actor("t", "Example", "agent", "discovery")):
        tested = service.preview_source(SourceTest(name="Example", url=LEVER, details=False))
    assert tested["diagnostics"][0]["state"] == "deferred"
    assert (turns, asked) == (["check"], [])


def test_chai_stops_soon_while_a_test_waits(collection, site, discovery_clock, monkeypatch):
    """Nothing ends a test that waits for its turn, and chai ends only after it."""
    workspace, service = collection
    _, asked = site
    service.update_provider("manual", ProviderPatch(expected_version=2, min_interval_seconds=5))
    service.http_budget("manual").before("GET", PAGE)

    def sleep(seconds):
        """Close the workspace, as a stop does."""
        discovery_clock.advance(seconds)
        workspace.db.close()

    monkeypatch.setattr(policy.time, "monotonic", lambda: discovery_clock.elapsed)
    monkeypatch.setattr(policy.time, "sleep", sleep)
    with pytest.raises(sqlite3.OperationalError, match="stopped"):
        service.preview_source(SourceTest(name="Example", url=PAGE))
    assert (discovery_clock.elapsed, asked) == (0.1, [])


def test_a_computer_without_a_connection_is_no_silent_site(collection, site, monkeypatch):
    """The name of the site can still be known when there is no way to it."""
    _, service = collection

    def send(_request):
        """Fail as a request without a network does."""
        raise httpx.ConnectError("offline") from OSError(errno.ENETUNREACH, "no route")

    mock_http(monkeypatch, send)
    with pytest.raises(DomainError) as failed:
        service.preview_source(SourceTest(name="Example", url=PAGE))
    assert (failed.value.status, failed.value.code) == (422, "unreachable_url")


@pytest.mark.parametrize("private", ["the site itself", "where its list leads"])
def test_a_board_on_its_own_domain_stays_on_public_addresses(workspace, monkeypatch, private):
    """Each request looks the host up again, and so does a redirect."""
    service = DiscoveryService(workspace)
    open_gate(service, "manual", "recruitee")
    public, inside = "93.184.216.34", "192.168.1.5"
    leads = private == "where its list leads"
    looked_up = synthetic_resolver(
        monkeypatch, {HOST: [public, public if leads else inside], "intranet.example.org": [inside]}
    )
    asked = []

    def send(request):
        asked.append(str(request.url))
        if request.url.path == "/":
            return httpx.Response(200, text=RECRUITEE_PAGE)
        return httpx.Response(302, headers={"location": "https://intranet.example.org/offers"})

    mock_http(monkeypatch, send)
    with pytest.raises(DomainError) as refused:
        service.preview_source(SourcePreview(url=PAGE))
    assert refused.value.code == "private_url"
    assert asked == ([PAGE, OFFERS] if leads else [PAGE])
    assert looked_up == [HOST, HOST, *(["intranet.example.org"] if leads else [])]
