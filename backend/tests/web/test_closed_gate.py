"""A closed provider gate refuses every provider request before any name lookup: the demo
closes it, and the owner's automation pause holds it until resumed."""

import socket

import pytest
import requests

from chai.errors import DomainError
from chai.jobs.discovery.models import SourceCreate
from chai.jobs.discovery.network import fetch_bytes
from conftest import McpClient

SEARCH = {
    "query": "backend engineer python",
    "location": "Amsterdam",
    "providers": ["linkedin"],
    "results_wanted": 10,
    "hours_old": 72,
}


def code(response, status=409):
    assert response.status_code == status, response.text
    return response.json()["error"]["code"]


# Each way the gate closes, by the refusal it answers.
CLOSE = {
    "providers_closed": lambda app, client: setattr(app.state.discovery.providers, "closed", True),
    "automation_paused": lambda app, client: client.patch(
        "/api/v1/automation", json={"paused": True}
    ).raise_for_status(),
}


@pytest.mark.parametrize("reason", CLOSE)
def test_a_closed_gate_contacts_no_job_site(app, client, agent_token, monkeypatch, reason):
    """Every request to a job site is refused with the reason; nothing is queued or claimed."""
    discovery = app.state.discovery
    CLOSE[reason](app, client)
    # A new enabled source queues no first check behind a closed gate.
    source = discovery.create_source(
        SourceCreate(
            name="Synthetic search",
            kind="sites",
            config=SEARCH,
            enabled=True,
            schedule={"kind": "interval", "minutes": 60},
        )
    )
    # Due long ago, so a scheduler tick would queue it.
    discovery.db.execute(
        "UPDATE sources SET created_at='2020-01-01T00:00:00+00:00',last_scheduled_at=NULL"
    )
    touched = []

    def network(*args, **kwargs):
        touched.append(args)
        raise AssertionError("The network was used.")

    monkeypatch.setattr(socket, "getaddrinfo", network)
    monkeypatch.setattr(socket.socket, "connect", network)
    monkeypatch.setattr(socket.socket, "connect_ex", network)

    # Previews: a saved search, an unsaved feed, a company board, HN and Arbeitnow.
    for body in (
        {"source_id": source["id"], "preview": True},
        {"preview": True, "kind": "rss", "url": "https://feed.example.org/jobs.rss"},
        {"preview": True, "kind": "greenhouse", "config": {"board": "example"}},
        {"preview": True, "kind": "hnhiring"},
        {"preview": True, "kind": "arbeitnow"},
    ):
        assert code(client.post("/api/v1/sources/run", json=body)) == reason
    preview = {"kind": "sites", "config": SEARCH}
    assert code(client.post("/api/v1/sources/preview", json=preview)) == reason
    # A job imported by its link.
    imported = client.post("/api/v1/jobs", json={"url": "https://jobs.example.org/1"})
    assert code(imported) == reason
    # A manual run, over both routes.
    run = {"source_id": source["id"], "expected_version": source["version"]}
    assert code(client.post("/api/v1/sources/run", json=run)) == reason
    one = client.post(
        f"/api/v1/sources/{source['id']}/run", json={"expected_version": source["version"]}
    )
    assert code(one) == reason
    # An agent over MCP: a run and a preview. A job by its link is saved without a request.
    agent = McpClient(client, agent_token)
    for name, arguments in (
        ("sources_run", run),
        ("sources_run", {"preview": True, "kind": "hnhiring"}),
    ):
        assert agent.call(name, arguments)[1]["code"] == reason, name
    assert agent.call("jobs_create", {"url": "https://jobs.example.org/2"})[0]["needs_text"]
    # Check all now: each source's result names the refusal.
    checked = client.post(
        "/api/v1/sources/bulk",
        json={
            "action": "run",
            "items": [{"id": source["id"], "expected_version": source["version"]}],
        },
    ).json()
    assert checked["failed"] == 1
    assert checked["items"][0]["error"]["code"] == reason
    # A scheduler tick queues nothing, and no task is ever claimed.
    discovery.schedule_due()
    assert discovery.db.one("SELECT count(*) AS n FROM tasks")["n"] == 0
    assert discovery.claim_task("synthetic-worker") is None
    # Detail fetches and redirect hops of both clients go through the same refusal.
    with pytest.raises(DomainError) as refused:
        discovery.fetch_bytes("https://jobs.example.org/detail/1")
    assert refused.value.code == reason
    with pytest.raises(DomainError) as refused:
        fetch_bytes(
            "https://boards-api.greenhouse.io/v1/boards/example/jobs",
            budget=discovery.http_budget("greenhouse"),
            validators={"etag": '"1"'},
        )
    assert refused.value.code == reason
    with requests.Session() as session, pytest.raises(DomainError) as refused:
        discovery.http_budget("linkedin").request(session.request, "GET", "https://example.org/")
    assert refused.value.code == reason
    assert touched == []
    # The source keeps its state, so the screens look real; nothing failed.
    kept = discovery.get_source(source["id"])
    assert kept["enabled"] and not kept["last_error"]


def test_the_owner_pauses_and_resumes_automation(app, client):
    """A pause holds the gate until resumed; repeating a state records nothing new."""
    providers = app.state.discovery.providers
    idle = {"paused": False, "paused_at": None, "recovery": None}
    assert client.get("/api/v1/automation").json() == idle
    paused = client.patch("/api/v1/automation", json={"paused": True}).json()
    assert paused["paused"] and paused["paused_at"]
    assert client.patch("/api/v1/automation", json={"paused": True}).json() == paused
    assert providers.hold() == "automation_paused"
    # The demo's closed gate answers first.
    providers.closed = True
    assert providers.hold() == "providers_closed"
    providers.closed = False
    assert client.patch("/api/v1/automation", json={"paused": False}).json() == idle
    assert providers.hold() is None
    changes = app.state.workspace.db.all(
        "SELECT kind,actor FROM events WHERE subject_type='automation' ORDER BY created_at"
    )
    assert changes == [
        {"kind": "automation_paused", "actor": "owner"},
        {"kind": "automation_resumed", "actor": "owner"},
    ]
