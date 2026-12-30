"""SuccessFactors company feeds on the employer's own site."""

import gzip
from datetime import UTC, datetime

import httpx
import pytest

from chai.actors import acting_as, token_actor
from chai.common import now
from chai.errors import DomainError
from chai.jobs.collectors import policy
from chai.jobs.discovery import SourceCreate, SourcePatch, SourceTest, successfactors
from discovery_fixtures import mock_http, open_gate
from doubles import Clock

HOME = "https://jobs.example.org/"
RULES = HOME + "robots.txt"
FEED = HOME + "googlefeed.xml"
SIGN = '<script src="https://rmkcdn.successfactors.com/main.js"></script>'
BEGIN = (
    '<rss version="2.0" xmlns:g="http://base.google.com/ns/1.0"><channel><language>en_US</language>'
)
END = "</channel></rss>"


def item(number, place="Bonn, DE, 53111", title="Nurse", link=None, employer="Example Care"):
    """An invented job with a separate feed number, guid and address."""
    url = link or f"{HOME}care-team/job/Bonn-Nurse/{1000 + number}/"
    return f"""<item><title>{title} ({place})</title>
        <description><![CDATA[&lt;p&gt;Care &amp;amp; support.&lt;/p&gt;&lt;p hidden&gt;Hidden&lt;/p&gt;]]></description>
        <link>{url}</link><guid>other-{number}</guid><g:id>{number}</g:id>
        <g:employer>{employer}</g:employer><g:location>{place}</g:location>
        <g:expiration_date>2027-01-30</g:expiration_date></item>"""


def feed(*items):
    """Build a complete RSS response."""
    return httpx.Response(200, content=(BEGIN + "".join(items) + END).encode())


@pytest.fixture
def site(collection, monkeypatch):
    """Fail if any request tries a job, a form, or another site."""
    _, service = collection
    open_gate(service, "manual", "successfactors")
    answers = {
        HOME: httpx.Response(200, html=SIGN),
        RULES: httpx.Response(200, text="User-agent: *\nDisallow: /applybutton/"),
        FEED: feed(item(1), item(2, "Aachen", "Cook")),
    }
    asked = []

    def send(request):
        """Keep the request order and check the real client identity."""
        assert request.method == "GET" and request.headers["user-agent"].startswith("chai/")
        asked.append(str(request.url))
        return answers[asked[-1]]

    mock_http(monkeypatch, send)
    return answers, asked


def check(service, source):
    """Run one scheduled or manual collection and return its task."""
    task = service.claim_task("example", kind="collect")
    if task is None:
        service.queue_collection(source["id"])
        task = service.claim_task("example", kind="collect")
    service.run_task(task, "example")
    return service.get_task(task["id"])


@pytest.mark.parametrize("suffix", ["?locale=de_DE", "search/?q=care#vacancies", "#search"])
def test_a_search_or_locale_names_the_same_company_board(collection, site, suffix):
    """Public pages can still have sign-in or alert forms beside the job links."""
    _, service = collection
    answers, asked = site
    url = HOME + suffix
    answers[url] = httpx.Response(
        200,
        html=SIGN
        + """
        <img src="/login.png"><input type=password hidden>
        <form><div class="g-recaptcha"></div></form><a href="/job/Bonn-Nurse/1001/">Nurse</a>""",
    )
    result = service.preview_source(SourceTest(url=url, only=[]))
    assert result["kind"] == "successfactors" and result["config"]["board"] == "jobs.example.org/"
    assert result["automatic_collection"] and result["listed"] == result["on_list"] == 2
    assert result["whole_list"] and result["request_estimate"]["total"] == 2
    assert asked == [url, RULES, FEED]
    narrowed = service.preview_source(
        SourceTest(
            kind=result["kind"],
            config=result["config"],
            url=result["url"],
            filters={"locations": ["Bonn"]},
            only=[],
        )
    )
    assert narrowed["listed"] == 1 and len(narrowed["places"]) == 2 and len(asked) == 3
    [job] = narrowed["items"]
    assert job["title"] == "Nurse" and job["posting"] == "Care & support."
    assert job["company"] == "Example Care" and job["location"] == "Bonn, DE, 53111"
    assert job["source_key"] == "successfactors:jobs.example.org/:1"
    assert not job["metadata"]["date_posted"] and "application_deadline" not in job["metadata"]
    assert [
        service.providers.get(p)["runtime"]["total_requests"] for p in ("manual", "successfactors")
    ] == [3, 2]


