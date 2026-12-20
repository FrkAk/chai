"""Following a d.vinci company board, from a pasted address to later checks."""

import gzip
import json

import httpx
import pytest

from chai.actors import acting_as, token_actor
from chai.errors import DomainError
from chai.jobs.collectors import dvinci
from chai.jobs.discovery import SourceCreate, SourcePatch, SourceTest, feeds
from discovery_fixtures import mock_http, open_gate

HOME = "https://care.example.org/"
RULES = HOME + "robots.txt"
LIST = HOME + "jobPublication/list.json"
SIGN = '<meta name="dvinciVersion" content="1">'
LATIN = {"Content-Type": "text/plain;charset=ISO-8859-1"}


def job(number, place="Bonn", title="Cook", *, opening=None, language="en", home=HOME):
    """One publication and its separate opening number."""
    return {
        "id": number,
        "position": title,
        "language": language,
        "jobPublicationURL": f"{home}{language}/jobs/{number}/care",
        "applicationFormURL": f"{home}{language}/jobs/{number}/apply",
        "tasks": f"<p>{title} &amp; team</p>",
        "jobOpening": {
            "id": opening or 100 + number,
            "type": "DEFAULT",
            "locations": [{"name": place}],
            "company": {"name": "Example Care"},
            "responsibleUser": {"name": "PRIVATE"},
        },
    }


@pytest.fixture
def site(collection, monkeypatch):
    """Unexpected requests, including ad and application pages, fail the test."""
    _, service = collection
    open_gate(service, "manual", "dvinci")
    answers = {
        HOME: httpx.Response(200, html=SIGN),
        RULES: httpx.Response(200, headers=LATIN, content=b"User-agent: *\nAllow: /"),
        LIST: httpx.Response(200, json=[job(1), job(2, "Berlin")]),
    }
    asked = []

    def send(request):
        """Check the client identity and record the order of every request."""
        assert request.method == "GET" and request.headers["user-agent"].startswith("chai/")
        asked.append(str(request.url))
        return answers[asked[-1]]

    mock_http(monkeypatch, send)
    return answers, asked


def check(service, source):
    """Run one check of a saved board."""
    service.queue_collection(source["id"])
    task = service.claim_task("example", kind="collect")
    service.run_task(task, "example")
    return service.get_task(task["id"])


@pytest.mark.parametrize("domain", ["dvinci-hr.com", "dvinci.de", "dvinci-easy.com"])
def test_tenant_needs_only_rules_and_the_public_list(collection, site, domain):
    """Known domains need no HTML lookup or request per ad."""
    _, service = collection
    answers, asked = site
    home = f"https://example.{domain}/"
    answers[home + "robots.txt"] = httpx.Response(404)
    answers[home + "jobPublication/list.json"] = httpx.Response(200, json=[job(3, home=home)])
    result = service.preview_source(SourceTest(url=home + "de/jobs?search=care"))
    assert result["kind"] == "dvinci" and result["config"]["board"] == f"example.{domain}/"
    assert result["automatic_collection"] and result["request_estimate"]["total"] == 2
    assert result["items"][0]["company"] == "Example Care"
    assert "PRIVATE" not in repr(result)
    assert asked == [home + "robots.txt", home + "jobPublication/list.json"]


def test_translations_and_places_cover_the_whole_board_before_the_limit(collection, site):
    """A later translation can match a title and an earlier one a place."""
    workspace, service = collection
    answers, asked = site
    rows = [job(1, "Berlin"), *(job(i) for i in range(2, 26))]
    rows.append(job(26, "Hamburg", "Koch", opening=101, language="de"))
    answers[LIST] = httpx.Response(200, json=rows)
    result = service.preview_source(SourceTest(url=HOME, config={"max_candidates": 20}))
    assert result["whole_list"] and result["listed"] == result["read"] == result["on_list"] == 25
    assert {p["name"]: p["jobs"] for p in result["places"]} == {
        "Bonn": 24,
        "Berlin": 1,
        "Hamburg": 1,
    }
    typed = {"kind": "dvinci", "config": result["config"], "url": HOME}
    filters = {"titles": ["Koch"], "locations": ["Berlin"]}
    narrowed = service.preview_source(SourceTest(**typed, filters=filters, only=[]))
    assert narrowed["listed"] == 1
    [item] = narrowed["items"]
    assert item["title"] == "Koch" and item["posting"] == "Koch & team"
    assert item["url"] == HOME + "de/jobs/26/care"
    assert item["source_key"] == "dvinci:care.example.org/:101"
    assert item["location"] == "Berlin · Hamburg"
    assert asked == [HOME, RULES, LIST]
    assert [
        service.providers.get(p)["runtime"]["total_requests"] for p in ("manual", "dvinci")
    ] == [3, 2]
    source = service.create_source(SourceCreate(**typed, filters=filters, name="Care"))
    assert check(service, source)["result"]["created"] == 1
    assert workspace.list_jobs()["items"][0]["title"] == "Koch"
    assert asked == [HOME, RULES, LIST, RULES, LIST]


