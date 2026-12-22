"""The browser boundary: the Host chai answers at, the Origin of a cookie write, and a
session cookie that belongs to one workspace."""

import re
import shutil

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from starlette.datastructures import URL

from chai.local_address import NAME, PORT
from chai.web.app import create_app
from chai.web.auth import Auth
from chai.workspace import Workspace
from conftest import BASE_URL, MCP_HEADERS, PASSWORD

# Another origin on the same site: SameSite=Strict still sends the cookie there.
OTHER_PORT = "http://localhost:3000"


def started(tmp_path, owned_database, name="app"):
    """A start of a copy of the owned workspace."""
    path = tmp_path / f"{name}.sqlite"
    shutil.copyfile(owned_database, path)
    return create_app(path, start_worker=False)


def edit_profile(client, **headers):
    """Edit the profile at its current version, with ``headers`` on both requests."""
    version = client.get("/api/v1/career/profile", headers=headers).json()["version"]
    return client.patch(
        "/api/v1/career/profile",
        json={"expected_version": version, "headline": "Synthetic headline"},
        headers=headers,
    )


def error(response):
    """The status and error code of a refusal."""
    return response.status_code, response.json()["error"]["code"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/auth/session"),
        ("POST", "/api/v1/auth/login"),
        ("GET", "/"),
        ("GET", "/health"),
    ],
)
def test_a_host_outside_the_allowlist_is_refused_on_every_route(
    tmp_path, owned_database, monkeypatch, method, path
):
    """A rebound name gets 421 host on the API, the dashboard and /health alike."""
    monkeypatch.delenv("CHAI_PUBLIC_URL", raising=False)
    app = started(tmp_path, owned_database)
    body = {"password": PASSWORD} if method == "POST" else None
    with TestClient(app, base_url=BASE_URL) as client:
        refused = client.request(method, path, json=body, headers={"Host": "evil.example.test"})
        assert error(refused) == (421, "host")
        assert refused.json()["error"]["message"] == (
            "Chai answers at http://127.0.0.1:8080, not at evil.example.test. To use this "
            "address, set CHAI_PUBLIC_URL=http://evil.example.test and restart chai."
        )
        # Before a restore's maintenance answer, too.
        app.state.workspace.maintenance = True
        refused = client.request(method, path, json=body, headers={"Host": "evil.example.test"})
        assert error(refused) == (421, "host")


@pytest.mark.parametrize("zone", [b"Etc/Unknown", b"\xff", b"undefined"])
def test_unknown_browser_zone_does_not_block_sign_in(app, zone):
    """A browser with an unreadable or unknown time zone can still use the dashboard."""
    with TestClient(app, base_url=BASE_URL, headers={b"X-Chai-Time-Zone": zone}) as client:
        for path in ("/health", "/", "/api/v1/auth/session"):
            assert client.get(path).status_code == 200
        assert client.post("/api/v1/auth/login", json={"password": PASSWORD}).status_code == 200
        assert client.get("/api/v1/applications").status_code == 200


def test_mcp_keeps_its_own_host_code(app, agent_token):
    """MCP clients keep the code they already handle, 421 mcp_host."""
    with TestClient(app, base_url=BASE_URL) as client:
        refused = client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={**MCP_HEADERS, **agent_token["headers"], "Host": "evil.example.test"},
        )
    assert error(refused) == (421, "mcp_host")


def test_loopback_and_the_public_url_are_answered(tmp_path, owned_database, monkeypatch):
    """Every loopback name on any port, and the public URL's host, sign in and write."""
    monkeypatch.setenv("CHAI_PUBLIC_URL", "http://nas.example.test:8080")
    app = started(tmp_path, owned_database)
    with TestClient(app, base_url="http://nas.example.test:8080") as client:
        for host in ("127.0.0.1:8080", "localhost:5173", "[::1]:8080", "localhost"):
            assert client.get("/health", headers={"Host": host}).status_code == 200
        assert client.get("/").status_code == 200
        login = client.post(
            "/api/v1/auth/login",
            json={"password": PASSWORD},
            headers={"Origin": "http://nas.example.test:8080"},
        )
        assert login.status_code == 200
        client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        assert edit_profile(client, Origin="http://nas.example.test:8080").status_code == 200


