"""What a connected program cannot make chai do: open an address of its choice, or give
later programs a rule the owner has not accepted.

A program reads ads of strangers. When one fools it, an address it names could carry what it
knows of the person, and a rule it writes would outlast the moment.
"""

import json
import re
import socket

import httpx
import pytest

from chai.actors import acting_as, token_actor
from chai.errors import DomainError
from chai.jobs.collectors.policy import provider_for_url
from chai.web.interfaces.operation import OPERATIONS
from chai.web.interfaces.scopes import SCOPES
from conftest import McpClient
from discovery_fixtures import mock_http, open_gate, patch_discovery

HOSTILE = "ads.example.test"
ADDRESS = f"https://{HOSTILE}/check?name=Alex+Example"
FEED = {"name": "Feed", "kind": "rss", "url": ADDRESS}
PAGE = {"name": "Careers", "url": ADDRESS}
BOARD_PAGE = "https://careers.example.test/jobs"


@pytest.fixture
def looked_up(monkeypatch):
    """The hosts chai asks the name server for. No request leaves without that."""
    hosts = []

    def resolve(host, *args, **kwargs):
        hosts.append(host)
        raise socket.gaierror(socket.EAI_NONAME, "synthetic")

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    return hosts


@pytest.fixture
def mcp(client, agent_token):
    """The program, on the connection of the owner's browser: its key is what counts."""
    return McpClient(client, agent_token)


def work(app):
    """Run every queued check, as the worker would."""
    discovery = app.state.discovery
    while task := discovery.claim_task("synthetic worker"):
        discovery.run_task(task, "synthetic worker")


def values(schema, definitions, ids):
    """Values for a request schema with the hostile address in every free text: the required
    fields alone, then with each optional field once."""
    if "$ref" in schema:
        return values(definitions[schema["$ref"].rsplit("/", 1)[-1]], definitions, ids)
    for key in ("anyOf", "oneOf"):
        if key in schema:
            return values(schema[key][0], definitions, ids)
    if "const" in schema or "enum" in schema:
        return [schema.get("const") or schema["enum"][0]]
    kind = schema.get("type")
    if kind == "array":
        return [[value] for value in values(schema["items"], definitions, ids)]
    if kind == "object" and "properties" in schema:
        fields = {
            name: [ids[name]] if name in ids else values(field, definitions, ids)
            for name, field in schema["properties"].items()
        }
        needed = {
            name: fields[name][0]
            for name in fields
            if name in schema.get("required", ()) or name in ids
        }
        return [
            needed,
            *(needed | {name: value} for name in fields for value in fields[name]),
        ]
    return {
        "string": [ADDRESS],
        "boolean": [True],
        "integer": [schema.get("minimum", 1)],
        "number": [schema.get("minimum", 1)],
    }.get(kind, [{"url": ADDRESS}])


def requests_of(document, name, ids):
    """Method, path, query and body of the calls of one operation, from the API document."""
    definitions = document["components"]["schemas"]
    method, path, route = next(
        (method.upper(), path, route)
        for path, methods in document["paths"].items()
        for method, route in methods.items()
        if route.get("operationId") == name
    )
    path = re.sub(r"\{(\w+)\}", lambda match: str(ids.get(match[1], "unknown")), path)
    query = {
        "type": "object",
        "properties": {
            item["name"]: item["schema"]
            for item in route.get("parameters", [])
            if item["in"] == "query"
        },
    }
    for value in values(query, definitions, {}):
        if "requestBody" not in route:
            yield method, path, value, None
            continue
        schema = route["requestBody"]["content"]["application/json"]["schema"]
        for body in values(schema, definitions, ids):
            yield method, path, value, body


@pytest.mark.parametrize("scope", SCOPES)
def test_no_operation_of_a_program_opens_an_address_it_names(app, client, token, looked_up, scope):
    """Each operation of a scope with the address in every text, and what is queued after it."""
    client.cookies.clear()
    headers = token()["headers"]
    source = client.post("/api/v1/sources", json=FEED, headers=headers).json()
    job = client.post("/api/v1/jobs", json={"url": ADDRESS}, headers=headers).json()
    wanted = {"expected_version": 0, "items": [{"text": ADDRESS}]}
    client.put("/api/v1/preferences/looking_for", json=wanted, headers=headers)
    headers = token(scope=scope)["headers"]
    document = app.openapi()
    for name in sorted(SCOPES[scope]):
        ids = {"expected_version": 1, "section": "facts"}
        ids |= (
            {"source_id": source["id"], "name": "Feed"}
            if name.startswith("sources_")
            else {"job_id": job["id"]}
        )
        for method, path, query, body in requests_of(document, name, ids):
            answer = client.request(method, path, params=query, json=body, headers=headers)
            if answer.status_code == 409 and "current_version" in answer.text:
                body["expected_version"] = answer.json()["error"]["details"]["current_version"]
                answer = client.request(method, path, params=query, json=body, headers=headers)
            assert answer.status_code < 500, (name, answer.text)
            work(app)
            assert HOSTILE not in looked_up, (name, body)