def test_only_the_last_place_matches(collection, site):
    """The preview and a saved check apply the candidate cap after place selection."""
    _, service = collection
    answers, _ = site
    answers[LIST] = httpx.Response(200, json=[*(job(i) for i in range(1, 23)), job(23, "Aachen")])
    value = {"url": HOME, "filters": {"locations": ["Aachen"]}, "config": {"max_candidates": 20}}
    result = service.preview_source(SourceTest(**value))
    assert result["listed"] == 1 and result["items"][0]["location"] == "Aachen"
    source = service.create_source(SourceCreate(**value, name="Care"))
    assert check(service, source)["result"]["created"] == 1


@pytest.mark.parametrize(
    "page",
    [
        SIGN + "<title>Sign in</title>",
        SIGN + '<input type="password">',
        SIGN + '<a href="https://jobs.lever.co/example">More</a>',
        "dvinciVersion",
    ],
)
def test_unclear_and_restricted_pages_stop_before_the_list(collection, site, page):
    """A login, a second board or a passing mention never confirms a site."""
    _, service = collection
    answers, asked = site
    answers[HOME] = httpx.Response(200, html=page)
    with pytest.raises(DomainError):
        service.preview_source(SourceTest(url=HOME))
    assert asked == [HOME]


@pytest.mark.parametrize("denied", [False, True])
def test_a_named_portal_checks_the_exact_path_against_root_rules(collection, site, denied):
    """The public abbreviation and long portal name identify the same feed."""
    _, service = collection
    answers, asked = site
    page = HOME + "de/p/care_team/jobs"
    url = HOME + "portal/care_team/jobPublication/list.json"
    answers[page] = httpx.Response(200, html='<html ng-app="dvinci.apps.Dvinci">')
    answers[url] = httpx.Response(200, json=[{**job(2), "jobPublicationURL": page + "/2/cook"}])
    path = "care_team" if denied else "other"
    answers[RULES] = httpx.Response(
        200, headers=LATIN, content=f"User-agent: *\nDisallow: /portal/{path}/".encode()
    )
    if denied:
        with pytest.raises(DomainError) as error:
            service.preview_source(SourceTest(url=page))
        assert error.value.code == "robots_denied" and asked == [page, RULES]
    else:
        result = service.preview_source(SourceTest(url=page))
        assert result["config"]["board"] == "care.example.org/portal/care_team/"
        assert result["items"][0]["url"] == page + "/2/cook"
        assert asked == [page, RULES, url]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(403),
        httpx.Response(200, headers=LATIN, content=b"User-agent: *\nDisallow: /\xe4"),
    ],
)
def test_unreadable_rules_stop_the_check(collection, site, response):
    """Only ASCII has the same interpretation in both encodings."""
    _, service = collection
    answers, asked = site
    answers[RULES] = response
    with pytest.raises(DomainError):
        service.preview_source(SourceTest(url=HOME))
    assert asked == [HOME, RULES]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(403),
        httpx.Response(302, headers={"location": HOME + "login"}),
        httpx.Response(200, json=[]),
        httpx.Response(200, content=b"[{"),
        httpx.Response(200, json=[job(1)], headers={"Link": "</more>; rel=next"}),
        httpx.Response(200, json=[{**job(1), "jobPublicationURL": HOME + "de/jobs/1/apply"}]),
    ],
)
def test_refused_broken_or_empty_lists_cannot_confirm_a_site(collection, site, response):
    """Never follow a redirect, application link or next page."""
    _, service = collection
    answers, asked = site
    answers[LIST] = response
    with pytest.raises(DomainError):
        service.create_source(SourceCreate(url=HOME, name="Care"))
    assert asked == [HOME, RULES, LIST] and service.list_sources()["total"] == 0