def test_an_inline_check_filters_and_closes_only_missing_jobs(collection, site):
    """A cap on detail requests does not cap a feed. Each check reads its own rules."""
    workspace, service = collection
    answers, asked = site
    answers[FEED] = feed(
        item(1), item(2, "Köln", "Nurse (ICU)"), item(3, title="Cook"), item(4, employer="Agency")
    )
    source = service.create_source(
        SourceCreate(
            url=HOME,
            name="Care",
            enabled=True,
            config={"max_results": 1},
            filters={"titles": ["Nurse"], "exclude_companies": ["Agency"]},
        )
    )
    asked.clear()
    task = check(service, source)
    assert task["state"] == "succeeded" and task["result"]["created"] == 2
    assert asked == [RULES, FEED]
    assert {j["title"] for j in workspace.list_jobs()["items"]} == {"Nurse", "Nurse (ICU)"}
    answers[FEED] = feed(item(2, "Köln", "Nurse (ICU)"), item(5))
    result = check(service, source)["result"]
    assert (result["existing"], result["created"], result["unlisted"]) == (1, 1, 1)
    assert asked == [RULES, FEED] * 2


@pytest.mark.parametrize(
    "bad",
    [
        item(2, link="https://jobs.example.org.example.net/job/Bonn-Nurse/1002/"),
        item(2, link="https://jobs.example.org@other.example.org/job/Bonn-Nurse/1002/"),
        item(2, link=HOME + "applybutton/1002/"),
        item(2, link=HOME + "job/%2E%2E/1002/"),
        item(2).replace("<g:id>2</g:id>", ""),
        item(2).replace("<title>", "<title>Extra</title><title>"),
        item(2).replace("Care &amp;amp; support.", ""),
    ],
)
def test_one_bad_entry_is_counted_and_never_proves_a_job_gone(collection, site, bad):
    """Keep good jobs on either side of the bad entry, including under a different filter."""
    workspace, service = collection
    answers, _ = site
    source = service.create_source(SourceCreate(url=HOME, name="Example"))
    assert check(service, source)["result"]["created"] == 2
    answers[FEED] = feed(item(1), bad, item(3))
    task = check(service, source)
    assert task["state"] == "succeeded" and task["result"]["created"] == 1
    run = service.get_run(task["run_id"])
    assert run["partial"] and run["counts"]["skipped_ads"] == 1
    assert not workspace.db.one("SELECT 1 FROM postings WHERE unlisted_at IS NOT NULL")
    preview = service.preview_source(
        SourceTest(kind="successfactors", config={"board": "jobs.example.org/"})
    )
    assert preview["read"] == 2 and not preview["whole_list"]
    assert preview["diagnostics"][0]["skipped_ads"] == 1


def test_repeated_id_combines_places_and_different_numbers_stay_separate(collection, site):
    """Do not combine translations by title or assume the channel's language."""
    _, service = collection
    answers, _ = site
    answers[FEED] = feed(
        item(1, "Bonn"), item(1, "Berlin"), item(2, "Berlin", "Pflege"), item(3, "Bonn", "Nurse")
    )
    result = service.preview_source(SourceTest(url=HOME))
    assert result["listed"] == 3
    assert [j["location"] for j in result["items"]] == ["Bonn · Berlin", "Berlin", "Bonn"]
    assert all("language" not in j["metadata"] for j in result["items"])


@pytest.mark.parametrize(
    "page",
    [
        SIGN + "<title>Sign in</title><a href='/job/Bonn/123/'>Nurse</a>",
        SIGN + '<form><input type="password"></form>',
        SIGN + '<div class="g-recaptcha"></div>',
        SIGN.replace(".com/", ".com.example.org/"),
        SIGN + "<style>@import url(//recruiteecdn.com/theme.css)</style>",
        SIGN + '<a href="https://jobs.lever.co/example">More</a>',
        "Once used https://rmkcdn.successfactors.com/main.js",
    ],
)
def test_access_checks_and_ambiguous_boards_stop_at_the_page(collection, site, page):
    """A similar host, a second board or a login never leads to a feed request."""
    _, service = collection
    answers, asked = site
    answers[HOME] = httpx.Response(200, html=page)
    with pytest.raises(DomainError):
        service.create_source(SourceCreate(url=HOME, name="Example"))
    assert asked == [HOME] and service.list_sources()["total"] == 0


@pytest.mark.parametrize("status", [404, 410])
def test_absent_rules_allow_the_feed(collection, site, status):
    """The site can answer the feed even without a robots file."""
    _, service = collection
    answers, asked = site
    answers[RULES] = httpx.Response(status)
    assert service.preview_source(SourceTest(url=HOME))["listed"] == 2
    assert asked == [HOME, RULES, FEED]