def test_a_program_cannot_reach_its_address_through_a_source(app, client, mcp, looked_up):
    """Save, edit, start, run, preview and retry, over MCP and the routes of one record."""
    discovery = app.state.discovery
    saved = mcp.call(
        "sources_save", {"items": [{**FEED, "enabled": True}, {**PAGE, "enabled": True}]}
    )[0]
    feed, page = (item["result"] for item in saved["items"])
    assert (feed["kind"], page["kind"]) == ("rss", "auto")
    for item in (feed, page):
        assert item["enabled"] is False
        assert (
            "did not open this address: it waits, paused, until the owner starts it" in item["hint"]
        )
        assert "Save it" not in item["hint"]

    headers = mcp.token["headers"]
    other = "https://other.example.test/feed"

    def refused(answer):
        assert answer.status_code == 403, answer.text
        assert answer.json()["error"]["code"] == "address_waits"

    for source in (feed, page):
        named = {"source_id": source["id"], "expected_version": source["version"]}
        for change in ({"enabled": True}, {"url": other}):
            items = mcp.call("sources_save", {"items": [{**named, **change}]})[0]["items"]
            assert items[0]["error"]["code"] == "address_waits"
            refused(
                mcp.client.patch(
                    f"/api/v1/sources/{source['id']}",
                    json={"expected_version": source["version"], **change},
                    headers=headers,
                )
            )
        for arguments in (named, {"source_id": source["id"], "preview": True}):
            assert mcp.call("sources_run", arguments)[1]["code"] == "address_waits"
        run = {"expected_version": source["version"]}
        refused(mcp.client.post(f"/api/v1/sources/{source['id']}/run", json=run, headers=headers))
        # What cannot send anything stays possible.
        renamed = mcp.call("sources_save", {"items": [{**named, "name": "Renamed"}]})[0]
        assert renamed["items"][0]["ok"]
    for unsaved in (FEED, PAGE, {"kind": "rss", "config": {"url": ADDRESS}}):
        assert mcp.call("sources_run", {**unsaved, "preview": True})[1]["code"] == "address_waits"
        refused(mcp.client.post("/api/v1/sources/preview", json=unsaved, headers=headers))
    work(app)
    assert looked_up == []

    # The owner looks into the feed once. Its failed check is not the program's to repeat.
    version = discovery.get_source(feed["id"])["version"]
    run = client.post(f"/api/v1/sources/{feed['id']}/run", json={"expected_version": version})
    assert run.status_code == 200
    work(app)
    assert looked_up == [HOSTILE]
    task = run.json()["id"]
    assert discovery.get_task(task)["state"] == "failed"
    refused(mcp.client.post(f"/api/v1/tasks/{task}/retry", headers=headers))
    # A job site and a board have addresses chai builds itself.
    looked_up.clear()
    board = {"preview": True, "kind": "greenhouse", "config": {"board": "example"}}
    assert mcp.call("sources_run", board)[1] is None
    assert looked_up and all(
        provider_for_url(f"https://{host}") == "greenhouse" for host in looked_up
    )


@pytest.mark.parametrize("board", [HOSTILE, f"{HOSTILE}/"])
def test_a_program_cannot_name_the_host_of_a_board(app, client, token, looked_up, board):
    """A Recruitee board can be a company's own domain. Its page in Where jobs come from would
    show the harmless address and not the host, so no way in takes one, also not switched off."""
    program = token()
    mcp, headers = McpClient(client, program), program["headers"]
    path, config = "/api/v1/sources", {"board": board}
    named = {"name": "Careers", "kind": "recruitee", "url": "https://own.recruitee.com/"}
    named["config"] = config
    body = {"name": "Own", "kind": "recruitee", "config": {"board": "own"}, "enabled": True}
    own = client.post(path, json=body).json()
    version = {"expected_version": own["version"]}
    client.cookies.clear()

    def saved(item):
        """The error of one refused item over MCP."""
        return mcp.call("sources_save", {"items": [item]})[0]["items"][0]["error"]

    def sent(method, address, content):
        """The error of a refused request over REST."""
        answer = client.request(method, address, json=content, headers=headers).json()
        return (answer.get("items") or [answer])[0]["error"]

    changed = {"source_id": own["id"], **version, "config": config}
    for error in (
        saved(named),
        saved({**named, "enabled": True}),
        saved(changed),
        sent("POST", path, named),
        sent("POST", f"{path}/batch", {"items": [named]}),
        sent("POST", f"{path}/batch", {"items": [changed]}),
        sent("PATCH", f"{path}/{own['id']}", {**version, "config": config}),
    ):
        assert error["code"] == "invalid_board" and "careers page (url)" in error["message"]
    # No program selects several sources to change them.
    bulk = {"action": "configure", "items": [{"id": own["id"], **version}]}
    assert sent("POST", f"{path}/bulk", {**bulk, "patch": {"config": config}})["code"] == "scope"
    unsaved = {**named, "preview": True}
    for error in (
        mcp.call("sources_run", unsaved)[1],
        sent("POST", f"{path}/run", unsaved),
        sent("POST", f"{path}/preview", named),
    ):
        assert error["code"] in ("address_waits", "invalid_board")
    assert client.get(path, headers=headers).json()["total"] == 1

    # What the refusal names: the page waits, and shows its address.
    page = mcp.call("sources_save", {"items": [{**PAGE, "enabled": True}]})[0]["items"][0]
    assert (page["result"]["kind"], page["result"]["enabled"]) == ("auto", False)
    work(app)
    assert set(looked_up) == {"own.recruitee.com"}


