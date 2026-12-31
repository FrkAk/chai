"""Saved circles belong to a source and never change by inference."""

import pytest
from pydantic import ValidationError

from chai.errors import DomainError
from chai.jobs.discovery import Filters, SourcePatch
from chai.jobs.discovery.models import SourceRunInput, SourcesSave
from chai.store.operations import restore_database
from jobs.test_collection_runs import make_source, run_next
from jobs.test_places_of_a_list import greenhouse

MUNICH = {"id": 2867714, "km": 30}
BERLIN = {"id": 2950159, "km": 0}
MISSING = {"id": 2147483647, "km": 30}


def test_circles_replace_location_words_only_when_chosen(collection, tmp_path):
    """Retain legacy filters, picked IDs and unrelated edits across a restore."""
    workspace, service = collection
    source = make_source(service, filters={"locations": ["Berlin"], "titles": ["Cook"]})
    assert "circles" not in source["filters"]
    update = service.update_source
    source = update(
        source["id"],
        SourcePatch(expected_version=source["version"], filters={"circles": [MUNICH, BERLIN]}),
    )
    assert source["filters"]["locations"] == []
    assert source["filters"]["titles"] == ["Cook"]
    assert source["circles"][0] == {
        **MUNICH,
        "name": "Munich",
        "state": "Bavaria",
        "country": "Germany",
    }
    assert source["config"]["filters"]["circles"] == [MUNICH, BERLIN]
    service.save_sources(
        SourcesSave(
            items=[
                {
                    "source_id": source["id"],
                    "expected_version": source["version"],
                    "filters": {"titles": ["Nurse"]},
                }
            ]
        )
    )
    saved = service.get_source(source["id"])
    assert saved["filters"]["titles"] == ["Nurse"]
    assert saved["circles"] == source["circles"]
    backup = tmp_path / "sources.sqlite"
    workspace.db.backup(backup)
    cleared = update(
        source["id"],
        SourcePatch(
            expected_version=saved["version"], filters={"circles": [], "locations": ["Berlin"]}
        ),
    )
    assert not cleared["filters"].get("circles")
    assert cleared["filters"]["locations"] == ["Berlin"]
    restore_database(workspace, backup)
    assert service.get_source(source["id"])["filters"] == saved["filters"]


def test_a_missing_city_never_widens_a_check(collection, monkeypatch):
    """Reject an invalid pick or a stale snapshot before the first site request."""
    from chai.jobs import places

    _, service = collection
    _, calls = greenhouse(monkeypatch, service, ["Munich"])
    with pytest.raises(DomainError, match="city"):
        make_source(service, filters={"circles": [MISSING]})
    source = make_source(service, filters={"circles": [MUNICH]})
    service.queue_collection(source["id"])

    def removed(identifier):
        """Simulate a data revision without this place."""
        raise ValueError(identifier)

    monkeypatch.setattr(places, "place", removed)
    assert "city" in service.get_source(source["id"])["circle_error"]
    with pytest.raises(DomainError, match="city"):
        service.run_source(
            SourceRunInput(source_id=source["id"], preview=True, filters={"titles": ["Nurse"]})
        )
    task = run_next(service)
    assert task["state"] == "failed" and "city" in task["error"]
    assert not calls


@pytest.mark.parametrize(
    "value",
    [
        {"id": True, "km": 30},
        {"id": 1, "km": -1},
        {"id": 1, "km": 201},
        {**MUNICH, "name": "Other"},
    ],
)
def test_circle_inputs_use_the_picker_contract(value):
    """Only a positive ID and a distance from zero to 200 km are accepted."""
    with pytest.raises(ValidationError):
        Filters(circles=[value])


def test_trying_a_circle_on_a_saved_board_preserves_the_title_filter(collection, monkeypatch):
    """The preview of a replacement uses the same remaining terms as the edit."""
    _, service = collection
    greenhouse(monkeypatch, service, ["Munich"])
    source = make_source(service, filters={"locations": ["Berlin"], "titles": ["Cook"]})
    result = service.run_source(
        SourceRunInput(source_id=source["id"], preview=True, filters={"circles": [MUNICH]})
    )
    assert result["listed"] == 0
    assert service.get_source(source["id"])["filters"]["locations"] == ["Berlin"]


def test_circle_preview_names_each_ad_and_the_old_matches_at_risk(collection, monkeypatch):
    """Only jobs that pass the other filters count, even beyond the three samples."""
    from chai.jobs.discovery import SourceTest

    _, service = collection
    board, calls = greenhouse(monkeypatch, service, ["London", "", "Potsdam", "Berlin", "Berlin"])
    result = service.preview_source(
        SourceTest(
            **board,
            details=False,
            filters={"circles": [MUNICH, BERLIN], "titles": ["Nurse"]},
            previous_filters={"locations": ["London"]},
        )
    )
    assert calls == ["jobs"]
    assert result["listed"] == 2
    assert [(row["location"], row["match"], row["lost"]) for row in result["place_matches"]] == [
        ("London", "away", True),
        ("", "unclear", False),
        ("Potsdam", "away", False),
        ("Berlin", "near", False),
    ]
    assert [row["location"] for row in result["items"]] == ["Berlin", ""]