@pytest.mark.parametrize(
    "answer,code",
    [
        (httpx.Response(200, text="User-agent: *\nDisallow: /googlefeed.xml"), "robots_denied"),
        (httpx.Response(503), "robots_unavailable"),
        (httpx.Response(403), "robots_unavailable"),
        (httpx.Response(200, html="<p>Login</p>"), "robots_invalid"),
        (httpx.Response(429, headers={"retry-after": "600"}), "provider_cooldown"),
    ],
)
def test_refused_and_unavailable_rules_are_distinct(collection, site, answer, code):
    """No other address is tried after a refusal or a server failure."""
    _, service = collection
    answers, asked = site
    answers[RULES] = answer
    with pytest.raises(DomainError) as error:
        service.preview_source(SourceTest(url=HOME))
    assert error.value.code == code and asked == [HOME, RULES]
    if answer.status_code == 429:
        assert all(
            service.providers.get(name)["runtime"]["cooldown_until"]
            for name in ("manual", "successfactors")
        )


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content='<!DOCTYPE rss [<!ENTITY x "no">]>' + BEGIN + item(1) + END),
        httpx.Response(200, content=(BEGIN + item(1)).encode()),
        httpx.Response(200, content='<rss version="2.0"><channel/></rss>'),
        httpx.Response(302, headers={"location": "https://other.example.net/jobs.xml"}),
        httpx.Response(200, html="<html>Sign in</html>"),
        httpx.Response(206),
        httpx.Response(403),
    ],
)
def test_an_untrusted_feed_stores_nothing(collection, site, response):
    """A malformed tail cannot commit a valid-looking first job."""
    workspace, service = collection
    answers, asked = site
    source = service.create_source(SourceCreate(url=HOME, name="Example"))
    answers[FEED] = response
    task = check(service, source)
    assert task["state"] == "failed" and workspace.list_jobs()["total"] == 0
    assert asked == [HOME, RULES, FEED, RULES, FEED]


def test_the_owner_starts_a_careers_address_named_by_an_agent(collection, site):
    """A typed host cannot be opened, enabled or substituted by an agent."""
    _, service = collection
    _, asked = site
    with acting_as(token_actor("t", "Example", "agent", "discovery")):
        for value in [
            SourceTest(url=HOME),
            SourceTest(kind="successfactors", config={"board": "jobs.example.org/"}),
        ]:
            with pytest.raises(DomainError) as refused:
                service.preview_source(value)
            assert refused.value.code == "address_waits"
        saved = service.create_source(SourceCreate(url=HOME, name="Example", enabled=True))
    assert not asked and saved["kind"] == "auto" and not saved["enabled"]
    enabled = service.update_source(
        saved["id"], SourcePatch(expected_version=saved["version"], enabled=True)
    )
    assert enabled["kind"] == "successfactors" and asked == [HOME, RULES, FEED]


@pytest.mark.parametrize("encoding", ["identity", "gzip", "truncated", "joined", "large"])
def test_the_wire_and_expanded_feed_are_bounded(collection, site, monkeypatch, encoding):
    """Stream arbitrary XML boundaries and stop at the size limit or a broken gzip member."""
    _, service = collection
    answers, _ = site
    raw = (BEGIN + item(1) + END).encode()
    data = raw if encoding == "identity" else gzip.compress(raw)
    if encoding == "truncated":
        data = data[:-3]
    if encoding == "joined":
        data += data
    if encoding == "large":
        data = gzip.compress(raw.replace(b"support.", b"s" * 110000))
    monkeypatch.setattr(successfactors, "MAX_LISTING_BYTES", 65536)

    class Pieces(httpx.SyncByteStream):
        """Split even the opening XML tag across network reads."""

        def __iter__(self):
            """Keep the original response bytes on both sides of the boundary."""
            yield data[:47]
            yield data[47:]

    stream = Pieces()
    answers[FEED] = httpx.Response(
        200,
        headers={"Content-Encoding": "identity" if encoding == "identity" else "gzip"},
        stream=stream,
    )
    if encoding in ("identity", "gzip"):
        assert service.preview_source(SourceTest(url=HOME))["listed"] == 1
    else:
        with pytest.raises(DomainError) as refused:
            service.preview_source(SourceTest(url=HOME))
        assert refused.value.code == (
            "source_too_large" if encoding == "large" else "source_partial"
        )


