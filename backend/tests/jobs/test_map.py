"""The private Map reader, observed at the transport and across restarts."""

import json
import sqlite3
from contextlib import closing
from datetime import timedelta

import httpx
import pytest

from chai.actors import acting_as, token_actor
from chai.errors import DomainError
from chai.jobs.collectors import map as career_map
from chai.jobs.discovery import DiscoveryService, network
from discovery_fixtures import mock_http


def approve(workspace, count=3):
    """Stand in for an owner confirmation of exactly the displayed searches."""
    workspace.set_settings("source_selection", {"country": "DE"})
    grant = {
        "selection_version": 1,
        "generation": 0,
        "days": 14,
        "searches": [{"query": f"Baker {i}", "candidate_country": "DE"} for i in range(count)],
    }
    workspace.set_settings("map_confirmation", grant)
    return grant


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


def test_only_current_owner_words_leave_after_start(collection, monkeypatch):
    """Neither a provider setting, a stale choice nor a token can start a visit."""
    workspace, gate = collection
    mock_http(monkeypatch, lambda request: pytest.fail("No visit was approved"))
    monkeypatch.setattr(network, "public_addresses", lambda *args: pytest.fail("No DNS"))
    assert "career_ops" not in {p["id"] for p in gate.list_providers()["items"]}
    gate._map_turn()
    grant = approve(workspace)
    with acting_as(token_actor("a", "Reader", "agent", "discovery")), pytest.raises(DomainError):
        gate._map_turn()
    gate.providers.closed = True
    gate._map_turn()
    gate.providers.closed = False
    gate.set_automation(True)
    gate._map_turn()
    gate.set_automation(False)
    for key, hold in (
        ("recovery", {"cause": "restore"}),
        ("collection", {"enabled": False}),
        ("matching", {"before_start": True}),
    ):
        workspace.set_settings(key, hold)
        gate._map_turn()
        workspace.set_settings(key, {})
    for change in (
        {"days": 30},
        {"tool": "another_tool"},
        {"searches": []},
        {"searches": [{"query": "Baker\u200b", "candidate_country": "DE"}]},
        {"searches": [{"query": "Baker", "candidate_country": "de"}]},
        {"selection_version": 2},
    ):
        workspace.set_settings("map_confirmation", grant | change)
        gate._map_turn()
    workspace.set_settings("map_confirmation", grant)
    workspace.set_settings("generation", {"value": 1})
    gate._map_turn()
    assert not workspace.get_settings("map_day")["version"]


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
            workspace.set_settings("map_confirmation", None)

        current.before = withdraw
        return current

    monkeypatch.setattr(service, "http_budget", changed)
    service._map_turn()
    assert workspace.get_settings("map_day")["data"]["pages"] == [[]]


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
    """Round robin, six first pages and at most fifteen cards, with a durable five-second pace."""
    workspace, gate = collection
    grant = approve(workspace, 8)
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
        assert ids == [
            card(n)["id"]
            for n in (1, 100, 200, 300, 400, 500, 600, 101, 201, 301, 401, 501, 601, 102, 202)
        ]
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
        gate._map_turn(known={card(0)["id"]})
        discovery_clock.advance(4.9)
        gate = DiscoveryService(workspace)
        gate._map_turn(known={card(0)["id"]})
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
    state = workspace.get_settings("map_day")["data"]
    assert state["done"] and len(state["cards"]) == 14
    first, second, third = state["cards"][:3]
    assert first["source"] == {"ats": "ashby", "board": "mill", "posting_id": "1"}
    assert second["url"] == card(200)["url"]
    assert "source" not in second and "source" not in third
    assert "Send your CV" not in str(state)
    assert workspace.list_jobs()["total"] == 0
    discovery_clock.advance(86400)
    gate._map_turn()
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
        DiscoveryService(workspace)._map_turn()
        discovery_clock.advance(6)
    assert calls == ["Baker 0", "Baker 1", "Baker 2", None]
    assert [c["id"] for c in workspace.get_settings("map_day")["data"]["cards"]] == [
        card(1)["id"],
        card(3)["id"],
    ]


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
            gate._map_turn()
            raise InterruptedError
        return httpx.Response(200, json=reply())

    mock_http(monkeypatch, visit)
    with pytest.raises(InterruptedError):
        gate._map_turn()
    discovery_clock.advance(130)
    DiscoveryService(workspace)._map_turn()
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
    gate._map_turn()
    discovery_clock.advance(5)
    gate._map_turn()
    discovery_clock.advance(3600)
    DiscoveryService(workspace)._map_turn()
    assert len(calls) == 2
    state = workspace.get_settings("map_day")["data"]
    assert state["paused"] and state["done"] and len(state["cards"]) == 1
    assert gate.providers.get("manual")["runtime"]["cooldown_until"] is None
    discovery_clock.advance(16 * 3600)
    gate._map_turn()
    if stop == "rate":
        assert len(calls) == 2
        discovery_clock.advance(4 * 3600)
        gate._map_turn()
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
    page = career_map.read_page(json.dumps(reply(*items)).encode())
    assert page == [
        {"id": card(2)["id"], "title": "Baker", "employer": "Example Mill", "url": card(2)["url"]}
    ]


def test_known_ads_finish_without_a_lookup(collection, monkeypatch, discovery_clock):
    """No known URL goes back for details or enters the checkpoint again."""
    workspace, gate = collection
    approve(workspace, 1)
    calls = []

    def search(request):
        """Return two card numbers for an address already kept."""
        calls.append(request)
        return httpx.Response(200, json=reply(card(1), card(2, url=card(1)["url"])))

    mock_http(monkeypatch, search)
    for _ in range(3):
        gate._map_turn(known={card(1)["url"]})
        discovery_clock.advance(5)
    assert len(calls) == 1
    state = workspace.get_settings("map_day")["data"]
    assert state["done"] and state["cards"] == []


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
        old = approve(workspace)
        workspace.set_settings("map_confirmation", old | {"generation": 1})
        workspace.set_settings("map_day", {"day": "2026-03-02", "version": 1, "cards": [card(9)]})
        db.backup(backup)
        db.execute("DELETE FROM settings WHERE key='map_day'")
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
        gate._map_turn()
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
    gate._map_turn()
    assert len(calls) == before
    assert not workspace.get_settings("map_confirmation")["data"]
    assert not workspace.get_settings("map_day")["data"]
    runtime = gate.providers.get("arbeitsagentur")["runtime"]
    assert runtime["requests_day"] == 1 and runtime["cooldown_until"] == discovery_clock.stamp(600)
    grant = approve(workspace, 6)
    generation = workspace.get_settings("generation")["data"]["value"]
    workspace.set_settings("map_confirmation", grant | {"generation": generation})
    for _ in range(8):
        gate._map_turn()
        discovery_clock.advance(6)
    if spent in ("paused", "429"):
        assert len(calls) == 1
    else:
        assert calls == [f"Baker {i}" for i in range(6)] + [None]
    today = len(calls)
    discovery_clock.advance(17 * 3600)
    gate._map_turn()
    if spent == "429":
        assert len(calls) == 1
        discovery_clock.advance(4 * 3600)
        gate._map_turn()
    assert calls[today:] == ["Baker 0"]
