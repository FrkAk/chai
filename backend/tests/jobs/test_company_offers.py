"""Owner choices for a company behind a job the Map found."""

import httpx
import pytest

from chai.errors import DomainError
from chai.jobs.discovery import offers
from discovery_fixtures import mock_http
from jobs.test_map import found, listing, turn


def board(number):
    """One public posting on the mill's list."""
    return {
        "id": number,
        "title": "Baker",
        "location": {"name": "Berlin, DE"},
        "absolute_url": listing(number)["url"],
        "content": "Bake rye bread.",
    }


@pytest.fixture
def mill(collection, monkeypatch, discovery_clock):
    """Save a real Map observation. No preview may visit another ad."""
    workspace, gate = collection
    monkeypatch.setattr(offers, "now", discovery_clock.stamp)
    found(
        collection,
        monkeypatch,
        discovery_clock,
        [listing(24)],
        lambda request: httpx.Response(200, json=board(24)),
        cities=["Berlin"],
    )
    turn(gate)
    discovery_clock.advance(60)
    job = workspace.db.one("SELECT id,version FROM jobs")
    assert offers.read(gate) is None
    workspace.set_triage(job["id"], "shortlisted", job["version"])
    calls = []

    def preview(request):
        """Return the matching job after the ordinary sample."""
        calls.append(request.url.path)
        return httpx.Response(200, json={"jobs": [board(i) for i in range(1, 31)]})

    mock_http(monkeypatch, preview)
    offer = offers.read(gate)
    assert offer == offers.read(gate, job["id"])
    assert offer["company"] == "Example Mill" and not calls
    return gate, offers.CompanyChoice(job_id=job["id"], digest=offer["digest"], follow=True), calls


def test_follow_checks_the_board_once_and_keeps_the_place(mill):
    """A late listing qualifies, the retry replays, and one hourly source remains."""
    gate, choice, calls = mill
    source = offers.decide(gate, choice)
    assert source["enabled"] and source["schedule"]["minutes"] == 60
    assert source["config"]["filters"]["locations"] == ["Berlin"]
    assert offers.decide(gate, choice)["id"] == source["id"]
    assert calls == ["/v1/boards/mill/jobs"]
    assert (
        gate.db.one(
            "SELECT count(*) AS n FROM tasks WHERE source_id=? AND state='queued'", (source["id"],)
        )["n"]
        == 1
    )
    gate.delete_source(source["id"], source["version"])
    assert offers.read(gate) is None


def test_decline_stays_local(mill):
    """A decline does not start a check and also hides the offer on the ad."""
    gate, choice, calls = mill
    choice.follow = False
    assert offers.decide(gate, choice) is None
    assert offers.decide(gate, choice) is None
    assert offers.read(gate, choice.job_id) is None
    assert not calls


