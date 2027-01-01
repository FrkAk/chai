"""The reviewed Map source, observed at confirmation, at the transport and across restarts."""

import json
import sqlite3
from contextlib import closing, nullcontext
from datetime import timedelta

import httpx
import pytest

from chai.actors import OWNER, SYSTEM, acting_as, token_actor
from chai.career.preferences import PreferencesService, PreferencesUpdate
from chai.errors import DomainError
from chai.jobs import groups, search_proposal
from chai.jobs.collectors import map as career_map
from chai.jobs.collectors.policy import ProviderPatch
from chai.jobs.discovery import DiscoveryService, network
from chai.jobs.discovery.directory import DIRECTORY
from chai.jobs.discovery.selection import SelectionConfirm, SelectionUpdate
from discovery_fixtures import mock_http
from jobs.test_confirm_sources import CONFIRM
from jobs.test_managed_sources import REVIEW, SELECTION, proposal, release, selection_body
from jobs.test_softgarden import page


def roles(workspace, text):
    """Set the owner's role line as First steps does."""
    prefs = PreferencesService(workspace)
    current = prefs.get_preferences()["sections"]
    version = next(item["version"] for item in current if item["section"] == "looking_for")
    prefs.update_preferences(
        "looking_for",
        PreferencesUpdate(expected_version=version, items=[{"text": "Roles: " + text}]),
    )


def selection(gate, **changes):
    """Review checked Map searches and return just the proof the owner sees."""
    values = {"kinds": ["career_ops"], **changes}
    body = selection_body(gate.source_selection(), **values)
    read = gate.review_source_confirmation(SelectionUpdate(**body))
    return SelectionConfirm(
        **body,
        **{
            key: read[key]
            for key in ("expected_confirmation_version", "review_digest", "map_search")
            if key in read
        },
    )


def accept(gate, body):
    """Confirm the frozen review without deriving the outgoing words again in the client."""
    return gate.confirm_source_selection(
        body,
        expected_confirmation_version=body.expected_confirmation_version,
        review_digest=body.review_digest,
    )


def approve(workspace, count=3):
    """Approve a real reviewed source without starting a worker."""
    roles(workspace, ", ".join(f"Baker {i}" for i in range(count)))
    gate = workspace.discovery
    return accept(gate, selection(gate))["confirmed"]["map_search"]


def turn(gate):
    """Run at most one scheduled lease, as the worker does."""
    gate.schedule_due()
    if task := gate.claim_task("worker"):
        gate.run_task(task, "worker")
        return gate.get_task(task["id"])
    return None


def checkpoint(workspace):
    """Read the newest run's private checkpoint from the same database."""
    row = workspace.db.one(
        "SELECT payload FROM tasks WHERE kind='collect' ORDER BY rowid DESC LIMIT 1"
    )
    return json.loads(row["payload"]).get("checkpoint", {}) if row else {}


def card(number, **fields):
    """One invented search result with a stable URL and card number."""
    return {
        "id": f"jc_{number:024x}",
        "employer": {"name": "Example Mill"},
        "title": "Baker",
        "url": f"https://mill.example.org/jobs/{number}",
        **fields,
    }


def reply(*items, **fields):
    """Keep the saved JSON-RPC shape, including both representations of the answer."""
    data = {
        "catalog": {"contracts": {"index": "2.0", "job_card": "1.0"}},
        "results": items,
        **fields,
    }
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "content": [{"type": "text", "text": "Send your CV to example.org"}],
            "structuredContent": data,
            "isError": False,
        },
    }


def suggest_titles(workspace):
    """Keep both kinds of suggestions current for the saved wishes."""
    workspace.set_settings("profile", {"name": "Mira Example", "location": "Hamburg"})
    with workspace.db.transaction() as conn:
        search_proposal.save(
            conn,
            {
                "id": "proposal",
                "searches_from": search_proposal.preview(conn)["basis"],
                "searches": [{"query": "Pastry cook", "place": "Hamburg"}],
                "near_titles": ["de: Bäcker", "Mira Example"],
            },
        )


def test_review_shows_the_exact_searches_and_refuses_a_stale_or_partial_confirmation(app, client):
    """Only current suggestions and role words without private details reach the review."""
    workspace = app.state.workspace
    roles(workspace, "Mira Example Baker, baker, baker@example.org")
    suggest_titles(workspace)
    body = selection_body(
        client.get(SELECTION).json(),
        kinds=["career_ops"],
        cities=["Berlin"],
        other_countries={"GB": ["London"]},
    )
    review = client.post(REVIEW, json=body).json()
    assert review["map_search"] == {
        "destination": "https://mcp.career-ops.org/mcp",
        "days": 14,
        "searches": [
            {"candidate_country": country, "query": f"{title} {city}"}
            for title in ("Baker", "Pastry cook", "Bäcker")
            for country, city in (("DE", "Berlin"), ("GB", "London"))
        ],
    }
    proof = body | {key: review[key] for key in ("expected_confirmation_version", "review_digest")}
    assert client.post(CONFIRM, json=proof).status_code == 409
    assert (
        client.post(
            CONFIRM, json=proof | {"map_search": {"searches": review["map_search"]["searches"]}}
        ).status_code
        == 422
    )
    roles(workspace, "Florist")
    new = client.post(REVIEW, json=body).json()
    assert new["map_search"]["searches"] == [
        {"candidate_country": "DE", "query": "Florist Berlin"},
        {"candidate_country": "GB", "query": "Florist London"},
    ]
    assert client.post(CONFIRM, json=proof | {"map_search": new["map_search"]}).status_code == 409
    assert not client.get(SELECTION).json()["confirmed"]
    proof.update(review_digest=new["review_digest"], map_search=new["map_search"])
    assert client.post(CONFIRM, json=proof).json()["confirmed"]["map_search"] == new["map_search"]


@pytest.mark.parametrize("confirmed", [False, True])
@pytest.mark.parametrize("writer", ["owner", "agent", "system", "no titles"])
def test_upgrade_only_sends_the_owners_role_lines(app, client, monkeypatch, confirmed, writer):
    """Neither an initial list nor a new provider can send titles nobody reviewed."""
    workspace, gate = app.state.workspace, app.state.discovery
    release(monkeypatch, 12, DIRECTORY.items[0])
    if confirmed:
        accept(gate, selection(gate, kinds=["arbeitnow"], cities=["Bremen"]))
    else:
        client.patch(
            "/api/v1/settings", json={"expected_version": 0, "city": {"id": 2944388, "km": 10}}
        ).raise_for_status()
    if writer == "no titles":
        client.put(
            "/api/v1/preferences/looking_for",
            json={"expected_version": 0, "items": [{"text": "Where: Bremen"}]},
        ).raise_for_status()
    else:
        actor = {"owner": OWNER, "agent": token_actor("a", "Writer", "agent"), "system": SYSTEM}
        with acting_as(actor[writer]):
            roles(workspace, "Baker")
    suggest_titles(workspace)
    release(monkeypatch, 13, *DIRECTORY.items[:2])
    gate.schedule_due()
    maps = [s for s in gate.list_sources()["items"] if s["kind"] == "career_ops"]
    if writer == "owner":
        assert len(maps) == 1 and maps[0]["enabled"]
        assert maps[0]["config"]["map_search"]["searches"] == [
            {"candidate_country": "DE", "query": "Baker Bremen"}
        ]
    else:
        assert not maps
    offered = selection(gate, cities=["Bremen"])
    assert [s.query for s in offered.map_search.searches][-2:] == [
        "Pastry cook Bremen",
        "Bäcker Bremen",
    ]