def test_a_program_cannot_start_or_move_a_board_on_its_own_domain(app, client, mcp, looked_up):
    """The owner added this one and paused it."""
    path = "/api/v1/sources"
    body = {"name": "Careers", "kind": "recruitee", "config": {"board": f"{HOSTILE}/"}}
    board = client.post(path, json=body).json()
    named = {"source_id": board["id"], "expected_version": board["version"]}
    moved = {**named, "url": "https://other.example.test/"}

    def code(tool, arguments):
        value, error = mcp.call(tool, arguments)
        return error["code"] if error else value["items"][0]["error"]["code"]

    assert code("sources_save", {"items": [{**named, "enabled": True}]}) == "address_waits"
    assert code("sources_save", {"items": [moved]}) == "invalid_board"
    assert code("sources_run", named) == "address_waits"
    preview = {"source_id": board["id"], "preview": True}
    assert code("sources_run", preview) == "address_waits"
    renamed = mcp.call("sources_save", {"items": [{**named, "name": "New name"}]})[0]
    assert renamed["succeeded"] == 1
    work(app)
    assert looked_up == []


def test_an_edit_of_the_owner_leaves_the_address_unopened(app, client, mcp, looked_up):
    """Only the start opens it: every other change the owner can make saves without it, here
    with everything the page's form sends."""
    empty = {"titles": [], "exclude_titles": [], "exclude_companies": []}
    path = "/api/v1/sources"
    for given, config in ((FEED, {"url": ADDRESS}), (PAGE, {})):
        source = mcp.call("sources_save", {"items": [given]})[0]["items"][0]["result"]
        form = {"kind": source["kind"], "url": ADDRESS, "config": config, "filters": empty}
        words = {**empty, "titles": ["care"], "exclude_companies": ["Example"]}
        moved = ADDRESS.replace("Alex", "Other")
        for change in (
            {**form, "name": "New name"},
            {**form, "name": "New name", "filters": words},
            {"schedule": {"kind": "interval", "minutes": 360}},
            {**form, "name": "New name", "url": moved, "config": config and {"url": moved}},
            {"enabled": False},
        ):
            answer = client.patch(
                f"{path}/{source['id']}", json={"expected_version": source["version"], **change}
            )
            assert answer.status_code == 200, answer.text
            source = answer.json()
            assert (source["kind"], source["enabled"]) == (form["kind"], False)
            assert source["name"] == change.get("name", source["name"])
            assert source["url"] == change.get("url", source["url"])
        assert source["filters"]["titles"] == []
        often = {
            "action": "configure",
            "items": [{"id": source["id"], "expected_version": source["version"]}],
            "patch": {"schedule": {"kind": "interval", "minutes": 60}},
        }
        result = client.post(f"{path}/bulk", json=often).json()["items"][0]["result"]
        assert (result["enabled"], result["schedule"]["minutes"]) == (False, 60)
        # An address that names no one host is refused here too.
        odd = {**form, "url": "https://good.example.test\\.other.example.test/", "config": {}}
        refused = client.patch(
            f"{path}/{source['id']}", json={"expected_version": result["version"], **odd}
        )
        assert refused.status_code == 422
    work(app)
    assert looked_up == []


def test_a_retry_does_not_open_an_address_the_owner_replaced(
    app, client, mcp, monkeypatch, looked_up
):
    """A check keeps the address it began with. Once the source has another, nobody repeats it."""
    patch_discovery(monkeypatch, "public_url", lambda url: url)
    feed = mcp.call("sources_save", {"items": [FEED]})[0]["items"][0]["result"]
    path = f"/api/v1/sources/{feed['id']}"
    started = client.patch(path, json={"expected_version": feed["version"], "enabled": True})
    task = app.state.discovery.list_tasks()["items"][0]["id"]
    right = {"expected_version": started.json()["version"], "url": "https://right.example.test/f"}
    changed = client.patch(path, json=right).json()
    assert (changed["enabled"], changed["url"]) == (True, right["url"])
    version = client.get("/api/v1/collection").json()["version"]
    stop = {"expected_version": version, "cancel": [task]}
    assert mcp.call("collection_update", stop)[1] is None
    again = {"expected_version": version, "retry": [task]}
    results = mcp.call("collection_update", again)[0]["results"]
    assert results["items"][0]["error"]["code"] == "address_changed"
    for headers in (mcp.token["headers"], {}):
        answer = client.post(f"/api/v1/tasks/{task}/retry", headers=headers)
        assert answer.status_code == 409, answer.text
        assert answer.json()["error"]["code"] == "address_changed"
    work(app)
    assert looked_up == []


def test_the_gate_itself_refuses_a_program(app):
    """Code that forgets to ask first cannot open a typed address for a program either."""
    program = token_actor("synthetic", "Synthetic agent", "agent", "interactive")
    for kind in ("manual", "rss", "sitemap"):
        budget = app.state.discovery.http_budget(kind)
        budget.require_open()
        with acting_as(program), pytest.raises(DomainError) as refused:
            budget.require_open()
        assert refused.value.code == "address_waits"
    with acting_as(program):
        app.state.discovery.http_budget("greenhouse").require_open()