def test_utf8_descriptions_together_must_fit_the_feed_limit(collection, site, monkeypatch):
    """Two Latin-1 descriptions can exceed the limit only after conversion to UTF-8."""
    workspace, service = collection
    answers, _ = site
    source = service.create_source(
        SourceCreate(kind="successfactors", config={"board": "jobs.example.org/"}, name="Care")
    )
    xml = '<?xml version="1.0" encoding="ISO-8859-1"?>' + BEGIN + item(1) + item(2) + END
    data = xml.replace("support.", "é" * 1300).encode("latin-1")
    assert len(data) < 4096
    monkeypatch.setattr(successfactors, "MAX_LISTING_BYTES", 4096)
    answers[FEED] = httpx.Response(200, content=data)
    with pytest.raises(DomainError) as error:
        service.preview_source(SourceTest(url=HOME))
    assert error.value.code == "source_too_large"
    task = check(service, source)
    assert task["state"] == "failed" and task["error"] == error.value.message
    assert workspace.list_jobs()["total"] == 0


def test_a_limit_only_applies_to_the_jobs_kept(collection, site):
    """Reuse the inline board limit, even with a smaller detail limit."""
    workspace, service = collection
    answers, _ = site
    source = service.create_source(
        SourceCreate(url=HOME, name="Example", config={"max_candidates": 20, "max_results": 1})
    )
    check(service, source)
    answers[FEED] = feed(*(item(n) for n in range(3, 25)))
    result = check(service, source)["result"]
    assert result["created"] == 20 and result["result_capped"] and result["unlisted"] == 2
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 2
    preview = service.preview_source(
        SourceTest(
            kind="successfactors", config={"board": "jobs.example.org/", "max_candidates": 20}
        )
    )
    assert (
        preview["read"] == preview["on_list"] == preview["listed"] == 22 and preview["whole_list"]
    )


def test_a_feed_keeps_a_parenthesis_that_is_part_of_the_title(collection, site):
    """Strip only the literal place that the location field repeats."""
    _, service = collection
    answers, _ = site
    answers[FEED] = feed(item(1).replace("Nurse (Bonn, DE, 53111)", "Nurse (days)"))
    result = service.preview_source(SourceTest(url=HOME))
    assert result["items"][0]["title"] == "Nurse (days)"


def test_oversized_plain_feed_stops_before_the_next_chunk(collection, site, monkeypatch):
    """Neither an excessive transfer nor its valid-looking first entry can be kept."""
    _, service = collection
    answers, _ = site

    class Oversized(httpx.SyncByteStream):
        """One valid beginning and a limit crossed before EOF."""

        def __iter__(self):
            """No call should follow the oversized chunk."""
            yield (BEGIN + item(1)).encode().ljust(65536)
            yield b" " * 65536
            pytest.fail("The reader went past its limit.")

    monkeypatch.setattr(successfactors, "MAX_LISTING_BYTES", 65536)
    answers[FEED] = httpx.Response(200, stream=Oversized())
    with pytest.raises(DomainError, match="add single jobs") as error:
        service.create_source(SourceCreate(url=HOME, name="Example"))
    assert error.value.code == "source_too_large" and not service.list_sources()["total"]


def test_a_feed_must_match_the_visible_host(collection, site):
    """A later preview cannot substitute another employer’s board."""
    _, service = collection
    _, asked = site
    with pytest.raises(DomainError):
        service.preview_source(
            SourceTest(url=HOME, kind="successfactors", config={"board": "other.example.org/"})
        )
    assert not asked


def test_a_login_icon_has_its_own_title(collection, site):
    """A public page can label its login button without asking for a login."""
    _, service = collection
    answers, _ = site
    answers[HOME] = httpx.Response(
        200, html=SIGN + "<title>Careers</title><svg><title>Login</title></svg>"
    )
    assert service.preview_source(SourceTest(url=HOME))["listed"] == 2


def test_a_missing_robots_file_can_have_a_compressed_error_page(collection, site):
    """Only the 404 matters when no policy exists."""
    _, service = collection
    answers, _ = site
    answers[RULES] = httpx.Response(404, headers={"Content-Encoding": "gzip"})
    assert service.preview_source(SourceTest(url=HOME))["listed"] == 2


def test_a_repeated_place_is_counted_once_across_translations(collection, site):
    """Combine location fields and translated entries without listing a place twice."""
    _, service = collection
    answers, _ = site
    two = item(1, "Bonn").replace("</item>", "<g:location>Berlin</g:location></item>")
    answers[FEED] = feed(two, item(1, "Bonn", "Pflege"), item(1, "Aachen"))
    [job] = service.preview_source(SourceTest(url=HOME))["items"]
    assert job["location"] == "Bonn · Berlin · Aachen"
    assert job["title"] == "Nurse"