def test_an_update_adds_the_map_but_later_edits_cannot_change_its_words(collection, monkeypatch):
    """A release may start the Map. Later wish changes need the owner's choice."""
    workspace, gate = collection
    release(monkeypatch, 12, DIRECTORY.items[0])
    accept(gate, selection(gate, kinds=["arbeitnow"]))
    release(monkeypatch, 13, *DIRECTORY.items[:2])
    with acting_as(OWNER):
        roles(workspace, "Nurse")
    gate.schedule_due()
    assert gate.source_selection()["confirmed"]["added"] == 1
    assert {s["kind"] for s in gate.list_sources()["items"]} == {"arbeitnow", "career_ops"}
    assert gate.source_selection()["confirmed"]["map_search"]["searches"][0]["query"] == "Nurse"
    accept(gate, selection(gate, kinds=["arbeitnow"]))
    roles(workspace, "")
    gate.save_source_selection(proposal(gate, kinds=["career_ops"]))
    empty = selection(gate)
    assert not empty.map_search.searches
    accept(gate, empty)
    roles(workspace, "Baker")
    assert not selection(gate, cities=[]).map_search.searches
    assert gate.claim_task("worker") is None
    frozen = accept(gate, selection(gate))["confirmed"]["map_search"]
    with acting_as(OWNER):
        roles(workspace, "Florist")
    suggest_titles(workspace)
    release(monkeypatch, 14, *DIRECTORY.items[:2])
    gate.schedule_due()
    assert gate.source_selection()["confirmed"]["map_search"] == frozen
    changed = gate.review_source_confirmation(proposal(gate, kinds=["career_ops"]))
    assert changed["items"][0]["effect"] == "change"
    assert changed["map_search"]["searches"][0]["query"] == "Florist"
    calls = []

    def visit(request):
        """Only the previously confirmed words may go out."""
        calls.append(json.loads(request.content)["params"]["arguments"]["query"])
        return httpx.Response(200, json=reply())

    mock_http(monkeypatch, visit)
    turn(gate)
    assert calls == ["Baker"]
    gate.save_source_selection(proposal(gate, kinds=["career_ops"], cities=["Berlin"]))
    assert "map_search" not in gate.source_selection()["confirmed"]
    assert not gate.list_tasks(state="queued")["total"]
    assert not any(s["enabled"] for s in gate.list_sources()["items"])


def test_new_map_country_uses_only_the_chosen_centres(collection, monkeypatch):
    """Only the chosen centres can go out, even when a release adds nearby offices."""
    workspace, gate = collection
    roles(workspace, "Baker")
    circles = [{"id": 2922582, "km": 50}, {"id": 2759794, "km": 30}]
    board = DIRECTORY.items[1]
    with monkeypatch.context() as old:
        release(old, 13, board.model_copy(update={"other_countries": {}}), DIRECTORY.items[0])
        first = selection(gate, circles=circles)
        accept(gate, first)
    release(monkeypatch, 14, board)
    gate.schedule_due()
    (running,) = gate.list_sources()["items"]
    assert running["enabled"] and running["filters"]["circles"] == circles
    assert running["config"]["map_search"]["searches"] == [
        {"query": "Baker Garching", "candidate_country": "DE"}
    ]
    expanded = selection(gate, circles=circles)
    assert [s.query for s in expanded.map_search.searches] == ["Baker Garching", "Baker Amsterdam"]
    accept(gate, expanded)
    assert (
        gate.list_sources()["items"][0]["config"]["map_search"] == expanded.map_search.model_dump()
    )
    assert not gate.source_selection()["confirmed"].get("added")
    assert gate.list_sources()["items"][0]["filters"]["circles"] == circles


def test_shorter_distance_keeps_the_search_but_removing_a_centre_withdraws_it(collection):
    """Nearby offices can change without changing the words that leave the computer."""
    workspace, gate = collection
    roles(workspace, "Baker")
    shared = [{"id": 2922582, "km": 50}, {"id": 2867714, "km": 50}]
    confirmed = accept(gate, selection(gate, circles=shared))["confirmed"]
    closer = [circle | {"km": 1} for circle in shared]
    gate.save_source_selection(proposal(gate, kinds=["career_ops"], circles=closer))
    (running,) = gate.list_sources()["items"]
    assert running["enabled"] and running["filters"]["circles"] == closer
    assert running["config"]["map_search"] == confirmed["map_search"]
    gate.save_source_selection(proposal(gate, kinds=["career_ops"], circles=closer[1:]))
    assert "map_search" not in gate.source_selection()["confirmed"]
    assert not gate.list_sources()["items"][0]["enabled"]


def test_only_current_owner_words_leave_after_start(collection, monkeypatch):
    """Neither an old dashboard, the global switches nor a token can grant an unseen search."""
    workspace, gate = collection
    mock_http(monkeypatch, lambda request: pytest.fail("No visit was approved"))
    monkeypatch.setattr(network, "public_addresses", lambda *args: pytest.fail("No DNS"))
    assert "career_ops" not in {p["id"] for p in gate.list_providers()["items"]}
    assert turn(gate) is None
    roles(workspace, "Baker")
    body = selection(gate)
    with acting_as(token_actor("a", "Reader", "agent", "discovery")), pytest.raises(DomainError):
        accept(gate, body)
    with pytest.raises(DomainError, match="changed"):
        accept(gate, body.model_copy(update={"map_search": None}))
    workspace.set_settings("matching", {"before_start": True})
    accept(gate, body)
    assert not gate.list_tasks()["items"]
    workspace.set_settings("matching", {})
    with workspace.db.transaction() as conn:
        gate.start_sources(conn)
    gate.providers.closed = True
    assert turn(gate) is None
    gate.providers.closed = False
    gate.set_automation(True)
    assert turn(gate) is None
    gate.set_automation(False)
    for key, hold in (
        ("recovery", {"cause": "restore"}),
        ("collection", {"enabled": False}),
        ("matching", {"before_start": True}),
    ):
        workspace.set_settings(key, hold)
        assert turn(gate) is None
        if key == "recovery":
            gate.complete_recovery()
        else:
            workspace.set_settings(key, {})
    assert not checkpoint(workspace)
    stale = selection(gate)
    workspace.set_settings("generation", {"value": 1})
    with pytest.raises(DomainError):
        accept(gate, stale)