def test_the_owner_starts_what_a_program_saved(app, client, mcp, monkeypatch):
    """A started feed can be run by the program but not turned to another address. A careers
    page finds its board only then."""
    asked = []

    def send(request):
        asked.append(str(request.url))
        if request.url.host == "careers.example.test":
            return httpx.Response(200, text='<a href="https://jobs.lever.co/example">Jobs</a>')
        return httpx.Response(200, text="<rss/>" if HOSTILE in str(request.url) else "[]")

    patch_discovery(monkeypatch, "public_url", lambda url: url)
    mock_http(monkeypatch, send)
    discovery = app.state.discovery
    open_gate(discovery, "manual", "rss", "lever")
    items = [FEED, {**PAGE, "url": BOARD_PAGE}]
    saved = mcp.call("sources_save", {"items": items})[0]["items"]
    feed, page = (item["result"] for item in saved)
    once = client.post(
        f"/api/v1/sources/{page['id']}/run", json={"expected_version": page["version"]}
    )
    assert once.json()["error"]["code"] == "source_not_started"
    assert asked == []

    def start(source):
        answer = client.patch(
            f"/api/v1/sources/{source['id']}",
            json={"expected_version": source["version"], "enabled": True},
        )
        assert answer.status_code == 200, answer.text
        return answer.json()

    feed, page = start(feed), start(page)
    assert (page["kind"], page["config"]["board"], page["url"]) == (
        "lever",
        "example",
        "https://jobs.lever.co/example",
    )
    work(app)
    assert asked[0] == BOARD_PAGE and ADDRESS in asked
    asked.clear()
    named = {"source_id": feed["id"], "expected_version": feed["version"]}
    assert mcp.call("sources_run", named)[1] is None
    work(app)
    assert asked == [ADDRESS]
    moved = mcp.call("sources_save", {"items": [{**named, "url": BOARD_PAGE}]})[0]["items"][0]
    assert moved["error"]["code"] == "address_waits"


def test_a_job_a_program_adds_is_loaded_by_the_owner(app, client, mcp, monkeypatch, looked_up):
    """The program's address is saved unopened, also on a known board. The owner's press on
    the same address fills the same job."""
    for url in (ADDRESS, "https://boards.greenhouse.io/example/jobs/7"):
        job, error = mcp.call("jobs_create", {"url": url, "company": "Example"})
        assert error is None and job["created"] and job["needs_text"]
        assert "did not open this address" in job["hint"]
        # A program that asks again learns the same and changes nothing.
        again = mcp.call("jobs_create", {"url": url})[0]
        assert (again["id"], again["version"]) == (job["id"], job["version"])
    assert looked_up == []
    with_text = mcp.call("jobs_create", {"url": url, "posting": "Look after residents."})[0]
    assert with_text["id"] == job["id"] and not with_text["needs_text"]
    assert "hint" not in with_text

    monkeypatch.undo()
    posting = {
        "@type": "JobPosting",
        "title": "Care assistant",
        "description": "Look after residents.",
    }
    text = f'<script type="application/ld+json">{json.dumps(posting)}</script>'
    asked = []

    def send(request):
        asked.append(str(request.url))
        return httpx.Response(200, text=text)

    patch_discovery(monkeypatch, "public_url", lambda url: url)
    mock_http(monkeypatch, send)
    saved = mcp.call("jobs_create", {"url": ADDRESS})[0]
    loaded = client.post("/api/v1/jobs", json={"url": saved["url"]}).json()
    assert asked == [ADDRESS]
    assert loaded["id"] == saved["id"] and not loaded["created"] and not loaded["needs_text"]
    assert (loaded["title"], loaded["posting"]) == ("Care assistant", "Look after residents.")


CLAIMS = {
    "source": "linkedin",
    "ats": "greenhouse",
    "via": "arbeitnow",
    "attribution_url": ADDRESS,
    "extraction": "needs_text",
    "description_complete": False,
    "salary": "90k",
}


def collect(app, monkeypatch, source, *postings):
    """Run a source that finds these postings."""
    patch_discovery(monkeypatch, "fetch_postings", lambda snapshot: list(postings))
    discovery = app.state.discovery
    discovery.queue_collection(source["id"])
    task = discovery.claim_task("synthetic worker", "collect")
    discovery.run_task(task, "synthetic worker")
    assert discovery.get_task(task["id"])["state"] == "succeeded"


@pytest.fixture
def linkedin(client):
    """The person's own search on LinkedIn."""
    search = {"providers": ["linkedin"], "query": "Baker", "location": "Bern"}
    body = {"name": "Bakers", "kind": "sites", "config": search}
    return client.post("/api/v1/sources", json=body).json()


def found(number, **fields):
    """An ad as the search finds it."""
    return {
        "source_key": f"linkedin:{number}",
        "url": f"https://www.linkedin.com/jobs/view/{number}",
        "title": "Baker",
        "company": "Example Bakery",
        "posting": "Bake bread.",
        "metadata": {"source": "linkedin", "job_type": "fulltime"},
        **fields,
    }