def test_a_missing_opening_needs_a_complete_list(collection, site):
    """Keep good rows on a partial list. Confirm a completely empty board twice."""
    workspace, service = collection
    answers, _ = site
    source = service.create_source(SourceCreate(url=HOME, name="Care"))
    assert check(service, source)["result"]["created"] == 2
    answers[LIST] = httpx.Response(200, json=[job(1), None, job(3)])
    partial = check(service, source)["result"]
    assert partial["skipped_ads"] == partial["created"] == 1 and not partial.get("unlisted")
    answers[LIST] = httpx.Response(200, json=[job(1), job(3)])
    assert check(service, source)["result"]["unlisted"] == 1
    answers[LIST] = httpx.Response(200, json=[])
    assert not check(service, source)["result"].get("unlisted")
    assert check(service, source)["result"]["unlisted"] == 2
    assert workspace.list_jobs(signal="no_longer_listed")["total"] == 3


@pytest.mark.parametrize("compressed", [True, False])
def test_bound_wire_and_expanded_list_before_parsing(collection, site, monkeypatch, compressed):
    """A small compressed response cannot expand beyond the listing budget."""
    _, service = collection
    answers, _ = site
    data = json.dumps([job(1)]).encode() + b" " * 2048
    monkeypatch.setattr(dvinci, "MAX_LISTING_BYTES", 1024)
    answers[LIST] = httpx.Response(
        200,
        headers={"Content-Encoding": "gzip" if compressed else "identity"},
        stream=httpx.ByteStream(gzip.compress(data) if compressed else data),
    )
    with pytest.raises(DomainError) as error:
        service.preview_source(SourceTest(url=HOME))
    assert error.value.code == "source_too_large"


def test_an_agent_cannot_choose_a_host_or_open_a_typed_address(collection, site):
    """An owner starts an agent's paused company source."""
    _, service = collection
    _, asked = site
    with acting_as(token_actor("t", "Example", "agent", "discovery")):
        for value in (
            SourceTest(url=HOME),
            SourceTest(url="https://example.dvinci-hr.com/"),
            SourceTest(kind="dvinci", config={"board": "care.example.org/"}),
        ):
            with pytest.raises(DomainError) as error:
                service.preview_source(value)
            assert error.value.code == "address_waits"
        saved = service.create_source(SourceCreate(url=HOME, name="Care", enabled=True))
    assert not asked and saved["kind"] == "auto" and not saved["enabled"]
    enabled = service.update_source(
        saved["id"], SourcePatch(expected_version=saved["version"], enabled=True)
    )
    assert enabled["kind"] == "dvinci" and asked == [HOME, RULES, LIST]


def test_a_sign_in_page_cannot_send_chai_to_a_linked_tenant(collection, site):
    """A link to a recognized host is no substitute for public access."""
    _, service = collection
    answers, asked = site
    answers[HOME] = httpx.Response(
        200, html='<title>Log in</title><a href="https://example.dvinci-hr.com/">Board</a>'
    )
    with pytest.raises(DomainError) as error:
        service.preview_source(SourceTest(url=HOME))
    assert error.value.code == "provider_access" and asked == [HOME]


@pytest.mark.parametrize("board", ["other.example.org/", "care.example.org/portal/other/"])
def test_the_visible_address_and_portal_must_agree(collection, site, board):
    """A saved configuration cannot substitute another employer or portal."""
    _, service = collection
    _, asked = site
    with pytest.raises(DomainError):
        service.preview_source(SourceTest(url=HOME, kind="dvinci", config={"board": board}))
    assert not asked