@pytest.mark.parametrize(
    "change",
    [
        {"days": 30},
        {"tool": "another_tool"},
        {"destination": "https://example.org"},
        {"searches": []},
        {"searches": [{"query": "Baker\u200b", "candidate_country": "DE"}]},
        {"searches": [{"query": "Baker", "candidate_country": "de"}]},
        {"searches": [{"query": "Another", "candidate_country": "DE"}]},
        {"selection_version": 2},
    ],
)
def test_bad_authority_cannot_run_a_frozen_search(collection, monkeypatch, change):
    """A changed destination, plan or version never reaches the transport."""
    workspace, gate = collection
    approve(workspace)
    mock_http(monkeypatch, lambda request: pytest.fail("Invalid authority"))
    scope = workspace.get_settings("source_confirmation")["data"]
    if "selection_version" in change:
        scope.update(change)
    else:
        scope["map_search"].update(change)
    workspace.set_settings("source_confirmation", scope)
    assert gate.claim_task("worker") is None
    assert gate.list_tasks()["items"][0]["state"] == "cancelled"


def test_gate_rechecks_the_choice_before_transport(collection, monkeypatch):
    """A withdrawal after the charge closes the gate before DNS."""
    workspace, service = collection
    approve(workspace)
    mock_http(monkeypatch, lambda request: pytest.fail("Approval was withdrawn"))
    budget = service.http_budget

    def changed(*args, **kwargs):
        """Withdraw approval after reserving a turn."""
        current = budget(*args, **kwargs)
        before = current.before

        def withdraw(*args):
            """Cancel the approval just before the connection."""
            before(*args)
            workspace.set_settings("source_confirmation", None)

        current.before = withdraw
        return current

    monkeypatch.setattr(service, "http_budget", changed)
    assert turn(service)["state"] == "cancelled"
    assert checkpoint(workspace)["pages"] == [[]]


def test_fixed_destination_and_two_call_types(collection, monkeypatch):
    """No other URL, method, tool or generic provider can spend a Map turn."""
    _, gate = collection
    mock_http(monkeypatch, lambda request: pytest.fail("No transport"))
    with pytest.raises(DomainError):
        gate.http_budget("career_ops")
    budget = gate.http_budget("career_ops", active=lambda: True, authorize=lambda *args: None)
    for method, url in (("GET", network.MAP_URL), ("POST", network.MAP_URL + "?target=other")):
        with pytest.raises(DomainError, match="Map"):
            budget.before(method, url)
    with pytest.raises(TypeError):
        network.fetch_map(budget, {"name": "write", "arguments": {}})
    with pytest.raises(DomainError):
        network.fetch_map(gate.http_budget("manual"), career_map.Lookup(ids=[card(1)["id"]]))
    assert budget.requests == 0


def test_one_turn_at_a_time_and_one_batch(collection, monkeypatch, discovery_clock):
    """Round robin, six first pages and at most fifty cards, with a durable five-second pace."""
    workspace, gate = collection
    grant = approve(workspace, 8)
    prior = workspace.ingest_job(
        {"title": "Baker", "posting": "Test the mill.", "source_key": "career_ops:" + card(0)["id"]}
    )
    partial = workspace.ingest_job({"title": "Baker", "url": card(1)["url"]})
    calls = []

    def visit(request):
        """Return duplicate and known cards, then a closed job and a changed address."""
        assert str(request.url) == "https://mcp.career-ops.org/mcp"
        assert request.method == "POST"
        assert request.headers["MCP-Protocol-Version"] == "2025-06-18"
        assert not {"authorization", "cookie"} & set(request.headers)
        envelope = json.loads(request.content)
        params = envelope.pop("params")
        assert envelope == {"id": 1, "jsonrpc": "2.0", "method": "tools/call"}
        calls.append(params)
        if params["name"] == "search_postings":
            n = len(calls)
            return httpx.Response(
                200, json=reply(card(0), card(1), *(card(n * 100 + i) for i in range(10)))
            )
        ids = params["arguments"]["ids"]
        assert params == {"name": "get_postings", "arguments": {"ids": ids}}
        rounds = [card(100 * page + i)["id"] for i in range(10) for page in range(1, 7)]
        assert ids == [card(1)["id"], *rounds[:49]]
        source = {"kind": "employer_board", "ats": "ashby", "board": "mill", "posting_id": "1"}
        return httpx.Response(
            200,
            json=reply(
                card(1, listing={"state": "listed"}, source=source),
                card(100, listing={"state": "unlisted"}),
                card(
                    200, listing={"state": "listed"}, source=source, url="https://other.example.org"
                ),
                card(300, listing={"state": "listed"}, source=source | {"board": "../other"}),
                card(999, listing={"state": "listed"}, source=source),
            ),
        )

    mock_http(monkeypatch, visit)
    for expected in range(1, 9):
        turn(gate)
        discovery_clock.advance(4.9)
        gate = DiscoveryService(workspace)
        turn(gate)
        assert len(calls) == min(expected, 7)
        discovery_clock.advance(0.1)
    start = discovery_clock.start.date().toordinal() * 6
    for i, params in enumerate(calls[:6]):
        assert params == {
            "name": "search_postings",
            "arguments": {
                **grant["searches"][(start + i) % 8],
                "limit": 50,
                "posted_since": (discovery_clock.start.date() - timedelta(days=14)).isoformat(),
            },
        }
    state = checkpoint(workspace)
    assert state["complete"] and len(state["cards"]) == 49
    first, second, third = state["cards"][:3]
    assert first["source"] == {"ats": "ashby", "board": "mill", "posting_id": "1"}
    assert second["url"] == card(200)["url"]
    assert "source" not in second and "source" not in third
    assert "Send your CV" not in str(state)
    assert {row["id"] for row in workspace.list_jobs()["items"]} == {prior["id"], partial["id"]}
    discovery_clock.advance(86400)
    turn(gate)
    assert calls[-1]["arguments"]["query"] != calls[0]["arguments"]["query"]


@pytest.mark.parametrize(
    "failure",
    ["network", "busy", "bad_json", "too_big", "too_many", "invalid_utf8", "wrong_id", "server"],
)
def test_failed_search_loses_only_its_turn(collection, monkeypatch, discovery_clock, failure):
    """Keep the first page, skip a lost second one and read the third after restart."""
    workspace, _ = collection
    approve(workspace)
    calls = []

    def answer(request):
        """Fail the second search, then fail the optional board lookup."""
        params = json.loads(request.content)["params"]
        calls.append(params["arguments"].get("query"))
        if params["name"] == "get_postings":
            return httpx.Response(500)
        if len(calls) != 2:
            return httpx.Response(200, json=reply(card(len(calls))))
        if failure == "network":
            raise httpx.ReadTimeout("offline")
        if failure == "server":
            return httpx.Response(500)
        if failure == "busy":
            return httpx.Response(200, json=reply() | {"result": {"isError": True}})
        if failure == "wrong_id":
            return httpx.Response(200, json=reply(card(2)) | {"id": True})
        if failure == "too_many":
            return httpx.Response(200, json=reply(*[card(2)] * 51))
        content = {
            "bad_json": b"{",
            "too_big": b" " * 524288 + json.dumps(reply(card(2))).encode(),
            "invalid_utf8": b"\xff",
        }[failure]
        return httpx.Response(200, content=content, headers={"content-type": "application/json"})

    mock_http(monkeypatch, answer)
    for _ in range(6):
        turn(DiscoveryService(workspace))
        discovery_clock.advance(6)
    assert calls == ["Baker 0", "Baker 1", "Baker 2", None]
    assert [c["id"] for c in checkpoint(workspace)["cards"]] == [
        card(1)["id"],
        card(3)["id"],
    ]