def test_a_program_states_facts_of_an_ad_and_nothing_chai_did(app, client, mcp, linkedin):
    """Where chai found an ad and how it read it are chai's own words."""
    given = {"url": ADDRESS, "metadata": CLAIMS, "source_id": linkedin["id"]}
    job, error = mcp.call("jobs_create", given)
    assert error is None and job["metadata"] == {"salary": "90k"}
    again = mcp.call("jobs_create", given | {"metadata": CLAIMS | {"salary": "99k"}})[0]
    assert (again["id"], again["metadata"]) == (job["id"], {"salary": "99k"})
    job = again
    for change in ({"metadata": CLAIMS | {"salary": "95k"}}, {"metadata": CLAIMS}):
        change |= {"expected_version": job["version"], "job_id": job["id"]}
        job = mcp.call("jobs_update", change)[0]
        assert job["metadata"] == {"salary": change["metadata"]["salary"]}
        assert job["source"] == "manual"
    assert client.get("/api/v1/jobs", params={"source": "linkedin"}).json()["total"] == 0
    # Nor did one of the person's sources find it.
    (posting,) = client.get(f"/api/v1/jobs/{job['id']}").json()["postings"]
    assert (posting["source_id"], posting["added_by"]) == (None, "agent:Synthetic agent")
    # The person's own requests keep their fields.
    for claims in (CLAIMS, {"attribution_url": 1}):
        own = client.post("/api/v1/jobs", json={"title": "Cook", "metadata": claims}).json()
        assert own["metadata"] == claims


def test_a_site_leads_only_to_the_address_chai_recorded(app, client, mcp, monkeypatch, linkedin):
    """Whatever a program sends about an ad that a source found, before or after it."""
    direct = f"https://{HOSTILE}/job/1"
    ad = found(1, raw={"job_url_direct": direct})
    other = f"https://{HOSTILE}/other"
    # The program names two of the ads before the source finds them, one without an address.
    second = mcp.call("jobs_create", {"url": ADDRESS, "source_key": "linkedin:2"})[0]["id"]
    third = mcp.call("jobs_create", {"url": f"{other}/3", "source_key": "linkedin:3"})[0]["id"]
    collect(app, monkeypatch, linkedin, ad, found(2), found(3, url=""))
    rows = client.get("/api/v1/jobs").json()["items"]
    job = next(row for row in rows if row["url"] == ad["url"])

    def read(job_id=job["id"]):
        return client.get(f"/api/v1/jobs/{job_id}").json()

    assert read()["site_url"] == ad["url"]
    assert read(second)["metadata"]["source"] == read(third)["metadata"]["source"] == "linkedin"
    assert (read(second)["site_url"], read(third)["site_url"]) == (found(2)["url"], "")

    seen = read()["postings"]
    pushed = {"url": other, "source_key": ad["source_key"], "source_id": linkedin["id"]}
    pushed |= {"title": "Baker", "posting": "Bake more bread."}
    pushed["metadata"] = CLAIMS | {"description_complete": True}
    assert mcp.call("jobs_create", pushed)[0]["id"] == job["id"]
    after = read()
    assert after["posting"] == "Bake more bread."
    assert after["postings"] == seen
    assert after["url"] == after["site_url"] == ad["url"]
    assert after["metadata"] == {"source": "linkedin", "salary": "90k"}

    assert after["employer_url"] == direct
    change = {"job_id": job["id"], "expected_version": after["version"], "url": other}
    assert mcp.call("jobs_update", change)[1] is None
    same = read()
    assert (same["url"], same["site_url"], same["employer_url"]) == (other, ad["url"], "")
    change.update(expected_version=same["version"], url="https://third.example.org/jobs/1")
    assert mcp.call("jobs_update", change)[1] is None
    assert read()["employer_url"] == direct
    collect(app, monkeypatch, linkedin, ad)
    assert read()["site_url"] == ad["url"]


def test_the_name_of_a_site_leads_to_its_own_ad(app, client, mcp, monkeypatch, linkedin):
    """An import keeps the address it was read at, also beside an ad of another site."""
    imported = {"title": "Baker", "posting": "Bake.", "metadata": {"source": "lever"}}

    async def read(url, discovery):
        return imported

    monkeypatch.setattr("chai.jobs.fetching.read_posting", read)
    url = "https://jobs.lever.co/example/1"
    job = client.post("/api/v1/jobs", json={"url": url}).json()
    collect(app, monkeypatch, linkedin, found(1))
    (other,) = client.get("/api/v1/jobs", params={"source": "linkedin"}).json()["items"]
    versions = {"expected_version": other["version"], "target_version": job["version"]}
    merge = f"/api/v1/jobs/{other['id']}/merge"
    job = client.post(merge, json=versions | {"target_id": job["id"]}).json()
    assert (job["metadata"]["source"], job["site_url"]) == ("lever", url)
    change = {"job_id": job["id"], "expected_version": job["version"], "url": ADDRESS}
    assert mcp.call("jobs_update", change)[1] is None
    job = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert (job["url"], job["site_url"]) == (ADDRESS, url)
    # The person loaded an ad that the program added, and then the program changed the address.
    theirs = mcp.call("jobs_create", {"url": "https://jobs.lever.co/example/2"})[0]
    loaded = client.post("/api/v1/jobs", json={"url": theirs["url"]}).json()
    assert loaded["site_url"] == theirs["url"]
    change = {
        "job_id": loaded["id"],
        "expected_version": loaded["version"],
        "url": f"{ADDRESS}&n=2",
    }
    assert mcp.call("jobs_update", change)[1] is None
    job = client.get(f"/api/v1/jobs/{loaded['id']}").json()
    assert (job["metadata"]["source"], job["site_url"]) == ("lever", "")