def test_a_repaired_list_can_be_tested_again_after_a_failed_preview(collection, site):
    """Only keep a usable answer for filter changes."""
    _, service = collection
    answers, asked = site
    answers[LIST] = httpx.Response(200, json=[None])
    with pytest.raises(DomainError):
        service.preview_source(SourceTest(url=LIST))
    row = job(1)
    row["jobOpening"]["locations"] = [{"name": "Bonn"}, {"name": "Berlin"}, {"name": "Bonn"}]
    answers[LIST] = httpx.Response(200, json=[row, job(2, "Aachen")])
    result = service.preview_source(SourceTest(url=LIST, filters={"locations": ["Berlin"]}))
    assert result["listed"] == 1 and result["items"][0]["location"] == "Bonn · Berlin"
    assert asked == [RULES, LIST, RULES, LIST]


def test_a_valid_list_records_all_keys_even_when_only_twenty_jobs_fit(collection, site):
    """A job outside the cap stays listed, even if its translated title changes."""
    workspace, service = collection
    answers, _ = site
    source = service.create_source(
        SourceCreate(url=HOME, name="Care", config={"max_candidates": 20})
    )
    assert check(service, source)["result"]["created"] == 2
    rows = [job(n) for n in range(3, 26)]
    rows.append(job(26, "Bonn", "Koch", opening=101, language="de"))
    answers[LIST] = httpx.Response(200, json=rows)
    result = check(service, source)["result"]
    assert result["created"] == 20 and result["result_capped"]
    assert result["unlisted"] == workspace.list_jobs(signal="no_longer_listed")["total"] == 1


def test_the_archived_ad_keeps_benefits_and_closing_conditions_in_order(collection, site):
    """Keep terms that appear only in the public ad, without duplicating rendered benefits."""
    workspace, service = collection
    answers, _ = site
    row = {
        **job(1),
        "weOffer": "Bus pass",
        "benefits": [
            {"name": "Travel", "description": "Free trains"},
            {"name": "Home office", "description": "<p>Two days a week</p>"},
        ],
        "closingText": "Shift work is required.",
        "renderedContent": {
            "position": {"body": "<h1>Cook</h1><p>Part time</p>"},
            "tasks": {"headline": "Duties", "body": "Cook &amp; team"},
            "weOffer": {
                "headline": "Benefits",
                "body": "<p>Paid lunch</p><p>Travel:</p>Free trains",
            },
            "additionalInformation": {"body": "Training in May"},
            "contact": {"body": "Questions by Friday"},
        },
    }
    answers[LIST] = httpx.Response(200, json=[row])
    source = service.create_source(SourceCreate(url=HOME, name="Care"))
    assert check(service, source)["result"]["created"] == 1
    [stored] = workspace.list_jobs()["items"]
    ad = workspace.get_job(stored["id"])
    assert ad["posting"].replace("\n\n", "\n").splitlines() == [
        "Cook",
        "Part time",
        "Duties",
        "Cook & team",
        "Benefits",
        "Paid lunch",
        "Travel:",
        "Free trains",
        "Home office",
        "Two days a week",
        "Training in May",
        "Shift work is required.",
        "Questions by Friday",
    ]
    assert ad["metadata"]["description_complete"] and "PRIVATE" not in repr(ad)


def test_new_sections_follow_the_ad_and_only_empty_parts_use_raw_text(collection, site):
    """A heading without visible body text can still use the corresponding raw field."""
    _, service = collection
    answers, _ = site
    row = {
        **job(1),
        "closingText": "Bring a hat",
        "benefits": [{"name": "Lunch", "description": "Meals included"}],
        "renderedContent": {
            "faq": {"headline": "First day", "body": "<p>Bring a hat</p>"},
            "tasks": {"headline": "Work", "body": "<br>", "css": "ignored"},
            "empty": {"headline": "Ignore", "body": None},
            "layout": 2,
            "profile": {"body": "Lunch: Meals included"},
        },
    }
    answers[LIST] = httpx.Response(200, json=[row])
    [ad] = service.preview_source(SourceTest(url=HOME))["items"]
    assert ad["posting"].replace("\n\n", "\n").splitlines() == [
        "Work",
        "Cook & team",
        "Lunch: Meals included",
        "First day",
        "Bring a hat",
    ]