def test_only_the_last_job_fits_and_changed_ticks_use_the_same_feed(collection, site):
    """Places include the end of the list and the limit applies after both filters."""
    workspace, service = collection
    answers, asked = site
    answers[FEED] = feed(*(item(n) for n in range(1, 2001)), item(2001, "Lübeck", "Cook"))
    preview = service.preview_source(SourceTest(url=HOME))
    assert preview["read"] == preview["on_list"] == preview["listed"] == 2001
    assert {p["name"]: p["jobs"] for p in preview["places"]} == {"Bonn": 2000, "Lübeck": 1}
    typed = {"kind": preview["kind"], "url": HOME, "config": preview["config"]}
    for filters in [{"locations": ["Lübeck"]}, {"titles": ["Cook"]}]:
        found = service.preview_source(SourceTest(**typed, filters=filters))
        assert found["whole_list"] and found["listed"] == 1
        assert found["items"][0]["title"] == "Cook" and found["items"][0]["posting"]
    empty = service.preview_source(SourceTest(**typed, filters={"titles": ["Teacher"]}))
    assert empty["listed"] == 0 and empty["whole_list"] and empty["read"] == 2001
    assert asked == [HOME, RULES, FEED]
    source = service.create_source(
        SourceCreate(**typed, name="Care", filters={"titles": ["Cook"], "locations": ["Lübeck"]})
    )
    assert check(service, source)["result"]["created"] == 1
    assert workspace.list_jobs()["items"][0]["title"] == "Cook"


def test_filtering_all_translations_counts_each_number_once(collection, site):
    """An earlier place or title must not hide a matching translation after the limit."""
    workspace, service = collection
    answers, _ = site
    answers[FEED] = feed(
        item(1, "Bonn", "Cook"),
        *(item(n) for n in range(2, 24)),
        item(1, "Berlin", "Koch"),
        item(22),
    )
    filters = {"titles": ["Koch"], "locations": ["Berlin"]}
    config = {"max_candidates": 20}
    result = service.preview_source(SourceTest(url=HOME, config=config, filters=filters))
    assert result["read"] == result["on_list"] == 23 and result["listed"] == 1
    assert result["items"][0]["title"] == "Koch"
    source = service.create_source(
        SourceCreate(url=HOME, config=config, filters=filters, name="Care")
    )
    assert check(service, source)["result"]["created"] == 1
    [job] = workspace.list_jobs()["items"]
    assert job["title"] == "Koch" and job["location"] == "Bonn · Berlin"


@pytest.mark.parametrize(
    "odd",
    [
        '<atom:link xmlns:atom="http://www.w3.org/2005/Atom" rel="next" href="/more"/>',
        '<link rel="next" href="/more"/>',
        item(2).replace("item>", "entry>"),
        "<total>2</total>",
        '<other:totalResults xmlns:other="urn:count">5</other:totalResults>',
    ],
)
def test_an_incomplete_channel_cannot_close_a_job(collection, site, odd):
    """A complete XML document need not contain the whole job list."""
    workspace, service = collection
    answers, _ = site
    source = service.create_source(SourceCreate(url=HOME, name="Care"))
    check(service, source)
    answers[FEED] = feed(item(1), odd)
    task = check(service, source)
    assert task["state"] == "failed" and "incomplete" in task["error"]
    assert not workspace.db.one("SELECT 1 FROM postings WHERE unlisted_at IS NOT NULL")


def test_only_a_known_board_with_two_complete_empty_feeds_can_close_every_job(collection, site):
    """A generic empty RSS, even twice, cannot establish an empty board."""
    _, service = collection
    answers, _ = site
    source = service.create_source(SourceCreate(url=HOME, name="Care"))
    check(service, source)
    for extra in ["", "<entry/>"]:
        answers[FEED] = feed(extra)
        for _ in range(2):
            assert check(service, source)["state"] == "failed"
    answers[FEED] = feed("<title>Care</title><description>Work at Care</description><ttl>30</ttl>")
    first = check(service, source)["result"]
    assert first["listing_empty"] and not first.get("unlisted")
    assert check(service, source)["result"]["unlisted"] == 2


@pytest.mark.parametrize(
    "fault", ["<notes><item>One</item></notes>", "<extra/>", "<title>Other</title>"]
)
def test_a_bad_job_with_a_number_only_holds_itself_open(collection, site, fault):
    """An extension inside one entry cannot hide either neighboring job."""
    workspace, service = collection
    answers, _ = site
    source = service.create_source(SourceCreate(url=HOME, name="Care"))
    check(service, source)
    answers[FEED] = feed(item(3), item(2).replace("<item>", "<item>" + fault), item(4))
    result = check(service, source)["result"]
    assert result["created"] == 2 and result["unlisted"] == 1 and result["skipped_ads"] == 1
    assert [j["title"] for j in workspace.list_jobs(signal="no_longer_listed")["items"]] == [
        "Nurse"
    ]