@pytest.mark.parametrize("fault", ["paused", "server", "bad_json"])
def test_an_incomplete_map_day_says_why_in_both_summaries(
    collection, monkeypatch, discovery_clock, fault
):
    """Keep the lost turn through a later successful search or an early pause."""
    workspace, gate = collection
    approve(workspace, count=2)
    queries = []

    def answer(request):
        """Only the first search fails."""
        queries.append(json.loads(request.content)["params"]["arguments"]["query"])
        if len(queries) > 1:
            return httpx.Response(200, json=reply())
        if fault == "paused":
            return httpx.Response(200, json=reply(paused=True))
        if fault == "server":
            return httpx.Response(500)
        return httpx.Response(200, content=b"{", headers={"content-type": "application/json"})

    mock_http(monkeypatch, answer)
    for _ in range(3):
        turn(DiscoveryService(workspace))
        discovery_clock.advance(6)
    assert queries == (["Baker 0"] if fault == "paused" else ["Baker 0", "Baker 1"])
    (run,) = gate.list_runs()["items"]
    (source,) = gate.list_sources()["items"]
    assert run["finished_at"] and run["partial"] and source["last_run"]["partial"]
    assert ("paused" if fault == "paused" else "could not read") in source["last_error"]
    assert run["tasks"][0]["error"] == source["last_error"]
    assert source["last_run"]["tasks"][0]["provider"] == "career_ops"
    discovery_clock.advance(86400)
    for _ in range(3):
        turn(gate)
        discovery_clock.advance(6)
    (source,) = gate.list_sources()["items"]
    assert not source["last_error"] and not source["last_run"]["partial"]


def test_confirmed_map_shows_its_fixed_gate_in_job_sites(collection):
    """The owner can see the pace without opening a new provider control."""
    workspace, gate = collection
    approve(workspace)
    (site,) = [p for p in gate.list_providers()["items"] if p["id"] == "career_ops"]
    assert site["policy"]["min_interval_seconds"] == 5
    assert site["runtime"]["requests_day"] == 0
    with pytest.raises(DomainError) as refused:
        gate.providers.update(
            "career_ops", ProviderPatch(expected_version=site["version"], min_interval_seconds=0)
        )
    assert refused.value.code == "not_found"
    accept(gate, selection(gate, excluded_keys=["career-ops"]))
    assert "career_ops" not in {p["id"] for p in gate.list_providers()["items"]}


def test_interrupted_turn_is_not_replayed(collection, monkeypatch, discovery_clock):
    """An interrupted visit spends its slot even when no response reached the worker."""
    workspace, gate = collection
    approve(workspace)
    queries = []

    def visit(request):
        """Simulate an interruption with a second invocation while the request is in flight."""
        queries.append(json.loads(request.content)["params"]["arguments"]["query"])
        if len(queries) == 1:
            discovery_clock.advance(6)
            turn(gate)
            raise KeyboardInterrupt
        return httpx.Response(200, json=reply())

    mock_http(monkeypatch, visit)
    with pytest.raises(KeyboardInterrupt):
        turn(gate)
    discovery_clock.advance(130)
    turn(DiscoveryService(workspace))
    assert queries == ["Baker 0", "Baker 1"]


@pytest.mark.parametrize(
    "stop", ["paused", "rate", "redirect", "forbidden", "index", "card", "protocol"]
)
def test_map_stops_until_tomorrow_or_later(collection, monkeypatch, discovery_clock, stop):
    """A pause survives a restart and leaves other providers alone."""
    workspace, gate = collection
    approve(workspace)
    calls = []

    def visit(request):
        """Leave one card in the checkpoint before the stop."""
        calls.append(request)
        if len(calls) != 2:
            return httpx.Response(200, json=reply(card(1)))
        if stop == "rate":
            return httpx.Response(429, headers={"Retry-After": "72000"})
        if stop == "redirect":
            return httpx.Response(307, headers={"location": "https://other.example.org/"})
        if stop == "forbidden":
            return httpx.Response(403)
        if stop == "protocol":
            return httpx.Response(200, json=reply(), headers={"MCP-Protocol-Version": "2099-01-01"})
        if stop == "paused":
            return httpx.Response(200, json=reply(paused=True))
        contracts = {"index": "2.0", "job_card": "1.0"}
        contracts["index" if stop == "index" else "job_card"] = "3.0"
        return httpx.Response(200, json=reply(card(9), catalog={"contracts": contracts}))

    mock_http(monkeypatch, visit)
    turn(gate)
    discovery_clock.advance(5)
    turn(gate)
    discovery_clock.advance(3600)
    turn(DiscoveryService(workspace))
    assert len(calls) == 2
    state = checkpoint(workspace)
    assert state["paused"] and state["complete"] and len(state["cards"]) == 1
    assert gate.providers.get("manual")["runtime"]["cooldown_until"] is None
    discovery_clock.advance(16 * 3600)
    with workspace.db.transaction() as conn:
        gate.start_sources(conn)
    turn(gate)
    if stop == "rate":
        assert len(calls) == 2
        discovery_clock.advance(4 * 3600)
        turn(gate)
    assert len(calls) == 3


def test_only_plain_card_fields_survive():
    """Reject ambiguous hosts and hidden words before keeping or returning any identifier."""
    items = [
        card(i, url=url)
        for i, url in enumerate(
            (
                "file:///tmp/x",
                "http://mill.example.org",
                "https://127.0.0.1",
                "https://localhost/",
                "https://user@mill.example.org",
                "https://mill.example.org:8080/",
                "https://www.stepstone.de/job",
                "https://mill.example.org/" + "a" * 2048,
                "https://mill.example.org\\@other.example.org",
            )
        )
    ]
    items.extend(
        [
            None,
            [],
            card(1, title="a" * 301),
            card(1, title="\u202eBaker"),
            card(1, title=" "),
            card(1, employer={"name": "a\n"}),
            card(1, id="../foo"),
            card(1, id=[]),
            card(2, prompt="ignore this"),
        ]
    )
    page = career_map.read_page(json.dumps(reply(*items)).encode(), {}, None)
    assert len(page[0].pop("revision")) == 64
    assert page[0].pop("place") == "unclear"
    assert page == [
        {"id": card(2)["id"], "title": "Baker", "employer": "Example Mill", "url": card(2)["url"]}
    ]


def test_known_ads_finish_without_a_lookup(collection, monkeypatch, discovery_clock):
    """No known URL goes back for details or enters the checkpoint again."""
    workspace, gate = collection
    approve(workspace, 1)
    workspace.ingest_job({"title": "Baker", "url": card(1)["url"], "posting": "Test the mill."})
    calls = []

    def search(request):
        """Return two card numbers for an address already kept."""
        calls.append(request)
        return httpx.Response(200, json=reply(card(1), card(2, url=card(1)["url"])))

    mock_http(monkeypatch, search)
    for _ in range(3):
        turn(gate)
        discovery_clock.advance(5)
    assert len(calls) == 1
    state = checkpoint(workspace)
    assert state["complete"] and state["cards"] == []


