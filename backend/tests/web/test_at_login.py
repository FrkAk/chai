"""Only the direct owner session may see or change this computer's login item."""

import sys
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from chai.cli import main
from chai.web import at_login, installation

URL = "/api/v1/at-login"
ORIGIN = "http://127.0.0.1:48923"


@pytest.fixture
def browser(app, owner_session, monkeypatch, tmp_path):
    """Provide the service with its own desktop, configuration and private home."""
    for name, value in {
        "HOME": tmp_path,
        "XDG_CONFIG_HOME": tmp_path / "config",
        "CHAI_HOME": tmp_path / "chai",
        "CHAI_URL": ORIGIN,
        "CHAI_DATABASE": app.state.workspace.db.path,
        "PATH": tmp_path,
        "DISPLAY": ":0",
    }.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    (tmp_path / "uv").touch(mode=0o700)
    assert at_login.place().is_relative_to(tmp_path)
    monkeypatch.setattr(installation, "in_container", lambda: False)
    app.state.workspace.update_control = tmp_path / "chai/v4-48923.sock"
    cookie, csrf = owner_session
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 45000)) as client:
        client.cookies.set(app.state.auth.cookie, cookie)
        client.headers.update({"origin": ORIGIN, "x-csrf-token": csrf})
        yield client


def test_switch_and_command_share_the_entry(browser, app, monkeypatch):
    """Use the listener and actual database, even after an explicit database start."""
    assert browser.get(URL).json() == {"on": False}
    assert main(["at-login", "on"]) == 0
    assert browser.get(URL).json() == {"on": True}
    assert browser.patch(URL, json={"on": False}).json() == {"on": False}
    assert not at_login.place().exists()
    with monkeypatch.context() as service:
        service.setenv("CHAI_DATABASE", "unused.sqlite")
        service.setenv("CHAI_URL", "http://localhost:48924")
        assert browser.patch(URL, json={"on": True}).json() == {"on": True}
    text = at_login.place().read_text()
    assert f"CHAI_URL={ORIGIN}" in text
    assert f"CHAI_DATABASE={app.state.workspace.db.path}" in text
    assert "unused.sqlite" not in text
    assert main(["at-login", "off"]) == 0
    assert browser.get(URL).json() == {"on": False}


@pytest.mark.parametrize("on", [True, False])
def test_another_copy_is_off_here_and_can_be_replaced(browser, monkeypatch, tmp_path, on):
    """Report only the other copy, even if its folder is gone or its old file holds a secret."""
    with monkeypatch.context() as other:
        other.setattr(at_login, "FOLDER", tmp_path / "old-copy")
        assert main(["at-login", "on"]) == 0
    path = at_login.place()
    path.write_text(
        path.read_text().replace("CHAI_URL=http://", "CHAI_URL=http://user:invented-secret@")
    )
    assert browser.get(URL).json() == {
        "on": False,
        "message": "Another copy of chai starts at login.",
    }
    assert browser.patch(URL, json={"on": on}).json() == {"on": on}
    assert at_login.read() == ("on" if on else "off")
    if on:
        assert "invented-secret" not in path.read_text()


def test_only_the_local_browser_may_use_the_switch(browser, app, token, monkeypatch):
    """Refuse before touching any file, even with both cookie and key."""
    monkeypatch.setattr(at_login, "place", lambda: pytest.fail("read login item"))
    for extra in (
        token(kind="owner")["headers"],
        token(scope="interactive")["headers"],
        {"via": "proxy"},
        {"x-forwarded-host": "localhost"},
        {"x-operational-token": "invented"},
        {"x-transfer-token": "invented"},
    ):
        assert browser.get(URL, headers=extra).status_code == 403
        assert browser.patch(URL, headers=extra, json={"on": True}).status_code == 403
    for extra in ({"x-csrf-token": "wrong"}, {"origin": "http://localhost:48923"}):
        assert browser.patch(URL, headers=extra, json={"on": True}).status_code == 403
    for body in ({"on": "true"}, {"on": True, "path": "new"}):
        assert browser.patch(URL, json=body).status_code == 422
    del browser.headers["origin"]
    assert browser.patch(URL, json={"on": True}).status_code == 403
    with closing(
        TestClient(app, base_url=ORIGIN, client=("192.0.2.1", 45000), cookies=browser.cookies)
    ) as remote:
        assert remote.get(URL).status_code == 403
        assert (
            remote.patch(
                URL, headers={**browser.headers, "origin": ORIGIN}, json={"on": True}
            ).status_code
            == 403
        )
    app.state.workspace.demo = True
    assert browser.get(URL).status_code == 403
    assert browser.patch(URL, json={"on": True}, headers={"origin": ORIGIN}).status_code == 403


@pytest.mark.parametrize("missing", ["desktop", "uv", "settings"])
def test_launch_requirements_never_block_turning_login_off(browser, monkeypatch, tmp_path, missing):
    """The owner can still see and remove an existing entry when it cannot be recreated."""
    monkeypatch.setattr(sys, "platform", "linux")
    assert browser.patch(URL, json={"on": True}).json() == {"on": True}
    if missing == "desktop":
        monkeypatch.delenv("DISPLAY")
    elif missing == "uv":
        (tmp_path / "uv").unlink()
        monkeypatch.delenv("UV", raising=False)
    else:
        monkeypatch.setenv("CHAI_URL", "http://localhost/?key=invented-secret")
    assert browser.get(URL).json() == {"on": True}
    assert browser.patch(URL, json={"on": False}).json() == {"on": False}
    assert not at_login.place().exists()
    for result in (browser.get(URL), browser.patch(URL, json={"on": True})):
        assert result.status_code == 409
        assert "invented-secret" not in result.text
        if missing == "settings":
            assert "CHAI_URL" in result.text
    assert browser.patch(URL, json={"on": False}).json() == {"on": False}
    assert not at_login.place().exists()


@pytest.mark.parametrize("reason", ["container", "foreground", "foreign"])
def test_a_refusal_changes_nothing(browser, app, monkeypatch, reason):
    """Neither reading nor writing may bypass a refusal for this installation."""
    if reason == "container":
        monkeypatch.setattr(installation, "in_container", lambda: True)
    elif reason == "foreground":
        del app.state.workspace.update_control
    path = at_login.place()
    if reason == "foreign":
        path.parent.mkdir(parents=True)
        path.write_text("invented-secret")
    for result in (
        browser.get(URL),
        browser.patch(URL, json={"on": True}),
        browser.patch(URL, json={"on": False}),
    ):
        assert result.status_code == 409
        assert "invented-secret" not in result.text
    if reason == "foreign":
        assert path.read_text() == "invented-secret"
    else:
        assert not path.exists()


def test_no_login_tool(mcp):
    """The login file is out of reach of MCP."""
    for name, body in (("at_login_get", {}), ("at_login_choose", {"on": True})):
        _, error = mcp.call(name, body)
        assert error["code"] == "owner_only"


def test_login_io_errors_do_not_expose_paths(browser, monkeypatch):
    """Report which action failed without disclosing the path or contents."""

    def unavailable():
        """Stand in for an unreadable login entry."""
        raise OSError("private-path")

    monkeypatch.setattr(at_login, "read", unavailable)
    for result, action in (
        (browser.get(URL), "check"),
        (browser.patch(URL, json={"on": True}), "save"),
    ):
        assert result.status_code == 500
        assert f"Could not {action}" in result.text
        assert "private-path" not in result.text