def test_a_doubtful_number_prevents_all_closures(collection, site):
    """A duplicate ID field is ambiguous even if both values are well formed."""
    workspace, service = collection
    answers, _ = site
    source = service.create_source(SourceCreate(url=HOME, name="Care"))
    check(service, source)
    answers[FEED] = feed(item(3), item(2).replace("<item>", "<item><g:id>5</g:id>"))
    result = check(service, source)["result"]
    assert result["created"] == 1 and result["skipped_ads"] == 1
    assert not workspace.db.one("SELECT 1 FROM postings WHERE unlisted_at IS NOT NULL")


@pytest.mark.parametrize("encoding", ["Shift_JIS", "GB18030", "unknown-feed-encoding", "utf-16"])
def test_unsupported_encodings_are_plain_format_errors(collection, site, encoding):
    """A bad declaration is recorded by the gate and never retried as a server error."""
    _, service = collection
    answers, _ = site
    source = service.create_source(SourceCreate(url=HOME, name="Care"))
    answers[HOME + "?locale=en_US"] = httpx.Response(200, html=SIGN)
    answers[FEED] = httpx.Response(
        200, content=f'<?xml version="1.0" encoding="{encoding}"?>' + BEGIN + item(1) + END
    )
    with pytest.raises(DomainError) as error:
        service.preview_source(SourceTest(url=HOME + "?locale=en_US"))
    assert error.value.code == "source_format"
    task = check(service, source)
    assert task["state"] == "failed" and task["error"] == error.value.message
    for provider in ("successfactors", "manual"):
        assert service.providers.get(provider)["runtime"]["last_error"] == "source_format"


@pytest.mark.parametrize(
    "asset",
    [
        '<img src="//rmkcdn.successfactors.com/logo.png">',
        '<link href="//rmkcdn.successfactors.com/favicon.ico" rel="icon">',
        '<a href="//rmkcdn.successfactors.com/main.js">Script</a>',
    ],
)
def test_a_picture_or_link_cannot_name_the_board(collection, site, asset):
    """Only resources building the page can prompt confirmation."""
    _, service = collection
    answers, asked = site
    answers[HOME] = httpx.Response(200, html=asset)
    with pytest.raises(DomainError):
        service.create_source(SourceCreate(url=HOME, name="Care"))
    assert asked == [HOME]


def test_an_empty_feed_is_no_confirmation_even_with_a_stylesheet(collection, site):
    """Require a readable job to confirm a new board on its own domain."""
    _, service = collection
    answers, asked = site
    answers[HOME] = httpx.Response(
        200, html='<link href="//rmkcdn.successfactors.com/site.css" rel="stylesheet">'
    )
    answers[FEED] = feed("<title>Care</title><description>Work at Care</description><ttl>30</ttl>")
    with pytest.raises(DomainError):
        service.create_source(SourceCreate(url=HOME, name="Care"))
    assert asked == [HOME, RULES, FEED] and service.list_sources()["total"] == 0


@pytest.mark.parametrize("paced", ["manual", "successfactors"])
def test_a_long_interval_resumes_at_the_feed_and_expires_old_rules(
    collection, site, monkeypatch, paced
):
    """The same task waits between the two charges without starting over forever."""
    _, service = collection
    answers, asked = site
    source = service.create_source(SourceCreate(url=HOME, name="Care"))
    clock = Clock(datetime.now(UTC))
    monkeypatch.setattr(policy.time, "time", clock)
    service.update_provider(
        paced,
        policy.ProviderPatch(
            expected_version=service.providers.get(paced)["version"], min_interval_seconds=10
        ),
    )
    asked.clear()

    def resume(task, seconds):
        """Make the queued task due according to the simulated gate clock."""
        assert task["state"] == "queued"
        clock.advance(seconds)
        service.db.execute("UPDATE tasks SET next_run_at=? WHERE id=?", (now(), task["id"]))
        return check(service, source)

    result = resume(check(service, source), 11)
    assert asked == [RULES, FEED] and result["result"]["created"] == 2
    for provider, expected in [("manual", 5), ("successfactors", 4)]:
        assert service.providers.get(provider)["runtime"]["total_requests"] == expected
    answers[FEED] = feed("<title>Care</title><description>Work at Care</description><ttl>30</ttl>")
    for gone in (0, 2):
        clock.advance(11)
        result = resume(check(service, source), 11)
        assert result["result"]["listing_empty"] and result["result"].get("unlisted", 0) == gone
    clock.advance(11)
    asked.clear()
    task = check(service, source)
    answers[RULES] = httpx.Response(200, text="User-agent: *\nDisallow: /googlefeed.xml")
    assert resume(task, 600)["state"] == "failed" and asked == [RULES, RULES]