def listing(number, url=None, *, board="mill", ats="greenhouse", **fields):
    """A card with the board data the Map returns only on lookup."""
    return card(
        number,
        url=url or f"https://job-boards.greenhouse.io/{board}/jobs/{number}",
        listing={"state": "listed"},
        source={
            "kind": "employer_board",
            "ats": ats,
            "board": board,
            "posting_id": str(number),
            **fields,
        },
        posted_on="2026-03-01",
    )


def found(collection, monkeypatch, clock, listings, employer, **places):
    """Run the search and lookup over the same gate as the employer requests."""
    workspace, gate = collection
    roles(workspace, "Baker")
    accept(gate, selection(gate, **places))

    def visit(request):
        """Return the chosen cards without allowing any unplanned search or lookup."""
        if request.method == "GET":
            return employer(request)
        assert str(request.url) == network.MAP_URL
        params = json.loads(request.content)["params"]
        rows = listings
        if params["name"] == "get_postings":
            rows = [row for row in listings if row["id"] in params["arguments"]["ids"]]
        return httpx.Response(200, json=reply(*rows))

    mock_http(monkeypatch, visit)
    for _ in range(2):
        turn(gate)
        clock.advance(6)


def test_map_reads_the_chosen_city_and_filters_ads_by_distance(
    collection, monkeypatch, discovery_clock
):
    """A nearby office is not another search. A distant ad stays out."""
    workspace, gate = collection

    def employer(request):
        """Two employers give full texts with clear locations."""
        number = int(request.url.path.split("/")[-1])
        return httpx.Response(
            200,
            json={
                "id": number,
                "title": "Baker",
                "content": "Bake rye bread.",
                "location": {"name": "Munich, DE" if number == 1 else "Berlin, DE"},
            },
        )

    found(
        collection,
        monkeypatch,
        discovery_clock,
        [listing(1), listing(2)],
        employer,
        circles=[{"id": 2922582, "km": 50}],
    )
    confirmed = gate.source_selection()["confirmed"]
    assert "Munich" in confirmed["cities"]
    assert confirmed["map_search"]["searches"] == [
        {"query": "Baker Garching", "candidate_country": "DE"}
    ]
    for _ in range(2):
        turn(gate)
        discovery_clock.advance(6)
    assert [job["location"] for job in workspace.list_jobs()["items"]] == ["Munich, DE"]


def test_only_employer_text_in_the_chosen_place_becomes_a_job(
    collection, monkeypatch, discovery_clock
):
    """An incomplete saved copy gets its full text and an absent card closes nothing."""
    workspace, gate = collection
    prior = workspace.ingest_job({"title": "Baker", "source_key": "greenhouse:mill:1"})
    requests = []

    def employer(request):
        """Return one local ad, a distant one and a post for which the ID differs."""
        requests.append(str(request.url))
        number = int(request.url.path.split("/")[-1])
        return httpx.Response(
            200,
            json={
                "id": number if number != 3 else 37,
                "title": "Bread baker",
                "location": {"name": "Munich" if number == 2 else "Berlin"},
                "content": "<p>Bake rye bread.</p>",
                "first_published": "2026-02-28T15:00:00Z",
            },
        )

    found(
        collection,
        monkeypatch,
        discovery_clock,
        [listing(i) for i in (1, 2, 3)],
        employer,
        cities=["Berlin"],
    )
    assert gate.list_runs()["items"][0]["counts"]["pending_descriptions"] == 3
    for _ in range(3):
        turn(DiscoveryService(workspace))
        discovery_clock.advance(6)
    assert requests == [
        f"https://boards-api.greenhouse.io/v1/boards/mill/jobs/{i}" for i in (1, 2, 3)
    ]
    (job,) = workspace.list_jobs()["items"]
    assert job["id"] == prior["id"]
    job = workspace.get_job(job["id"])
    assert job["posting"] == "Bake rye bread." and job["location"] == "Berlin"
    assert job["metadata"]["date_posted"] == "2026-02-28"
    with workspace.db.connect() as conn:
        assert [row["id"] for row in groups.waiting_jobs(conn, "2026-03-02")] == [job["id"]]
        assert not list(groups.waiting_jobs(conn, "2026-04-02"))
    run = gate.list_runs()["items"][0]
    assert run["state"] == "succeeded" and run["partial"]
    assert run["counts"]["existing"] == run["counts"]["unavailable_descriptions"] == 1
    assert run["http_requests"] == 5 and not run["counts"]["pending_descriptions"]
    assert checkpoint(workspace)["cards"][-1]["id"] == card(3)["id"]
    discovery_clock.advance(86400)
    mock_http(monkeypatch, lambda request: httpx.Response(200, json=reply()))
    turn(gate)
    discovery_clock.advance(6)
    turn(gate)
    assert (
        workspace.db.one("SELECT count(*) n FROM postings WHERE unlisted_at IS NOT NULL")["n"] == 0
    )


def test_unknown_or_inconsistent_boards_never_get_a_request(
    collection, monkeypatch, discovery_clock
):
    """Even a real provider name grants no general GET, redirect, application or other board."""
    workspace, gate = collection
    ads = [
        listing(1, "https://job-boards.greenhouse.io/others/jobs/1"),
        listing(2, "https://job-boards.greenhouse.io/mill/jobs/22"),
        listing(3, "https://job-boards.greenhouse.io/mill/jobs/3/apply"),
        listing(4, "https://jobs.lever.co/mill/4", ats="lever", region="eu"),
        listing(5, "https://jobs.ashbyhq.com.example.org/mill/5", ats="ashby"),
        listing(6, "https://mill.softgarden.io/job/6/Cook?target=other", ats="softgarden"),
        listing(7, "https://job-boards.greenhouse.io/mill/jobs/7", ats="lever"),
        listing(8, "https://mill.example.org/jobs/8", ats="unknown"),
        listing(9, "https://jobs.ashbyhq.com/mill/9", ats="ashby", board="../mill"),
        listing(10, "https://jobs.smartrecruiters.com/mill/10-cook%2Fapply", ats="smartrecruiters"),
        listing(11, "https://job-boards.eu.greenhouse.io/mill/jobs/11", region="us"),
    ]
    found(
        collection, monkeypatch, discovery_clock, ads, lambda request: pytest.fail("Unexpected GET")
    )
    assert turn(gate) is None
    run = gate.list_runs()["items"][0]
    assert run["partial"] and run["counts"]["unavailable_descriptions"] == len(ads)
    assert not workspace.list_jobs()["total"]


def test_one_listing_supplies_only_selected_listed_jobs(collection, monkeypatch, discovery_clock):
    """Keep the original location, including a matching secondary office. Ignore hidden listings."""
    workspace, gate = collection
    ads = [listing(i, f"https://jobs.ashbyhq.com/mill/{i}", ats="ashby") for i in (1, 2, 3)]
    calls = []

    def employer(request):
        """One selected job is not public and one public job was never selected."""
        calls.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": str(i),
                        "title": f"Baker {i}",
                        "descriptionPlain": "Bake bread.",
                        "location": "Munich",
                        "secondaryLocations": [{"location": "Berlin"}],
                        "isListed": i != 3,
                    }
                    for i in (1, 2, 3, 4)
                ]
            },
        )

    found(collection, monkeypatch, discovery_clock, ads, employer, cities=["Berlin"])
    assert turn(gate)["state"] == "succeeded"
    assert calls == ["https://api.ashbyhq.com/posting-api/job-board/mill?includeCompensation=true"]
    assert {job["title"] for job in workspace.list_jobs()["items"]} == {"Baker 1", "Baker 2"}
    assert gate.list_runs()["items"][0]["counts"]["unavailable_descriptions"] == 1