def test_the_page_has_a_name_and_programs_get_the_number(tmp_path, owned_database, monkeypatch):
    """Only this one name is answered. Its cookie goes to no other server on localhost."""
    monkeypatch.delenv("CHAI_PUBLIC_URL", raising=False)
    app = started(tmp_path, owned_database)
    here = f"http://{NAME}:{PORT}"
    with TestClient(app, base_url=here) as client:
        login = client.post(
            "/api/v1/auth/login", json={"password": PASSWORD}, headers={"Origin": here}
        )
        assert login.status_code == 200
        assert "domain" not in login.headers["set-cookie"].lower()
        client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        assert edit_profile(client, Origin=here).status_code == 200
        assert error(edit_profile(client, Origin=f"http://{NAME}:3000")) == (403, "csrf")
        origin = client.get("/api/v1/workspace").json()["origin"]
        assert origin == f"http://127.0.0.1:{PORT}"
        for host in ("other.localhost", f"a.{NAME}", "chai.local"):
            assert error(client.get("/", headers={"Host": f"{host}:{PORT}"})) == (421, "host")


def test_the_hint_names_the_scheme_a_proxy_forwarded(tmp_path, owned_database, monkeypatch):
    """Behind an https proxy chai does not trust, the hint still names https.

    The browser's Origin is then https, so the http address would fail at sign-in.
    """
    monkeypatch.delenv("CHAI_PUBLIC_URL", raising=False)
    app = started(tmp_path, owned_database)
    with TestClient(app, base_url="http://chai.example.com") as client:
        refused = client.get("/", headers={"X-Forwarded-Proto": "https"})
    assert error(refused) == (421, "host")
    hint = "CHAI_PUBLIC_URL=https://chai.example.com and restart"
    assert hint in refused.json()["error"]["message"]
    monkeypatch.setenv("CHAI_PUBLIC_URL", "https://chai.example.com")
    app = started(tmp_path, owned_database, "public")
    with TestClient(app, base_url="http://chai.example.com") as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"password": PASSWORD},
            headers={"Origin": "https://chai.example.com"},
        )
    assert login.status_code == 200


@pytest.mark.parametrize(
    ("forwarded", "scheme"), [(" , https", "http"), ("javascript", "http"), (" HTTPS ", "https")]
)
def test_the_hint_takes_only_http_or_https_from_a_proxy(
    tmp_path, owned_database, monkeypatch, forwarded, scheme
):
    """Any other forwarded value leaves the request's own scheme in the hint."""
    monkeypatch.delenv("CHAI_PUBLIC_URL", raising=False)
    app = started(tmp_path, owned_database)
    with TestClient(app, base_url="http://chai.example.com") as client:
        refused = client.get("/", headers={"X-Forwarded-Proto": forwarded})
    hint = f"CHAI_PUBLIC_URL={scheme}://chai.example.com and restart"
    assert hint in refused.json()["error"]["message"]


@pytest.mark.parametrize("origin", [OTHER_PORT, "https://localhost:8080", "null"])
def test_a_session_write_from_another_origin_is_refused(client, origin):
    """Another port, another scheme or an opaque origin is refused despite a valid CSRF."""
    refused = edit_profile(client, Origin=origin)
    assert error(refused) == (403, "csrf")
    assert refused.json()["error"]["message"] == "This request came from another site."


def test_a_session_write_from_its_own_origin_or_without_one_still_needs_csrf(client):
    """A matching or missing Origin passes the Origin check and still meets the CSRF one."""
    assert edit_profile(client, Origin=BASE_URL).status_code == 200
    assert edit_profile(client).status_code == 200
    del client.headers["X-CSRF-Token"]
    assert error(edit_profile(client, Origin=BASE_URL)) == (403, "csrf")
    odd = client.patch("/api/v1/career/profile", json={}, headers={b"X-CSRF-Token": b"\xe9"})
    assert error(odd) == (403, "csrf")


def test_sign_in_is_asked_for_the_path_that_is_served(app, monkeypatch):
    """A URL built from a false Host header cannot hide which route is asked for."""
    monkeypatch.setattr(Request, "url", URL(f"{BASE_URL}/other"))
    with TestClient(app, base_url=BASE_URL) as client:
        assert error(client.get("/api/v1/applications")) == (401, "unauthorized")