@pytest.mark.parametrize(
    "kind,link",
    [
        ("lever", "jobs.lever.co/mill/24"),
        ("lever", "jobs.eu.lever.co/mill/24"),
        ("ashby", "jobs.ashbyhq.com/mill/24"),
        ("workable", "apply.workable.com/mill/j/24/"),
        ("recruitee", "mill.recruitee.com/o/baker"),
        ("softgarden", "mill.softgarden.io/job/24/Cook?jobDbPVId=7&l=en"),
    ],
)
def test_map_to_manual_watch(collection, monkeypatch, discovery_clock, kind, link):
    """Check the original posting on each supported reader, keeping region and language."""
    from discovery_fixtures import open_gate
    from jobs.test_softgarden import listing as vacancies, page

    workspace, gate = collection
    monkeypatch.setattr(offers, "now", discovery_clock.stamp)
    open_gate(gate, kind)
    url = "https://" + link
    calls = []
    row = {"id": "24", "title": "Baker", "description": "Bake rye bread.", "location": "Berlin"}

    def employer(request):
        """One invented list and its posting, under the reader's own addresses."""
        calls.append(str(request.url))
        if kind == "softgarden":
            if request.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /")
            if request.url.path.endswith("vacancies"):
                return httpx.Response(200, html=vacancies([24]))
            return page("Berlin")
        if kind == "lever":
            item = {**row, "text": "Baker", "categories": {"location": "Berlin"}, "hostedUrl": url}
            return httpx.Response(200, json=item if request.url.path.endswith("/24") else [item])
        if kind == "ashby":
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            **row,
                            "id": str(i),
                            "descriptionPlain": "Bake rye bread.",
                            "jobUrl": f"https://jobs.ashbyhq.com/mill/{i}",
                        }
                        for i in range(1, 26)
                    ]
                },
            )
        if kind == "workable":
            return httpx.Response(
                200,
                json={
                    "jobs": [{**row, "shortcode": "24", "url": url, "location": {"city": "Berlin"}}]
                },
            )
        return httpx.Response(200, json={"offers": [{**row, "careers_url": url}]})

    area = [{"id": 2950159, "km": 25}]
    found(
        collection,
        monkeypatch,
        discovery_clock,
        [listing(24, url, ats=kind)],
        employer,
        circles=area,
    )
    turn(gate)
    discovery_clock.advance(10)
    if kind == "softgarden":
        turn(gate)
        discovery_clock.advance(10)
    job = workspace.db.one("SELECT id,version FROM jobs")
    assert job, calls
    workspace.set_triage(job["id"], "shortlisted", job["version"])
    calls.clear()
    offer = offers.read(gate)
    assert offer and offer["area"] == "within 25 km of Berlin" and not calls
    assert bool(offer["terms"]) == (kind in ("softgarden", "workable"))
    source = offers.decide(
        gate, offers.CompanyChoice(job_id=job["id"], digest=offer["digest"], follow=True)
    )
    assert source["kind"] == kind and source["config"]["filters"]["circles"] == area
    assert len(calls) == (2 if kind == "softgarden" else 1)
    if kind == "softgarden":
        assert calls[-1] == "https://mill.softgarden.io/en/vacancies"
    if kind == "lever":
        assert (source["config"]["region"] == "eu") == (".eu." in link)


@pytest.mark.parametrize(
    "fault",
    ["duplicate", "missing", "wrong", "conflict", "redirect", "sign-in", "refused", "slow", "race"],
)
def test_failed_proof_never_adds_a_source(mill, monkeypatch, fault):
    """A changed job or a refusal during the visit cancels the owner's press."""
    gate, choice, calls = mill

    def changed(request):
        """A missing link, conflicting posting or site failure must not save a source."""
        calls.append(str(request.url))
        if fault == "race":
            gate.db.execute("UPDATE jobs SET version=version+1")
        if fault == "redirect":
            return httpx.Response(302, headers={"Location": "https://other.example.org/"})
        if fault == "sign-in":
            return httpx.Response(200, html="<title>Sign in</title>")
        if fault in ("refused", "slow"):
            return httpx.Response(
                403 if fault == "refused" else 429, headers={"Retry-After": "900"}
            )
        data = board(24)
        if fault == "missing":
            data.pop("absolute_url")
        if fault == "conflict":
            data["hostedUrl"] = listing(25)["url"]
        if fault == "wrong":
            data["absolute_url"] = listing(25)["url"]
        return httpx.Response(200, json={"jobs": [data] * (2 if fault == "duplicate" else 1)})

    mock_http(monkeypatch, changed)
    with pytest.raises(DomainError) as error:
        offers.decide(gate, choice)
    assert len(calls) == 1 and len(gate.list_sources()["items"]) == 1
    if fault == "race":
        assert error.value.status == 409
    if fault == "slow":
        assert gate.providers.get("greenhouse")["runtime"]["cooldown_until"]