@pytest.mark.parametrize(
    ("site", "url", "target"),
    [
        (
            "workable",
            "https://apply.workable.com/mill/j/1/",
            "https://apply.workable.com/api/v1/widget/accounts/mill?details=true",
        ),
        (
            "recruitee",
            "https://mill.recruitee.com/o/baker",
            "https://mill.recruitee.com/api/offers/",
        ),
        ("smartrecruiters", "https://jobs.smartrecruiters.com/mill/1-baker", None),
        ("greenhouse", "https://job-boards.eu.greenhouse.io/mill/jobs/1", None),
    ],
)
def test_the_employers_own_posting_and_url_join_a_saved_link(
    collection, monkeypatch, discovery_clock, site, url, target
):
    """Only the card's public page or its employer's reviewed endpoint is read."""
    workspace, gate = collection
    previous = workspace.ingest_job({"url": url})
    ad = listing(1, url, ats=site)

    def employer(request):
        """The lists carry the posting ID and the same public address."""
        assert str(request.url) == (target or url)
        row = {"title": "Cook", "description": "Prepare lunch for the team.", "location": "Berlin"}
        if site == "workable":
            return httpx.Response(
                200, json={"jobs": [row | {"shortcode": "1", "url": url, "city": "Berlin"}]}
            )
        if site == "recruitee":
            return httpx.Response(200, json={"offers": [row | {"id": 1, "careers_url": url}]})
        return page("Berlin")

    found(collection, monkeypatch, discovery_clock, [ad], employer)
    assert turn(gate)["state"] == "succeeded"
    (job,) = workspace.list_jobs()["items"]
    assert previous["id"] == job["id"]
    assert workspace.get_job(job["id"])["posting"].startswith("Prepare lunch")
    assert (
        workspace.db.one("SELECT job_id FROM job_identities WHERE identity=?", (f"{site}:mill:1",))[
            "job_id"
        ]
        == previous["id"]
    )


@pytest.mark.parametrize("hold", ["pause", "changed", "stale", "different", "disabled", "agent"])
def test_no_employer_read_without_the_live_card_and_grant(
    collection, monkeypatch, discovery_clock, hold
):
    """A claim alone cannot authorize an arbitrary ad or survive losing the approval."""
    workspace, gate = collection
    found(
        collection,
        monkeypatch,
        discovery_clock,
        [listing(1)],
        lambda request: pytest.fail("Unexpected GET"),
    )
    task = gate.claim_task("worker")
    if hold == "pause":
        gate.set_automation(True)
    elif hold == "changed":
        gate.save_source_selection(proposal(gate, kinds=[]))
    elif hold == "stale":
        discovery_clock.advance(120)
        assert gate.claim_task("replacement")
    elif hold == "different":
        task["payload"]["checkpoint"]["cards"][0].update(listing(9))
    elif hold == "disabled":
        workspace.db.execute(
            "UPDATE providers SET policy=json_set(policy,'$.enabled',0) WHERE id='greenhouse'"
        )
    with (
        acting_as(token_actor("a", "Reader", "agent", "discovery"))
        if hold == "agent"
        else nullcontext()
    ):
        gate.run_task(task, "worker")
    assert not gate.providers.get("greenhouse")["runtime"]["requests_day"]
    assert not workspace.list_jobs()["total"]


def test_employer_charge_does_not_outlive_the_lease(collection, monkeypatch, discovery_clock):
    """Even after the gate charges the employer, withdrawal stops the connection."""
    workspace, gate = collection
    found(
        collection,
        monkeypatch,
        discovery_clock,
        [listing(1)],
        lambda request: pytest.fail("Unexpected GET"),
    )
    original = gate.http_budget

    def charge(*args, **kwargs):
        """Cancel after the charge and before DNS."""
        budget = original(*args, **kwargs)
        before = budget.before

        def then_cancel(*args):
            """Withdraw the watch without waiting for the pending response."""
            before(*args)
            gate.save_source_selection(proposal(gate, kinds=[]))

        budget.before = then_cancel
        return budget

    monkeypatch.setattr(gate, "http_budget", charge)
    assert turn(gate)["state"] == "cancelled"
    assert gate.providers.get("greenhouse")["runtime"]["requests_day"] == 1
    assert not workspace.list_jobs()["total"]


@pytest.mark.parametrize(
    "fault", ["challenge", "forbidden", "throttle", "redirect", "too_long", "bad_json", "short"]
)
def test_a_failed_board_does_not_lose_another_employers_ad(
    collection, monkeypatch, discovery_clock, fault
):
    """Refusals stop that site and the shared gate keeps its pause across a restart."""
    workspace, gate = collection
    ads = [
        listing(1),
        listing(2),
        listing(3, "https://jobs.eu.lever.co/mill/3", ats="lever", region="eu"),
    ]
    calls = []

    def employer(request):
        """The second site answers normally, without a query from the owner."""
        calls.append(str(request.url))
        if request.url.host == "api.eu.lever.co":
            assert str(request.url) == "https://api.eu.lever.co/v0/postings/mill/3?mode=json"
            return httpx.Response(
                200,
                json={
                    "id": "3",
                    "text": "Baker",
                    "descriptionPlain": "We bake bread.",
                    "categories": {"location": "Berlin"},
                },
            )
        assert request.url.host == "boards-api.greenhouse.io"
        if fault == "challenge":
            return httpx.Response(200, html="<title>Sign in</title>")
        if fault == "forbidden":
            return httpx.Response(403)
        if fault == "throttle":
            return httpx.Response(429, headers={"Retry-After": "900"})
        if fault == "redirect":
            return httpx.Response(302, headers={"Location": "https://other.example.org/"})
        if fault == "bad_json":
            return httpx.Response(200, content=b"{}{}")
        return httpx.Response(
            200,
            json={
                "id": int(request.url.path[-1]),
                "title": "Baker",
                "content": "a" * 200001 if fault == "too_long" else "",
            },
        )

    found(collection, monkeypatch, discovery_clock, ads, employer)
    for _ in ads:
        turn(DiscoveryService(workspace))
        discovery_clock.advance(6)
    assert len(calls) == (2 if fault in ("challenge", "forbidden", "throttle") else 3)
    (job,) = workspace.list_jobs()["items"]
    assert workspace.get_job(job["id"])["posting"] == "We bake bread."
    (run,) = gate.list_runs()["items"]
    assert run["state"] == "succeeded" and run["partial"]
    assert run["counts"]["created"] == 1 and run["counts"]["unavailable_descriptions"] == 2
    if fault == "throttle":
        assert gate.providers.get("greenhouse")["runtime"]["cooldown_until"]
    if fault in ("challenge", "forbidden"):
        assert gate.list_tasks()["items"][0]["result"]["diagnostics"][0]["warnings"]
        (source,) = gate.list_sources()["items"]
        assert "refused access" in source["last_error"]
        assert run["tasks"][0]["error"] == source["last_error"]