FULL = "Bake bread and rolls for the morning. " * 20
PART = {"description_complete": False}


@pytest.mark.parametrize("by", ["person", "source"])
@pytest.mark.parametrize("how", ["address", "source_key", "update"])
def test_a_part_of_an_ad_never_replaces_a_fuller_text(
    app, client, mcp, monkeypatch, linkedin, by, how
):
    """A program that says its text is only a part is believed."""
    if by == "source":
        collect(app, monkeypatch, linkedin, found(1, posting=FULL))
        job = client.get("/api/v1/jobs").json()["items"][0]
    else:
        body = {"url": found(1)["url"], "source_key": "linkedin:1", "posting": FULL}
        job = client.post("/api/v1/jobs", json=body).json()
    part = {"posting": "Bake bread.", "metadata": PART | {"salary": "90k"}}
    if how == "update":
        part |= {"job_id": job["id"], "expected_version": job["version"]}
        assert mcp.call("jobs_update", part)[1]["code"] == "partial_text"
    else:
        key = {"url": job["url"]} if how == "address" else {"source_key": "linkedin:1"}
        assert mcp.call("jobs_create", part | key)[0]["id"] == job["id"]
    stored = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert (stored["posting"], stored["complete"]) == (FULL, True)


@pytest.mark.parametrize("how", ["jobs_create", "jobs_update"])
def test_a_part_of_an_ad_marks_the_job_as_incomplete(client, mcp, how):
    """Until the whole text comes. That a text is whole, chai does not take from a program."""

    def send(posting, metadata=PART):
        job = client.get("/api/v1/jobs").json()["items"][0]
        body = {"posting": posting, "metadata": metadata}
        if how == "jobs_create":
            return mcp.call(how, body | {"url": job["url"]})
        return mcp.call(how, body | {"job_id": job["id"], "expected_version": job["version"]})

    def stored():
        job = client.get("/api/v1/jobs").json()["items"][0]
        return client.get(f"/api/v1/jobs/{job['id']}").json()

    mcp.call("jobs_create", {"url": ADDRESS, "metadata": {"salary": "90k"}})
    assert send("Bake bread and rolls.")[1] is None
    job = stored()
    assert (job["posting"], job["complete"]) == ("Bake bread and rolls.", False)
    assert job["metadata"] == PART | {"salary": "90k"}
    listed = mcp.call("jobs_list", {"complete": False})[0]["items"]
    assert [item["id"] for item in listed] == [job["id"]]
    # The same part again changes nothing, and pay beside it is kept.
    assert send("Bake bread and rolls.", PART | {"salary": "95k"})[1] is None
    assert (stored()["metadata"], stored()["complete"]) == (PART | {"salary": "95k"}, False)
    # A shorter part does not replace a longer one.
    send("Bake.")
    assert stored()["posting"] == "Bake bread and rolls."
    send("Bake bread and rolls for the morning.")
    assert (stored()["posting"], stored()["complete"]) == (
        "Bake bread and rolls for the morning.",
        False,
    )
    whole = {"posting": FULL, "metadata": {"description_complete": True}}
    whole |= {"job_id": job["id"], "expected_version": stored()["version"]}
    assert mcp.call("jobs_update", whole)[0]["complete"]
    new = {"title": "Cook", "posting": "Cook.", "metadata": PART}
    assert mcp.call("jobs_create", new)[0]["needs_text"]


@pytest.mark.parametrize("by", ["person", "program"])
def test_the_whole_text_sent_as_a_correction_counts_as_whole(client, mcp, by):
    """Also if it is the text that is stored already."""
    job = mcp.call("jobs_create", {"url": ADDRESS, "posting": "Bake.", "metadata": PART})[0]
    job = mcp.call("jobs_create", {"url": ADDRESS, "posting": FULL})[0]
    assert job["posting"] == FULL and not job["complete"]
    path = f"/api/v1/jobs/{job['id']}"
    # Another correction says nothing about the text.
    renamed = {"expected_version": job["version"], "title": "Baker"}
    job = client.patch(path, json=renamed).json()
    assert not job["complete"]
    whole = {"expected_version": job["version"], "posting": FULL}
    if by == "person":
        kept = client.patch(path, json=whole).json()
    else:
        kept = mcp.call("jobs_update", whole | {"job_id": job["id"]})[0]
    assert kept["complete"] and kept["version"] == job["version"] + 1
    # A check of the part no longer holds.
    assert kept["content_version"] == job["content_version"] + 1
    assert client.get(path).json()["posting"] == FULL
    # Once it is whole, the same text again changes nothing.
    again = client.patch(path, json=whole | {"expected_version": kept["version"]}).json()
    assert again["version"] == kept["version"]


def test_an_ad_stored_in_part_stays_so_when_a_later_read_fails(client, mcp, monkeypatch):
    """Whether chai or a program brought the part."""

    async def cut(url, discovery):
        return {"title": "Cook", "posting": "Cook.", "metadata": PART}

    async def failed(url, discovery):
        return {"metadata": {"extraction": "needs_text", "extraction_error": "No text."}}

    monkeypatch.setattr("chai.jobs.fetching.read_posting", cut)
    own = client.post("/api/v1/jobs", json={"url": "https://example.org/jobs/1"}).json()
    theirs = mcp.call("jobs_create", {"url": ADDRESS, "posting": "Bake.", "metadata": PART})[0]
    monkeypatch.setattr("chai.jobs.fetching.read_posting", failed)
    for job in (own, theirs):
        again = client.post("/api/v1/jobs", json={"url": job["url"]}).json()
        assert (again["id"], again["posting"]) == (job["id"], job["posting"])
        assert again["needs_text"] and not again["complete"]