def test_even_the_only_ad_can_be_skipped_without_losing_its_number(collection, site):
    """A complete set of clear IDs allows absence independently of usable descriptions."""
    _, service = collection
    answers, _ = site
    source = service.create_source(SourceCreate(url=HOME, name="Care"))
    check(service, source)
    answers[FEED] = feed(item(2).replace("<item>", "<item><extra/>"))
    result = check(service, source)["result"]
    assert result["skipped_ads"] == 1 and result["unlisted"] == 1
    assert not result.get("listing_empty")


def test_a_total_in_the_header_must_agree_and_an_unusable_translation_counts_once(collection, site):
    """A declared count describes entries, while preview counts distinct jobs."""
    _, service = collection
    answers, _ = site
    rows = item(1) + item(1).replace("<item>", "<item><extra/>")
    answers[FEED] = httpx.Response(
        200, content=BEGIN.replace("<channel>", '<channel total="2">') + rows + END
    )
    preview = service.preview_source(SourceTest(url=HOME))
    assert preview["read"] == preview["on_list"] == preview["listed"] == 1
    assert preview["diagnostics"][0]["skipped_ads"] == 1
    source = service.create_source(SourceCreate(url=HOME, name="Care"))
    answers[FEED] = httpx.Response(
        200, content=BEGIN.replace("<channel>", '<channel total="3">') + rows + END
    )
    assert check(service, source)["state"] == "failed"


@pytest.mark.parametrize(
    "header",
    [
        '</jobs?page=2>; rel="next"',
        '</p>; Rel="next"',
        '</p>; REL="alternate NeXt", </p>; REL="last"',
        '</p>; REL="first", </q>; title="Other"; rEL=NEXT',
    ],
)
def test_http_can_also_name_another_page(collection, site, header):
    """The next page is never requested or mistaken for missing jobs."""
    workspace, service = collection
    answers, asked = site
    source = service.create_source(SourceCreate(url=HOME, name="Care"))
    check(service, source)
    answers[FEED] = feed(item(1))
    answers[FEED].headers["Link"] = header
    asked.clear()
    task = check(service, source)
    assert task["state"] == "failed" and "incomplete" in task["error"]
    assert asked == [RULES, FEED]
    assert not workspace.db.one("SELECT 1 FROM postings WHERE unlisted_at IS NOT NULL")


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("title,place", [("Koch", "Bonn"), ("Cook", "Berlin")])
def test_one_number_matches_all_its_places_and_titles(collection, site, reverse, title, place):
    """Choose the text in the matching language whatever the order of the two translations."""
    workspace, service = collection
    answers, asked = site
    versions = [
        item(1, "Berlin", "Koch").replace("Care &amp;amp; support.", "Koch text"),
        item(1, "Bonn", "Cook").replace("Care &amp;amp; support.", "Cook text"),
    ]
    if reverse:
        versions.reverse()
    answers[FEED] = feed(versions[0], *(item(n) for n in range(2, 25)), versions[1])
    preview = service.preview_source(SourceTest(url=HOME, filters={"titles": [title]}))
    assert {row["name"]: row["jobs"] for row in preview["places"]} == {"Bonn": 1, "Berlin": 1}
    typed = {
        "kind": preview["kind"],
        "config": preview["config"],
        "url": HOME,
        "filters": {"titles": [title], "locations": [place]},
    }
    found = service.preview_source(SourceTest(**typed))
    assert asked == [HOME, RULES, FEED]
    assert found["listed"] == 1
    [job] = found["items"]
    assert job["title"] == title and job["posting"] == title + " text"
    source = service.create_source(SourceCreate(**typed, name="Care"))
    assert check(service, source)["result"]["created"] == 1
    [stored] = workspace.list_jobs()["items"]
    assert stored["title"] == title and set(stored["location"].split(" · ")) == {"Berlin", "Bonn"}


def test_the_limit_is_in_order_of_numbers_after_merging_places(collection, site):
    """A place supplied late can make the first number fit ahead of the last one."""
    _, service = collection
    answers, _ = site
    answers[FEED] = feed(
        item(1, "Berlin", "Koch"),
        *(item(n, "Bonn", "Koch") for n in range(2, 22)),
        item(1, "Bonn", "Cook"),
    )
    filters = {"titles": ["Koch"], "locations": ["Bonn"]}
    source = service.create_source(
        SourceCreate(url=HOME, name="Care", config={"max_candidates": 20}, filters=filters)
    )
    result = check(service, source)["result"]
    assert result["listed"] == 21 and result["created"] == 20 and result["result_capped"]
    keys = {row["identity"] for row in service.db.all("SELECT identity FROM postings")}
    assert keys == {f"successfactors:jobs.example.org/:{key}" for key in range(1, 21)}