def test_circle_run_rotates_after_near_jobs_and_keeps_unclear_jobs(collection, monkeypatch):
    """A resumed check keeps its limit, and later checks reach every uncertain job."""
    import httpx

    from chai.jobs.collectors import policy
    from chai.jobs.discovery import SourceCreate
    from discovery_fixtures import mock_http, open_gate
    from jobs.test_company_boards import TEXT, finish

    workspace, service = collection
    open_gate(service, "workday")
    locations = {"a": "", "b": "Bonn", "c": "Munich", "d": "Unknown", "e": "2 Locations"}
    opened = []

    def send(request):
        """One known office, two unknowns, one distant, and a detail that resolves away."""
        part = request.url.path.split("/")[-1]
        if part == "jobs":
            return httpx.Response(
                200,
                json={
                    "total": len(locations),
                    "jobPostings": [
                        {"title": f"Cook {k}", "externalPath": f"/job/{k}", "locationsText": v}
                        for k, v in locations.items()
                    ],
                },
            )
        opened.append(part)
        return httpx.Response(
            200,
            json={
                "jobPostingInfo": {
                    "location": "London" if part == "e" else locations[part],
                    "jobDescription": TEXT,
                }
            },
        )

    mock_http(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Example",
            kind="workday",
            config={"board": "example.wd5.myworkdayjobs.com/Careers", "max_results": 2},
            filters={"circles": [MUNICH]},
        )
    )
    monkeypatch.setattr(policy, "REQUEST_BATCH_SIZE", 2)
    first = finish(service, source)
    assert first["state"] == "succeeded" and first["attempts"] > 1
    assert opened == ["c", "a"]
    assert first["result"]["postponed_descriptions"] == 2
    finish(service, source)
    assert opened == ["c", "a", "d", "e"]
    assert workspace.list_jobs()["total"] == 3
    assert {
        r["match"]
        for r in workspace.db.all(
            "SELECT json_extract(payload,'$.place_match') AS match FROM postings"
        )
    } == {"near", "unclear"}
    del locations["a"], locations["c"]
    finish(service, source)
    assert [j["title"] for j in workspace.list_jobs(signal="no_longer_listed")["items"]] == [
        "Cook c"
    ]


def test_inline_feed_matches_remote_scope_and_multiple_offices(monkeypatch):
    """An eligible remote or nearby office survives a distant first address."""
    from chai.jobs.discovery import feeds
    from jobs.test_remote_countries import lever

    jobs = [
        lever("near", "London", "GB", "onsite", ["Munich"]),
        lever("far", "London", "GB", "onsite"),
        lever("remote", "Remote", "DE"),
        lever("other", "Remote", "US"),
        lever("unknown", "", None, "onsite"),
    ]
    monkeypatch.setattr(feeds, "_json", lambda *_: jobs)
    source = {"kind": "lever", "config": {"board": "example", "filters": {"circles": [MUNICH]}}}
    assert {r["metadata"]["external_id"] for r in feeds.fetch_postings(source)} == {
        "near",
        "remote",
        "unknown",
    }
    assert len(source["listed_keys"]) == 5


def test_setup_pick_takes_precedence_over_an_old_wish(collection):
    """A picked city changes the suggestion without changing saved sources."""
    from chai.career.preferences import PreferencesService, PreferencesUpdate

    workspace, service = collection
    preferences = PreferencesService(workspace)
    preferences.update_preferences(
        "looking_for", PreferencesUpdate(expected_version=0, items=[{"text": "Where: Dublin"}])
    )
    preferences.update_settings({"expected_version": 0, "city": MUNICH})
    yours = service.source_selection()["yours"]
    assert "Munich" in yours and "Dublin" not in yours


def test_an_observation_follows_the_choice_and_the_owners_correction(collection, monkeypatch):
    """A merge keeps both observations and the surviving job's corrected location."""
    from chai.jobs.discovery import SourceCreate

    workspace, service = collection
    board, _ = greenhouse(monkeypatch, service, ["Munich", "unknown"])
    source = service.create_source(SourceCreate(**board, filters={"circles": [MUNICH]}))
    service.queue_collection(source["id"])
    assert run_next(service)["result"]["created"] == 2

    def results():
        """The decision lives on each observation."""
        return sorted(
            row["decision"]
            for row in workspace.db.all(
                "SELECT json_extract(payload,'$.place_match') AS decision FROM postings"
            )
        )

    assert results() == ["near", "unclear"]
    changed = service.update_source(
        source["id"], SourcePatch(expected_version=source["version"], filters={"circles": [BERLIN]})
    )
    assert results() == ["away", "unclear"]
    job, other = sorted(workspace.list_jobs()["items"], key=lambda j: j["location"] != "Munich")
    job = workspace.update_job(
        job["id"], {"location": "Berlin", "expected_version": job["version"]}
    )
    assert results() == ["near", "unclear"]
    workspace.merge_jobs(other["id"], job["id"], other["version"], job["version"])
    assert results() == ["near", "near"]
    service.update_source(
        source["id"], SourcePatch(expected_version=changed["version"], filters={"circles": []})
    )
    assert not workspace.db.one(
        "SELECT count(*) AS n FROM postings WHERE json_extract(payload,'$.place_match') IS NOT NULL"
    )["n"]