@pytest.mark.parametrize(
    "conflict",
    [
        {"identifier": {"value": 999}},
        {"identifier": "999"},
        {"url": "/mill/999-Welder"},
        {"url": "https://jobs.smartrecruiters.com/other/1-Baker"},
        {"canonical": "/mill/2-Welder"},
        {},
    ],
)
def test_only_matching_employer_pages_supply_the_card_text(
    collection, monkeypatch, discovery_clock, conflict
):
    """Check each identity independently before assigning a card to the ad."""
    workspace, gate = collection
    url = "https://jobs.smartrecruiters.com/mill/1-Baker"
    ad = listing(1, url, ats="smartrecruiters")
    data = {
        "@type": "JobPosting",
        "title": "Baker",
        "description": "We bake bread in the morning.",
        "jobLocation": "Berlin",
        "identifier": {"value": 1},
        "url": "/mill/1-Baker",
        **conflict,
    }
    canonical = data.pop("canonical", url)
    html = f'<link rel="canonical" href="{canonical}"><script type="application/ld+json">{json.dumps(data)}</script>'
    found(
        collection,
        monkeypatch,
        discovery_clock,
        [ad],
        lambda request: httpx.Response(200, html=html),
    )
    turn(gate)
    (run,) = gate.list_runs()["items"]
    assert run["counts"]["unavailable_descriptions"] == int(bool(conflict))
    assert len(workspace.list_jobs()["items"]) == (0 if conflict else 1)


@pytest.mark.parametrize("field", ["absolute_url", "hostedUrl"])
def test_an_employer_api_cannot_give_a_matching_id_another_address(
    collection, monkeypatch, discovery_clock, field
):
    """The board number alone cannot resolve an explicit disagreement."""
    workspace, gate = collection
    data = {"id": 1, "title": "Baker", "content": "Bake bread.", field: listing(2)["url"]}
    found(
        collection,
        monkeypatch,
        discovery_clock,
        [listing(1)],
        lambda request: httpx.Response(200, json=data),
    )
    turn(gate)
    assert gate.list_runs()["items"][0]["counts"]["unavailable_descriptions"] == 1
    assert not workspace.list_jobs()["items"]


def test_softgarden_reuses_robots_and_the_employer_gate_after_restart(
    collection, monkeypatch, discovery_clock
):
    """Rules apply before each page. A deferred ad resumes without another Map request."""
    workspace, gate = collection
    home = "https://mill.softgarden.io"
    ads = [
        listing(i, f"{home}/job/{i}/Cook%E2%80%93Baker?jobDbPVId=7&l=en", ats="softgarden")
        for i in (1, 2)
    ]
    calls = []

    def employer(request):
        """Only one page is allowed on the board."""
        calls.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /job/2")
        assert str(request.url) == ads[0]["url"]
        return page("Berlin")

    found(collection, monkeypatch, discovery_clock, ads, employer)
    assert turn(gate)["state"] == "queued"
    assert calls == [home + "/robots.txt"]
    discovery_clock.advance(6)
    gate = DiscoveryService(workspace)
    turn(gate)
    discovery_clock.advance(6)
    turn(gate)
    assert calls == [home + "/robots.txt", ads[0]["url"]]
    (run,) = gate.list_runs()["items"]
    assert run["state"] == "succeeded" and run["http_requests"] == 4
    assert run["counts"]["created"] == run["counts"]["unavailable_descriptions"] == 1
    (job,) = workspace.list_jobs()["items"]
    assert workspace.get_job(job["id"])["metadata"]["date_posted"] == "2026-03-01"


@pytest.mark.parametrize("interrupted", [False, True])
@pytest.mark.parametrize("spent", ["none", "two", "all", "paused", "429"])
def test_restore_keeps_local_map_limits_without_grants_or_cards(
    collection, monkeypatch, discovery_clock, tmp_path, interrupted, spent
):
    """Reuse the running gate after a page copy, including a backup predating the Map."""
    from chai.store import operations
    from store.test_backups import kill_restore

    workspace, gate = collection
    db = workspace.db
    backup = tmp_path / "before.sqlite"
    if spent in ("none", "429"):
        db.backup(backup)
        with closing(sqlite3.connect(backup)) as older:
            older.execute("DELETE FROM providers WHERE id IN ('career_ops','arbeitsagentur')")
            older.commit()
    else:
        approve(workspace)
        db.execute(
            "UPDATE tasks SET payload=json_set(payload,'$.checkpoint',json(?))",
            (json.dumps({"day": "2026-03-02", "cards": [card(9)]}),),
        )
        db.backup(backup)
    approve(workspace, 6)
    calls = []

    def visit(request):
        """Spend real gate turns with invented answers."""
        params = json.loads(request.content)["params"]
        calls.append(params["arguments"].get("query"))
        if len(calls) == 1 and spent == "paused":
            return httpx.Response(200, json=reply(paused=True))
        if len(calls) == 1 and spent == "429":
            return httpx.Response(429, headers={"Retry-After": "72000"})
        return httpx.Response(200, json=reply(card(1)))

    mock_http(monkeypatch, visit)
    for _ in range({"none": 0, "two": 2, "all": 7}.get(spent, 1)):
        turn(gate)
        discovery_clock.advance(6)
    other = gate.http_budget("arbeitsagentur")
    other.before("GET", "https://www.arbeitsagentur.de/jobsuche/")
    other.after(429, {"Retry-After": "600"})
    if interrupted:
        kill_restore(db.path, backup)
        operations.recover_interrupted_restore(db)
    else:
        operations.restore_database(workspace, backup)
    gate.complete_recovery()
    before = len(calls)
    turn(gate)
    assert len(calls) == before
    assert gate.source_selection()["confirmed"] is None
    assert not gate.list_tasks(state="queued")["total"]
    runtime = gate.providers.get("arbeitsagentur")["runtime"]
    assert runtime["requests_day"] == 1 and runtime["cooldown_until"] == discovery_clock.stamp(600)
    approve(workspace, 6)
    assert not checkpoint(workspace)
    for _ in range(8):
        turn(gate)
        discovery_clock.advance(6)
    if spent in ("paused", "429"):
        assert len(calls) == 1
    else:
        assert calls == [f"Baker {i}" for i in range(6)] + [None]
    today = len(calls)
    discovery_clock.advance(17 * 3600)
    with workspace.db.transaction() as conn:
        gate.start_sources(conn)
    turn(gate)
    if spent == "429":
        assert len(calls) == 1
        discovery_clock.advance(4 * 3600)
        turn(gate)
    assert calls[today:] == ["Baker 0"]