def test_sign_in_from_another_origin_is_refused(tmp_path, monkeypatch):
    """Setup and sign-in from another origin set no owner and no cookie."""
    monkeypatch.delenv("CHAI_PASSWORD", raising=False)
    app = create_app(tmp_path / "claim.sqlite", start_worker=False)
    other = {"Origin": OTHER_PORT}
    claim = {"password": PASSWORD, "setup_code": app.state.auth.setup_code}
    with TestClient(app, base_url=BASE_URL) as client:
        refused = client.post("/api/v1/auth/setup", json=claim, headers=other)
        assert error(refused) == (403, "csrf") and not app.state.auth.configured()
        setup = client.post("/api/v1/auth/setup", json=claim, headers={"Origin": BASE_URL})
        assert setup.status_code == 200
        client.cookies.clear()
        refused = client.post("/api/v1/auth/login", json={"password": PASSWORD}, headers=other)
        assert error(refused) == (403, "csrf") and "set-cookie" not in refused.headers
        assert client.post("/api/v1/auth/login", json={"password": PASSWORD}).status_code == 200


def test_a_token_write_is_not_origin_checked(app, owner_token, agent_token):
    """A browser never adds a bearer token by itself, so its Origin is not checked."""
    with TestClient(app, base_url=BASE_URL) as client:
        for token in (owner_token, agent_token):
            assert edit_profile(client, Origin=OTHER_PORT, **token["headers"]).status_code == 200


def test_two_workspaces_on_one_host_keep_their_own_sessions(tmp_path):
    """Signing in to a second workspace on another port keeps the first one signed in."""
    first, second = (
        create_app(tmp_path / name / "chai.sqlite", start_worker=False)
        for name in ("first", "second")
    )
    for app in (first, second):
        app.state.auth.setup(PASSWORD)
    names = [first.state.auth.cookie, second.state.auth.cookie]
    assert all(re.fullmatch(r"chai_session_[0-9a-f]{8}", name) for name in names)
    assert names[0] != names[1]
    with (
        TestClient(first, base_url="http://localhost:8080") as one,
        TestClient(second, base_url="http://localhost:8081") as other,
    ):
        # A browser keeps one cookie jar per host, whatever the port.
        jar = {}
        for client in (one, other):
            jar.update(client.post("/api/v1/auth/login", json={"password": PASSWORD}).cookies)
        for client in (one, other):
            client.cookies.clear()
            client.cookies.update(jar)
            assert client.get("/api/v1/auth/session").json()["authenticated"] is True
        # The first workspace's session, offered under the second's name, is refused.
        other.cookies.clear()
        other.cookies.set(names[1], jar[names[0]])
        assert other.get("/api/v1/jobs").status_code == 401


def test_a_new_password_keeps_the_cookie_name_and_ends_sessions(app, client, owner_session):
    """The password change merges the auth settings: new secret, same cookie id."""
    name = app.state.auth.cookie
    change = {"current_password": PASSWORD, "password": "another-synthetic-password"}
    changed = client.post("/api/v1/auth/password", json=change)
    assert changed.status_code == 200
    assert f'{name}=""' in changed.headers["set-cookie"]
    assert app.state.auth.cookie == name
    client.cookies.set(name, owner_session[0])
    assert client.get("/api/v1/jobs").status_code == 401


def test_a_started_workspace_gets_its_cookie_name_once(tmp_path):
    """Setup gives the workspace a cookie name that survives a restart."""
    workspace = Workspace(tmp_path / "workspace.sqlite")
    assert Auth(workspace).cookie == "chai_session"
    Auth(workspace).setup(PASSWORD)
    name = Auth(workspace).cookie
    assert re.fullmatch(r"chai_session_[0-9a-f]{8}", name)
    assert Auth(workspace).cookie == name
    assert name.endswith(Auth(workspace).workspace_id)


def test_a_token_cannot_sign_browsers_out(client, owner_token, agent_token):
    """Owner and agent tokens are refused; the session itself still signs out."""
    for token in (owner_token, agent_token):
        refused = client.post("/api/v1/auth/logout", headers=token["headers"])
        assert error(refused) == (403, "forbidden")
        assert client.get("/api/v1/auth/session").json()["authenticated"] is True
    assert client.get("/api/v1/auth/session").json()["workspace"]
    signed_out = client.post("/api/v1/auth/logout")
    assert signed_out.status_code == 200
    # Which workspace this is, only its owner is told.
    session = client.get("/api/v1/auth/session").json()
    assert (session["authenticated"], session["workspace"]) == (False, None)