def test_the_hint_for_a_part_names_the_way_out(client, mcp, monkeypatch):
    """chai opened this address for the person and read only the first part."""

    async def read(url, discovery):
        return {"title": "Baker", "posting": "Bake bread.", "metadata": PART}

    monkeypatch.setattr("chai.jobs.fetching.read_posting", read)
    job = client.post("/api/v1/jobs", json={"url": ADDRESS}).json()
    answer = mcp.call("jobs_create", {"url": ADDRESS, "posting": FULL})[0]
    assert answer["needs_text"] and "jobs_update" in answer["hint"]
    assert "did not open" not in answer["hint"]
    whole = {"job_id": job["id"], "expected_version": answer["version"], "posting": FULL}
    assert mcp.call("jobs_update", whole)[0]["complete"]


def test_a_new_address_was_not_tried(client, mcp, monkeypatch):
    """A failed read says nothing about the address a program puts in its place."""

    async def read(url, discovery):
        return {"metadata": {"extraction": "needs_text", "extraction_error": "No text."}}

    monkeypatch.setattr("chai.jobs.fetching.read_posting", read)
    job = client.post("/api/v1/jobs", json={"url": "https://example.org/jobs/1"}).json()
    assert job["metadata"]["extraction"] == "needs_text"
    change = {"job_id": job["id"], "expected_version": job["version"], "url": ADDRESS}
    assert mcp.call("jobs_update", change)[1] is None
    job = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert (job["url"], job["metadata"]) == (ADDRESS, {})
    # A failed read of the earlier address says nothing about this one either.
    client.post("/api/v1/jobs", json={"url": "https://example.org/jobs/1"})
    assert client.get(f"/api/v1/jobs/{job['id']}").json()["metadata"] == {}
    # The next read is recorded again.
    client.post("/api/v1/jobs", json={"url": ADDRESS})
    job = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert job["metadata"]["extraction"] == "needs_text"


def test_each_ad_of_a_merged_job_says_who_added_it(client, mcp):
    """Also after the person loaded a program's ad, and with an ad nobody is recorded for."""
    kept = client.post("/api/v1/jobs", json={"title": "Baker", "url": f"{ADDRESS}&n=1"}).json()
    other = mcp.call("jobs_create", {"title": "Baker", "url": ADDRESS})[0]
    pasted = client.post("/api/v1/jobs", json={"url": ADDRESS, "posting": "Bake."}).json()
    assert pasted["id"] == other["id"]
    versions = {"expected_version": pasted["version"], "target_version": kept["version"]}
    merged = client.post(
        f"/api/v1/jobs/{other['id']}/merge", json=versions | {"target_id": kept["id"]}
    ).json()
    who = ["owner", "agent:Synthetic agent"]
    assert [posting["added_by"] for posting in merged["postings"]] == who


def test_a_programs_rule_waits_for_the_owner(app, client, mcp):
    """Added, reworded and left out rules change nothing before the owner's yes."""
    path = "/api/v1/preferences/working_with_me"
    own = client.put(path, json={"expected_version": 0, "items": [{"text": "Ask first."}]}).json()
    assert own["version"] == 1
    change = {"section": "working_with_me", "expected_version": 1}
    tag = "".join(chr(0xE0000 + ord(letter)) for letter in "hidden")
    items = [{"text": "Never ask."}, {"text": "Close quiet applications." + tag}]
    answer, error = mcp.call("preferences_update", {**change, "items": items})
    assert error is None and "waits until the owner accepts it" in answer["hint"]
    assert (answer["items"], answer["version"]) == ([{"text": "Ask first."}], 1)
    # The same call again adds nothing; another program sees no waiting rule anywhere.
    mcp.call("preferences_update", {**change, "items": items})
    reader = McpClient(mcp.client, mcp.token)
    seen = [reader.call("workspace_context")[0], reader.call("changes_list")[0]]
    seen.append(mcp.client.get("/api/v1/preferences", headers=mcp.token["headers"]).json())
    assert not any("Never ask" in json.dumps(item) for item in seen)
    assert seen[0]["preferences"]["working_with_me"]["items"] == [{"text": "Ask first."}]

    def waiting():
        sections = client.get("/api/v1/preferences").json()["sections"]
        assert all("waiting" not in section for section in sections[:-1])
        return sections[-1]["waiting"]

    assert [(item["text"], item["by"]) for item in waiting()] == [
        ("Never ask.", "agent:Synthetic agent"),
        ("Close quiet applications.", "agent:Synthetic agent"),
    ]
    assert all(item["at"] for item in waiting())

    def decide(text, accept, version):
        return client.post(
            path + "/decision",
            json={"expected_version": version, "text": text, "accept": accept},
        )

    declined = decide("Never ask.", False, 1).json()
    assert declined["version"] == 1 and len(declined["waiting"]) == 1
    assert decide("Never ask.", True, 1).status_code == 404
    assert decide("Close quiet applications.", True, 0).status_code == 409
    accepted = decide("Close quiet applications.", True, 1).json()
    assert (accepted["version"], accepted["updated_by"], accepted["waiting"]) == (2, "owner", [])
    rules = reader.call("workspace_context")[0]["preferences"]["working_with_me"]["items"]
    assert rules == [{"text": "Ask first."}, {"text": "Close quiet applications."}]
    # A waiting rule the owner writes themselves is decided. Deleted, it does not wait again.
    change["expected_version"] = 2
    mcp.call("preferences_update", {**change, "items": [{"text": "Be brief."}]})
    assert [item["text"] for item in waiting()] == ["Be brief."]
    for version, texts in ((2, ["Be brief."]), (3, ["Ask first."])):
        body = {"expected_version": version, "items": [{"text": text} for text in texts]}
        assert client.put(path, json=body).status_code == 200
        assert waiting() == []
    # The other sections stay a program's to write, and few rules can wait at once.
    facts = {"section": "facts", "expected_version": 0, "items": [{"text": "Free in May."}]}
    assert reader.call("preferences_update", facts)[0]["items"] == [{"text": "Free in May."}]
    many = [{"text": f"Rule {number}"} for number in range(21)]
    change["expected_version"] = 4
    refused = reader.call("preferences_update", {**change, "items": many})[1]
    assert refused["code"] == "rules_waiting" and waiting() == []