@pytest.mark.parametrize(
    "broken",
    [
        {"tasks": None},
        {"tasks": "&#" + "9" * 5000 + ";"},
        {"id": None},
        {"position": ""},
        {"closingText": ["lost"]},
        {"benefits": [{"description": {"text": "lost"}}]},
        {"renderedContent": {"weOffer": {"body": 1}}},
    ],
)
def test_a_known_number_holds_only_its_own_job_open(collection, site, broken):
    """An unreadable ad with an opening number still establishes presence."""
    workspace, service = collection
    answers, _ = site
    source = service.create_source(SourceCreate(url=HOME, name="Care"))
    assert check(service, source)["result"]["created"] == 2
    answers[LIST] = httpx.Response(200, json=[{**job(1), **broken}])
    result = check(service, source)["result"]
    assert result["skipped_ads"] == result["unlisted"] == 1
    [gone] = workspace.list_jobs(signal="no_longer_listed")["items"]
    assert gone["location"] == "Berlin"


def test_an_unfamiliar_opening_type_is_an_ordinary_job(collection, site):
    """Only explicit unsolicited applications are outside the list."""
    _, service = collection
    answers, _ = site
    row = job(1)
    row["jobOpening"]["type"] = "SEASONAL"
    answers[LIST] = httpx.Response(200, json=[row])
    result = service.preview_source(SourceTest(url=HOME))
    assert result["whole_list"] and result["listed"] == 1


def test_only_a_pasted_address_can_name_another_custom_host(collection, site):
    """Stop at a page pointing to a list on a third party's domain."""
    _, service = collection
    answers, asked = site
    other = "https://care.dvinci-hr.com.example.net/"
    url = other + "jobPublication/list.json"
    answers[HOME] = httpx.Response(200, html=f'<a href="{url}">Careers</a>')
    answers[other + "robots.txt"] = httpx.Response(404)
    answers[url] = httpx.Response(200, json=[job(1, home=other)])
    with pytest.raises(DomainError) as error:
        service.preview_source(SourceTest(url=HOME))
    assert error.value.code == "unsupported_source" and asked == [HOME]
    assert service.preview_source(SourceTest(url=url))["listed"] == 1
    tenant = "https://care.dvinci-hr.com/"
    answers[HOME] = httpx.Response(200, html=f'<a href="{tenant}">Careers</a>')
    answers[tenant + "robots.txt"] = httpx.Response(404)
    answers[tenant + "jobPublication/list.json"] = httpx.Response(200, json=[job(2, home=tenant)])
    assert service.preview_source(SourceTest(url=HOME))["config"]["board"] == "care.dvinci-hr.com/"


def test_only_selected_descriptions_are_converted(collection, site, monkeypatch):
    """Skip the wrong place, an unused translation and the matches past the limit."""
    _, service = collection
    answers, _ = site
    rows = [job(1, "Berlin"), job(2), job(3, opening=102), *(job(i) for i in range(4, 25))]
    for row in rows:
        row["tasks"] = f"Read number {row['id']}"
    answers[LIST] = httpx.Response(200, json=rows)
    original = feeds.html_text
    converted = []

    def observe(value):
        """Record conversions of the body separately from titles."""
        if "Read number" in value:
            converted.append(value.strip())
        return original(value)

    monkeypatch.setattr(feeds, "html_text", observe)
    preview = service.preview_source(
        SourceTest(
            kind="dvinci", config={"board": "care.example.org/"}, filters={"locations": ["Bonn"]}
        )
    )
    assert preview["listed"] == 22
    assert converted == ["Read number 2", "Read number 4", "Read number 5"]


def test_unreadable_translation_leaves_room_for_a_complete_one(collection, site):
    """Malformed text cannot supply an ad, even when the other sections look usable."""
    _, service = collection
    answers, _ = site
    answers[LIST] = httpx.Response(
        200,
        json=[
            {**job(1), "closingText": {"broken": True}},
            {
                **job(2, title="Koch", language="de", opening=101),
                "benefits": [{"name": "Fahrkarte", "description": "Auch am Wochenende"}],
                "closingText": "Frühschicht",
            },
        ],
    )
    preview = service.preview_source(SourceTest(url=HOME))
    [ad] = preview["items"]
    assert ad["posting"].replace("\n\n", "\n").splitlines() == [
        "Koch & team",
        "Fahrkarte",
        "Auch am Wochenende",
        "Frühschicht",
    ]
    assert preview["read"] == preview["listed"] == 1 and not preview["whole_list"]