def test_bad_text_is_skipped_when_a_filter_reaches_it(collection, site, monkeypatch):
    """Use one parse for recognition, preview and changed ticks. Try later usable translations."""
    _, service = collection
    answers, asked = site
    starts = []
    original = successfactors.xml_parser

    def parser(*args):
        """Count feed parses without looking at the network transport."""
        starts.append(1)
        return original(*args)

    monkeypatch.setattr(successfactors, "xml_parser", parser)
    bad = item(4, "Aachen").replace("Care &amp;amp; support.", "")
    answers[FEED] = feed(
        item(1),
        item(2),
        item(3),
        bad,
        item(5, "Aachen").replace("Care &amp;amp; support.", ""),
        item(5, "Aachen", "Cook"),
    )
    result = service.preview_source(SourceTest(url=HOME))
    typed = {"kind": result["kind"], "config": result["config"], "url": HOME}
    only = service.preview_source(SourceTest(**typed, filters={"locations": ["Aachen"]}))
    assert only["listed"] == 1 and only["items"][0]["title"] == "Cook"
    assert only["diagnostics"][0]["skipped_ads"] == 2
    assert service.preview_source(SourceTest(**typed))["listed"] == 5
    assert starts == [1] and asked == [HOME, RULES, FEED]


@pytest.mark.parametrize("paced", [("manual",), ("successfactors",), ("manual", "successfactors")])
def test_a_long_owner_preview_resumes_each_deferred_step(collection, site, monkeypatch, paced):
    """Changing no input makes progress beyond both the page and the robots decision."""
    _, service = collection
    _, asked = site
    clock = Clock(datetime.now(UTC))
    monkeypatch.setattr(policy.time, "time", clock)
    for provider in paced:
        service.update_provider(
            provider,
            policy.ProviderPatch(
                expected_version=service.providers.get(provider)["version"], min_interval_seconds=30
            ),
        )
    for _ in range(2 if "manual" in paced else 1):
        with pytest.raises(policy.ProviderDeferred) as pause:
            service.preview_source(SourceTest(url=HOME))
        assert pause.value.code == "provider_interval"
        clock.advance(31)
    assert service.preview_source(SourceTest(url=HOME))["listed"] == 2
    assert asked == [HOME, RULES, FEED]


def test_preview_does_not_reuse_an_old_grant_or_another_owners_page(collection, site, monkeypatch):
    """Only this owner can continue a deferred preview and stale rules must be rechecked."""
    _, service = collection
    answers, asked = site
    clock = Clock(datetime.now(UTC))
    monkeypatch.setattr(policy.time, "time", clock)
    service.update_provider(
        "successfactors",
        policy.ProviderPatch(
            expected_version=service.providers.get("successfactors")["version"],
            min_interval_seconds=30,
        ),
    )
    with pytest.raises(policy.ProviderDeferred):
        service.preview_source(SourceTest(url=HOME))
    clock.advance(31)
    with acting_as(token_actor("t", "Example", "owner")), pytest.raises(policy.ProviderDeferred):
        service.preview_source(SourceTest(url=HOME))
    assert asked == [HOME, RULES, HOME, RULES]
    clock.advance(120)
    answers[RULES] = httpx.Response(200, text="User-agent: *\nDisallow: /googlefeed.xml")
    with acting_as(token_actor("t", "Example", "owner")), pytest.raises(DomainError) as error:
        service.preview_source(SourceTest(url=HOME))
    assert error.value.code == "robots_denied" and asked[-2:] == [HOME, RULES]


def test_a_circle_counts_all_jobs_and_shows_near_before_ambiguous(collection, site):
    """A nearby job beyond the first three is still in the sample."""
    from chai.jobs.discovery import SourceTest

    answers, _ = site
    answers[FEED] = feed(
        *(
            item(i, city)
            for i, city in enumerate(
                ["office one", "office two", "office three", "Berlin", "Munich"], 1
            )
        )
    )
    result = collection[1].preview_source(
        SourceTest(url=HOME, filters={"circles": [{"id": 2867714, "km": 30}]})
    )
    assert result["listed"] == 4
    assert result["items"][0]["location"] == "Munich"
    assert len(result["place_matches"]) == 5
