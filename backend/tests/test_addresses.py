"""The addresses chai keeps and opens name one host, the same as on the page."""

import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from chai.addresses import clean_address, is_web_address
from chai.errors import DomainError
from chai.jobs.discovery import network
from chai.jobs.discovery.feeds import normalize_posting
from chai.models import JobInput
from discovery_fixtures import mock_http, open_gate, patch_discovery

# The page reads the same list (frontend/tests/ui.test.mjs).
LIST = Path(__file__).resolve().parents[2] / "frontend/tests/addresses.json"
ADDRESSES = [
    (item["url"], item["host"], item.get("kept")) for item in json.loads(LIST.read_text("utf-8"))
]


@pytest.mark.parametrize(("url", "host", "expected"), ADDRESSES)
def test_an_address_names_one_host_or_is_refused(monkeypatch, url, host, expected):
    """Saved, checked and requested: the host is the one the page shows, or there is none."""
    looked_up = []
    monkeypatch.setattr(network, "public_addresses", lambda name, port: looked_up.append(name))
    kept = clean_address(url)
    assert expected in (None, kept)
    assert is_web_address(kept) is (host is not None)
    if host is None:
        with pytest.raises(ValidationError):
            JobInput(url=url)
        for check in (network.feed_url, network.public_url):
            with pytest.raises(DomainError) as caught:
                check(url)
            assert caught.value.code == "invalid_url"
        assert looked_up == []
        return
    assert JobInput(url=url).url == kept
    opened = network.public_url(network.feed_url(url))
    assert looked_up == [host.strip("[]")]
    assert httpx.URL(opened).raw_host.decode() == host.strip("[]")


def test_an_odd_address_from_before_stays_readable(client):
    """It is listed and shown as text, and its other details can be corrected."""
    odd = "https://good.example.org\\.other.example.org/"
    job = client.post("/api/v1/jobs", json={"title": "Baker", "posting": "Bake."}).json()
    client.app.state.workspace.db.execute("UPDATE jobs SET url=? WHERE id=?", (odd, job["id"]))
    path = f"/api/v1/jobs/{job['id']}"
    assert client.get(path).json()["url"] == odd
    assert client.get("/api/v1/jobs").json()["items"][0]["url"] == odd
    corrected = client.patch(path, json={"expected_version": job["version"], "title": "Cook"})
    assert corrected.status_code == 200
    assert (corrected.json()["title"], corrected.json()["url"]) == ("Cook", odd)
    assert client.post("/api/v1/jobs", json={"url": odd}).status_code == 422


def test_white_space_in_an_address_is_kept_out_of_jobs_and_sources(client, monkeypatch):
    """Around it, it is removed. In a path it is escaped, also in a feed stored before."""
    typed, kept = " https://good.example.org/a b\n", "https://good.example.org/a%20b"
    asked = []

    def send(request):
        asked.append(str(request.url))
        return httpx.Response(200, text="<rss/>")

    patch_discovery(monkeypatch, "public_url", lambda url: url)
    mock_http(monkeypatch, send)
    discovery = client.app.state.discovery
    open_gate(discovery, "manual", "rss")
    job = client.post("/api/v1/jobs", json={"url": typed, "title": "Baker", "posting": "Bake."})
    assert (job.status_code, job.json()["url"]) == (200, kept)
    change = {"expected_version": job.json()["version"], "url": typed}
    assert client.patch(f"/api/v1/jobs/{job.json()['id']}", json=change).json()["url"] == kept
    feed = {"name": "Feed", "kind": "rss", "url": typed}
    for given in (feed, {**feed, "url": "", "config": {"url": typed}}):
        source = client.post("/api/v1/sources", json=given).json()
        assert (source["url"], source["config"]["url"]) == (kept, kept)
    client.app.state.workspace.db.execute(
        "UPDATE sources SET config=json_set(config,'$.url',?),enabled=1 WHERE id=?",
        ("https://good.example.org/a b", source["id"]),
    )
    run = {"expected_version": source["version"]}
    assert client.post(f"/api/v1/sources/{source['id']}/run", json=run).status_code == 200
    task = discovery.claim_task("synthetic worker")
    discovery.run_task(task, "synthetic worker")
    assert (discovery.get_task(task["id"])["state"], asked) == ("succeeded", [kept])


def test_a_collected_address_keeps_its_path_without_white_space():
    """Some boards leave a space or a backslash in a path. The job is not lost."""
    found = normalize_posting({"url": " https://jobs.example.org/care assistant\\1\n"})
    assert found["url"] == "https://jobs.example.org/care%20assistant%5C1"
    assert JobInput(url=found["url"])
    with pytest.raises(ValidationError):
        JobInput(**normalize_posting({"url": "https://good.example.org\\.other.example.org/"}))