@pytest.mark.parametrize("restricted", [True, False])
def test_a_near_or_unrestricted_copy_wins_over_an_unclear_place(
    collection, monkeypatch, restricted
):
    """The original place and counts survive a merge of observations."""
    from chai.jobs.discovery import SourceCreate

    workspace, service = collection
    board, _ = greenhouse(monkeypatch, service, ["Munich", "Several offices"])
    source = service.create_source(SourceCreate(**board, filters={"circles": [MUNICH]}))
    service.queue_collection(source["id"])
    assert run_next(service)["result"]["created"] == 2
    clear = workspace.list_jobs(unclear=False, include_counts=True)
    assert clear["total"] == clear["unclear_count"] == 1
    (other,) = workspace.list_jobs(unclear=True)["items"]
    assert other["location"] == "Several offices"
    near = (
        clear["items"][0]
        if restricted
        else workspace.ingest_job(
            {"title": "Cook", "location": "Elsewhere", "posting": "Make soup."}
        )
    )
    workspace.merge_jobs(near["id"], other["id"], near["version"], other["version"])
    assert workspace.list_jobs(unclear=True)["total"] == 0
    assert workspace.list_jobs(unclear=False)["total"] == (1 if restricted else 2)


def test_portal_requests_near_before_unknown_and_skips_away(collection, monkeypatch):
    """The search terms stay intact while the detail queue follows the circle."""
    from chai.jobs.discovery import SourceCreate
    from discovery_fixtures import open_gate
    from jobs.test_complete_acquisition import cards, response, transport

    workspace, service = collection
    open_gate(service, "linkedin")
    opened = []

    def send(method, url, **kwargs):
        """Return three cards with the nearest last."""
        if "seeMore" in url:
            html = cards(3)
            for place in ("Unspecified", "Berlin", "Munich"):
                html = html.replace("Example City", place, 1)
            return response(url, 200, html)
        opened.append(url.rstrip("/").split("/")[-1])
        return response(url, 200, '<div class="show-more-less-html__markup">Build software.</div>')

    transport(monkeypatch, send)
    source = service.create_source(
        SourceCreate(
            name="Example",
            kind="sites",
            config={"providers": ["linkedin"], "query": "engineer", "results_wanted": 3},
            filters={"circles": [MUNICH]},
        )
    )
    service.queue_collection(source["id"])
    assert run_next(service)["state"] == "succeeded"
    assert opened == ["3", "1"]
    assert workspace.list_jobs()["total"] == 2


def test_a_merge_keeps_the_remote_scope_of_each_post(collection, monkeypatch):
    """The surviving job's workplace type cannot replace another posting's evidence."""
    from chai.jobs.discovery import SourceCreate, feeds
    from jobs.test_remote_countries import lever

    workspace, service = collection
    row = lever("one", "Berlin", "DE") | {"descriptionPlain": "Maintain the scheduling service."}
    monkeypatch.setattr(feeds, "_json", lambda *_: [row])
    source = service.create_source(
        SourceCreate(
            kind="lever", name="Example", config={"board": "example"}, filters={"circles": [MUNICH]}
        )
    )
    service.queue_collection(source["id"])
    assert run_next(service)["result"]["created"] == 1
    (remote,) = workspace.list_jobs()["items"]
    manual = workspace.ingest_job(
        {"title": "Engineer", "location": "Leipzig", "posting": "Build tools."}
    )
    workspace.merge_jobs(remote["id"], manual["id"], remote["version"], manual["version"])
    assert (
        workspace.db.one(
            "SELECT json_extract(payload,'$.place_match') AS decision FROM postings WHERE source_id=?",
            (source["id"],),
        )["decision"]
        == "near"
    )


def test_a_search_preview_counts_all_providers_without_claiming_a_whole_list(
    collection, monkeypatch
):
    """The cards sampled from two searches are one partial preview."""
    from chai.jobs.collectors import sites
    from chai.jobs.discovery import SourceTest

    def sampled(config, provider, budget, **options):
        """One office per provider."""
        return [
            {
                "title": provider,
                "location": "Munich" if provider == "linkedin" else "London",
                "posting": "Build tools.",
                "url": "https://example.org/job",
                "metadata": {},
            }
        ], budget.diagnostics()

    monkeypatch.setattr(sites, "collect", sampled)
    result = collection[1].preview_source(
        SourceTest(
            kind="sites",
            config={"query": "engineer", "country": "germany", "providers": ["linkedin", "indeed"]},
            filters={"circles": [MUNICH]},
        )
    )
    assert result["whole_list"] is False
    assert result["read"] == 2 and result["listed"] == 1
    assert [row["match"] for row in result["place_matches"]] == ["near", "away"]