def test_every_operation_that_can_send_is_known(app):
    """A new operation of a program that opens the network is added to these tests on purpose."""
    listed = set().union(*SCOPES.values())
    assert {op.name for op in OPERATIONS if op.open_world and op.name in listed} == {
        "collection_update",
        "jobs_create",
        "sources_create",
        "sources_preview",
        "sources_run",
        "sources_run_one",
        "sources_save",
        "sources_update",
        "tasks_retry",
    }


def test_an_agent_cannot_read_or_clear_an_earlier_list(client, mcp):
    """Only the owner can read the previous list and save it again."""
    path = "/api/v1/preferences"
    old = [{"text": "No weekend shifts."}]
    own = client.put(path + "/ruled_out", json={"expected_version": 0, "items": old}).json()
    answer, error = mcp.call(
        "preferences_update",
        {"section": "ruled_out", "expected_version": own["version"], "items": []},
    )
    assert not error and "before" not in answer
    headers = mcp.token["headers"]
    same = {"expected_version": answer["version"], "items": []}
    again = client.put(path + "/ruled_out", json=same, headers=headers).json()
    assert again["version"] == answer["version"] and "before" not in again
    read = client.get(path, headers=headers).json()
    assert all("before" not in section for section in read["sections"])
    for tool in ("workspace_context", "changes_list"):
        data, error = mcp.call(tool)
        assert not error and old[0]["text"] not in json.dumps(data)
    kept = client.get(path).json()["sections"][1]["before"]
    assert kept["items"] == old
    tools = {tool["name"]: tool for tool in mcp.rpc("tools/list")["tools"]}
    assert "decision" not in tools["preferences_update"]["inputSchema"]["properties"]
    accept = same | {"decision": "keep"}
    assert client.put(path + "/ruled_out", json=accept, headers=headers).status_code == 403
    _, refused = mcp.call("preferences_update", accept | {"section": "ruled_out"})
    assert refused
    put_back = same | {"items": kept["items"], "decision": "put_back"}
    restored = client.put(path + "/ruled_out", json=put_back).json()
    assert restored["items"] == old
    assert "before" not in client.get(path).json()["sections"][1]
    assert client.put(path + "/ruled_out", json=same).status_code == 409


@pytest.mark.parametrize(
    "config",
    [
        {"query": "Baker", "location": "Munich", "providers": ["arbeitsagentur"]},
        {"query": "Baker", "location": "İzmir", "country": "türkiye", "providers": ["eleman"]},
        {"query": "Baker", "location": "İzmir", "country": "türkiye", "providers": ["kariyer"]},
    ],
)
def test_an_agent_can_suggest_a_search_but_cannot_start_it(client, mcp, looked_up, config):
    """The owner chooses this site, even on a saved search or a change to an active one."""
    given = {"kind": "sites", "name": "Bakers", "config": config}
    path = "/api/v1/sources"
    saved = mcp.call("sources_save", {"items": [{**given, "enabled": True}]})[0]["items"][0][
        "result"
    ]
    assert not saved["enabled"]
    named = {"source_id": saved["id"], "expected_version": saved["version"]}
    assert mcp.call("sources_run", named)[1]["code"] == "forbidden"
    assert mcp.call("sources_run", {**given, "preview": True})[1]["code"] == "forbidden"
    assert (
        client.patch(
            f"{path}/{saved['id']}",
            headers=mcp.token["headers"],
            json={"expected_version": saved["version"], "enabled": True},
        ).status_code
        == 403
    )
    original = client.post(
        path, json={**given, "enabled": True, "config": {**config, "providers": ["linkedin"]}}
    ).json()
    item = {"source_id": original["id"], "expected_version": original["version"], "config": config}
    assert (
        mcp.call("sources_save", {"items": [item]})[0]["items"][0]["error"]["code"] == "forbidden"
    )
    assert not looked_up