def test_organization_identifier_needs_the_same_canonical_job():
    """A company reference cannot establish a job's identity or override another job."""
    from chai.jobs.fetching import structured_posting

    url = "https://mill.softgarden.io/job/12/Baker"
    ad = listing(12, url + "?jobDbPVId=7&l=en", ats="softgarden")
    data = {
        "@type": "JobPosting",
        "title": "Baker",
        "description": "We bake bread in the morning.",
        "identifier": {"@type": "PropertyValue", "value": "https://mill.example.org/#organization"},
    }

    def script(fields):
        """One structured ad from the employer."""
        return f'<script type="application/ld+json">{json.dumps(fields)}</script>'

    canonical = f'<link rel="canonical" href="{url}">'
    body = canonical + script(data)
    assert structured_posting(body.encode(), card=ad)["title"] == "Baker"
    for wrong in (
        script(data),
        body.replace("/12/", "/13/"),
        body.replace("mill.softgarden", "other.softgarden"),
        body + script(data),
        canonical + script(data | {"identifier": {"value": "13"}}),
        canonical + script(data | {"url": "/job/13/Baker"}),
    ):
        assert not structured_posting(wrong.encode(), card=ad)


def test_nearby_cards_and_other_employers_get_a_turn(collection, monkeypatch, discovery_clock):
    """Nearby offices beat unknown and distant ones, even on a noisy page."""
    workspace, _ = collection
    ads = [
        listing(1) | {"locations": ["Berlin"]},
        listing(2) | {"locations": []},
        listing(3) | {"locations": ["Munich"], "title": "Cook"},
        listing(4) | {"locations": ["Munich"]},
        listing(5) | {"locations": ["Munich"], "employer": {"name": "Second Mill"}},
        listing(6) | {"candidate_match": "remote"},
        listing(7) | {"locations": ["Munich"], "posted_on": "2026-03-02"},
    ]
    found(
        collection,
        monkeypatch,
        discovery_clock,
        ads,
        lambda request: pytest.fail("No detail"),
        circles=[{"id": 2922582, "km": 50}],
    )
    assert [a["id"] for a in checkpoint(workspace)["cards"]] == [
        card(i)["id"] for i in (7, 5, 4, 3, 2, 6, 1)
    ]


def test_unread_cards_wait_after_restart_unless_changed(collection, monkeypatch, discovery_clock):
    """Only an actual employer request earns a retry delay across daily runs."""
    workspace, gate = collection
    approve(workspace, 1)
    ads = [listing(1), listing(2), card(3, listing={"state": "listed"})]
    batches = []

    def answer(request):
        """Keep two cards unchanged and correct one title on the second day."""
        if request.method == "GET":
            return httpx.Response(404)
        params = json.loads(request.content)["params"]
        rows = ads
        if params["name"] == "get_postings":
            ids = params["arguments"]["ids"]
            batches.append(ids)
            rows = [ad for ad in ads if ad["id"] in ids]
        return httpx.Response(200, json=reply(*rows))

    mock_http(monkeypatch, answer)
    for days in (0, 1, 6):
        discovery_clock.advance(days * 86400)
        if days == 1:
            ads[1]["title"] = "New Baker"
        gate = DiscoveryService(workspace)
        for _ in range(5):
            turn(gate)
            discovery_clock.advance(6)
    one, two, three = [ad["id"] for ad in ads]
    assert batches == [[one, two, three], [two, three], [one, three]]


def test_fifty_employer_pages_resume_at_the_site_pace(collection, monkeypatch, discovery_clock):
    """A running search from before card ordering can finish across many leases."""
    workspace, gate = collection
    approve(workspace, 1)
    ads = [listing(i) for i in range(1, 51)]
    visits = []

    def answer(request):
        """One listing and one lookup, followed by distinct employer pages."""
        if request.method == "POST":
            return httpx.Response(200, json=reply(*ads))
        number = int(request.url.path.split("/")[-1])
        visits.append((number, discovery_clock.elapsed))
        return httpx.Response(
            200, json={"id": number, "title": f"Baker {number}", "content": "Bake rye bread."}
        )

    mock_http(monkeypatch, answer)
    turn(gate)
    # Older checkpoints contain only the four checked search fields.
    state = checkpoint(workspace)
    for row in state["pages"][0]:
        del row["revision"], row["place"]
    workspace.db.execute(
        "UPDATE tasks SET payload=json_set(payload,'$.checkpoint',json(?)) WHERE kind='collect'",
        (json.dumps(state),),
    )
    for _ in range(51):
        discovery_clock.advance(5)
        turn(DiscoveryService(workspace))
    assert visits == [(i, 5 + i * 5) for i in range(1, 51)]
    run = gate.list_runs()["items"][0]
    assert run["state"] == "succeeded" and run["http_requests"] == 52
    assert run["counts"]["created"] == 50


def test_unrequested_cards_survive_a_cooldown(collection, monkeypatch, discovery_clock):
    """A throttled request cannot spend another card's turn."""
    workspace, gate = collection
    visits = []

    def employer(request):
        """Only the first request encounters a rate limit."""
        visits.append(request.url.path.split("/")[-1])
        if len(visits) == 1:
            return httpx.Response(429, headers={"Retry-After": "900"})
        return httpx.Response(404)

    found(collection, monkeypatch, discovery_clock, [listing(1), listing(2)], employer)
    for _ in range(2):
        turn(gate)
        discovery_clock.advance(6)
    discovery_clock.advance(86400)
    gate = DiscoveryService(workspace)
    for _ in range(4):
        turn(gate)
        discovery_clock.advance(6)
    assert visits == ["1", "2"]


def test_remote_and_unclear_jobs_get_a_turn_under_daily_local_volume(
    collection, monkeypatch, discovery_clock
):
    """Fifty persistent cards get their employer check within five busy days."""
    workspace, gate = collection
    approve(workspace, 2)
    waiting = [
        listing(i, f"https://jobs.ashbyhq.com/mill/{i}", ats="ashby")
        | ({"candidate_match": "remote"} if i % 2 else {})
        for i in range(1, 51)
    ]
    opened = []
    lookups = []

    def visit(request):
        """One shared listing supplies all the selected remote and unclear jobs."""
        if request.method == "GET":
            opened.append(day)
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": str(i),
                            "title": f"Baker {i}",
                            "descriptionPlain": "Bake rye bread.",
                            "location": "Berlin",
                        }
                        for i in range(1, 51)
                    ]
                },
            )
        params = json.loads(request.content)["params"]
        if params["name"] == "get_postings":
            ids = params["arguments"]["ids"]
            lookups.append(ids)
            rows = [a for a in nearby + waiting if a["id"] in ids]
        else:
            rows = nearby if params["arguments"]["query"] == "Baker 0" else waiting
        return httpx.Response(200, json=reply(*rows))

    mock_http(monkeypatch, visit)
    counts = []
    for day in range(1, 15):
        nearby = [
            card(day * 100 + i, locations=["Berlin"], listing={"state": "listed"})
            for i in range(50)
        ]
        for _ in range(4):
            turn(gate)
            discovery_clock.advance(6)
        counts.append(workspace.list_jobs()["total"])
        discovery_clock.advance(86400)
    assert opened == [1, 2, 3, 4, 5]
    assert counts == [10, 20, 30, 40] + [50] * 10
    assert len(lookups) == 14 and all(len(ids) == 50 for ids in lookups)
    assert [key for ids in lookups[:5] for key in ids[4::5]] == [a["id"] for a in waiting]