@pytest.mark.parametrize(
    "change",
    [
        "stale",
        "maybe",
        "dismissed",
        "old",
        "unlisted",
        "import",
        "paused",
        "reserved",
        "generation",
        "off",
    ],
)
def test_no_longer_eligible_before_the_visit(mill, change, discovery_clock):
    """Only a live job with a current verdict and no existing watch may start a check."""
    from chai.jobs.discovery.models import SourceCreate
    from chai.jobs.judging.person import still_so

    gate, choice, calls = mill
    if change in ("stale", "maybe"):
        with gate.db.transaction() as conn:
            conn.execute("UPDATE jobs SET triage='new'")
            conn.execute(
                "INSERT INTO job_verdicts(job_id,verdict,reason,form,background,content_version,"
                "looking_for_version,ruled_out_version,judged_by,judged_at) "
                "SELECT id,'fits','Fixture verdict',1,?,content_version,1,1,'fixture',? FROM jobs",
                (still_so(conn), discovery_clock.stamp()),
            )
        assert offers.read(gate)
        gate.db.execute(
            "UPDATE job_verdicts SET "
            + ("content_version=content_version+1" if change == "stale" else "verdict='maybe'")
        )
    elif change == "old":
        discovery_clock.advance(16 * 86400)
    elif change == "paused":
        gate.create_source(
            SourceCreate(
                name="Mill", url="https://boards.greenhouse.io/mill", filters={"titles": ["Welder"]}
            )
        )
    elif change == "reserved":
        gate.db.execute(
            "INSERT INTO settings(key,data,updated_at) VALUES('source_manual_hold:greenhouse:mill','true',?)",
            (discovery_clock.stamp(),),
        )
    elif change == "generation":
        gate.db.execute(
            """INSERT OR REPLACE INTO settings(key,data,updated_at) VALUES('generation','{"value":100}',?)""",
            (discovery_clock.stamp(),),
        )
    elif change == "dismissed":
        gate.db.execute("UPDATE jobs SET triage='dismissed'")
    elif change == "unlisted":
        gate.db.execute("UPDATE postings SET unlisted_at=last_seen_at")
    elif change == "import":
        gate.workspace.ingest_job(
            {
                "title": "Other",
                "source_key": "greenhouse:mill:24",
                "url": listing(24)["url"],
                "posting": "A different job.",
            }
        )
    else:
        gate.set_collection_switch(0, False)
    with pytest.raises(DomainError) as error:
        offers.decide(gate, choice)
    assert error.value.status == 409 and not calls
    if change != "generation":
        assert offers.read(gate) is None


def test_a_restore_does_not_restore_live_authority(mill, tmp_path):
    """A saved offer is not authority to visit a site after restoring the workspace."""
    from chai.store import operations

    gate, choice, calls = mill
    backup = tmp_path / "offer.sqlite"
    gate.db.backup(backup)
    operations.restore_database(gate.workspace, backup)
    gate.complete_recovery()
    assert offers.read(gate) is None
    with pytest.raises(DomainError):
        offers.decide(gate, choice)
    assert not calls


def test_real_owner_route_rejects_scoped_tokens(
    app, client, agent_token, discovery_clock, monkeypatch
):
    """The owner chooses a saved job, never a URL, and an agent cannot choose for them."""
    from conftest import PASSWORD
    from discovery_fixtures import patch_discovery

    workspace = app.state.workspace
    gate = workspace.discovery
    patch_discovery(monkeypatch, "public_url", lambda url: url)
    monkeypatch.setattr(offers, "now", discovery_clock.stamp)
    found(
        (workspace, gate),
        monkeypatch,
        discovery_clock,
        [listing(24)],
        lambda request: httpx.Response(200, json=board(24)),
        cities=["Berlin"],
    )
    turn(gate)
    job = workspace.db.one("SELECT id,version FROM jobs")
    workspace.set_triage(job["id"], "shortlisted", job["version"])
    discovery_clock.advance(60)
    url = "/api/v1/sources/company-offer"
    # The shared cookie was signed before the gate clock moved to the test date.
    cookie, session = app.state.auth.login(PASSWORD)
    client.cookies.set(app.state.auth.cookie, cookie)
    client.headers["X-CSRF-Token"] = session["csrf"]
    ad = client.get(url, params={"job_id": job["id"]}).json()
    assert "job_id" in ad, ad
    body = {"job_id": ad["job_id"], "digest": ad["digest"], "follow": True}
    calls = []

    def visit(request):
        """Check that the only visit is to the public board."""
        calls.append(str(request.url))
        return httpx.Response(200, json={"jobs": [board(24)]})

    mock_http(monkeypatch, visit)
    assert client.post(url, headers=agent_token["headers"], json=body).status_code == 403
    assert client.post(url, json=body | {"url": "https://other.example.org"}).status_code == 422
    assert not calls
    added = client.post(url, json=body)
    assert added.status_code == 200, added.text
    assert len(calls) == 1 and added.json()["enabled"]
    assert client.get(url).json() is None
