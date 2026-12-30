"""The start at login: one file in a temporary home, never in that of the person at this computer."""

import os
import plistlib
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from chai.cli import main
from chai.web import at_login

BACKEND = Path(at_login.__file__).parents[1]
# Foreground settings and secrets are left out of the login service.
LEFT_OUT = {"CHAI_HOST", "CHAI_PORT", "CHAI_PASSWORD", "CHAI_TOKEN"}


@pytest.fixture(params=["linux", "darwin"])
def login(request, tmp_path, monkeypatch):
    """A computer with this system, an odd home and a uv without a network."""
    home = tmp_path / """my "50%" $HOME's `home`"""
    home.mkdir()
    uv = home / "uv"
    # Without a network `uv sync` can fail when chai or a package has to be built.
    uv.write_text(
        '#!/bin/sh\n[ "$1" = sync ] && echo "no network" && exit 2\n'
        '[ "$1 $2 $3" = "run --no-sync chai" ] || exit 9\n'
        f'shift 3\npwd\nexec "{Path(sys.executable).with_name("chai")}" "$@"\n'
    )
    uv.chmod(0o700)
    for name in (*at_login.KEPT, "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "UV", "CHAI_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    monkeypatch.setattr(sys, "platform", request.param)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{home}{os.pathsep}/usr/bin{os.pathsep}/bin")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("CHAI_HOME", str(home / "chai"))
    return home


def argument(text):
    """What the system hands to /bin/sh, read as its specification says."""
    if text.startswith("<?xml"):
        shell, option, command = plistlib.loads(text.encode())["ProgramArguments"]
        assert (shell, option) == ("/bin/sh", "-c")
        return command
    [value] = re.findall(r"^Exec=/bin/sh -c (.+)$", text, re.MULTILINE)
    # A quoted argument there follows the rules of a shell.
    script = "printf %s " + value.replace("\\\\", "\\")
    result = subprocess.run(["/bin/sh", "-c", script], capture_output=True, check=True, timeout=5)
    return result.stdout.decode().replace("%%", "%")


def test_on_and_off_change_one_file(login, capsys):
    """Twice the same is fine, and the file says where it is from."""
    path = at_login.place()
    assert path.is_relative_to(login)
    assert main(["at-login", "off"]) == 0 and not path.parent.exists()
    for _ in range(2):
        assert main(["at-login", "on"]) == 0
        assert at_login.read() is not None and str(path) in capsys.readouterr().out
    assert at_login.MARK in path.read_text().splitlines()[path.suffix == ".plist"]
    assert [file.name for file in path.parent.iterdir()] == [path.name]
    for _ in range(2):
        assert main(["at-login", "off"]) == 0
        assert not path.exists() and at_login.read() is None


@pytest.mark.parametrize("state", ["on", "off"])
def test_a_file_from_somebody_else_stays(login, state, capsys):
    """Also a link that leads nowhere."""
    path = at_login.place()
    path.parent.mkdir(parents=True)
    path.write_text("mine")
    assert main(["at-login", state]) == 1 and "is not from chai" in capsys.readouterr().err
    assert path.read_text() == "mine"
    with pytest.raises(at_login.Blocked):
        at_login.read()
    path.unlink()
    path.symlink_to("nowhere")
    assert main(["at-login", state]) == 1 and path.is_symlink()


def test_the_file_keeps_the_settings_and_no_secret(login, monkeypatch):
    """An invented password and key are set, and neither reaches the file."""
    monkeypatch.setenv("CODEX_HOME", str(login / "codex"))
    for name in ("CHAI_TOKEN", "CHAI_PASSWORD", "CHAI_OWNER_PASSWORD", "HTTPS_PROXY"):
        monkeypatch.setenv(name, "synthetic-secret")
    assert main(["at-login", "on"]) == 0
    text = at_login.place().read_text()
    assert "synthetic-secret" not in text
    seen = argument(text).replace("""'"'"'""", "'")
    for name in ("PATH", "CHAI_HOME", "CODEX_HOME"):
        assert f"{name}={os.environ[name]}" in seen
    assert "CHAI_URL" not in seen


def test_every_setting_of_the_service_is_kept_or_left_out_on_purpose():
    """A new variable must not change what chai does only when it starts at login."""
    found = set()
    for file in BACKEND.rglob("*.py"):
        found |= set(re.findall(r'environ(?:\.get\(|\[)"(CHAI_\w+)"', file.read_text()))
    assert found == {name for name in at_login.KEPT if name.startswith("CHAI_")} | LEFT_OUT


def test_the_login_starts_the_same_chai_without_a_browser(
    login, tmp_path, monkeypatch, owned_database, capsys, offline_python
):
    """Run what the system would run, with nothing but a home."""
    database = tmp_path / "chai.sqlite"
    shutil.copyfile(owned_database, database)
    opened = tmp_path / "opened"
    browser = login / "xdg-open"
    browser.write_text(f'#!/bin/sh\ntouch "{opened}"\n')
    browser.chmod(0o700)
    (tmp_path / "index.html").write_text("dashboard")
    with socket.create_server(("127.0.0.1", 0)) as port:
        url = f"http://127.0.0.1:{port.getsockname()[1]}"
    for name, value in {
        "CHAI_URL": url,
        "CHAI_DATABASE": database,
        "CHAI_FRONTEND": tmp_path,
        "CHAI_AI_HELPER": "off",
    }.items():
        monkeypatch.setenv(name, str(value))
    assert main(["at-login", "on"]) == 0
    command = ["/bin/sh", "-c", argument(at_login.place().read_text())]
    done = subprocess.run(
        command,
        env={
            "HOME": str(login),
            "XDG_CONFIG_HOME": str(login / "config"),
            "PYTHONPATH": offline_python,
        },
        check=False,
        timeout=45,
    )
    log = (login / "chai/login.log").read_text()
    try:
        assert done.returncode == 0 and "Chai is running at" in log, log
        assert log.startswith(f"no network\n{at_login.FOLDER}\n")
        assert "/start/" not in log and not opened.exists()
        capsys.readouterr()
        assert main(["status"]) == 0
        assert f"\nStart at login: on. Log: {login}/chai/login.log\n" in capsys.readouterr().out
    finally:
        assert main(["stop"]) == 0


def test_a_moved_folder_is_told_in_the_log(login, tmp_path, monkeypatch):
    """The start at login has no terminal that could show it, and starts nothing elsewhere."""
    monkeypatch.setattr(at_login, "FOLDER", tmp_path / "moved")
    at_login.FOLDER.mkdir()
    (at_login.FOLDER / "pyproject.toml").touch()
    assert main(["at-login", "on"]) == 0
    command = ["/bin/sh", "-c", argument(at_login.place().read_text())]
    at_login.FOLDER.rename(tmp_path / "elsewhere")
    done = subprocess.run(command, env={}, capture_output=True, check=False, timeout=10)
    assert done.returncode and (done.stdout, done.stderr) == (b"", b"")
    [line] = (login / "chai/login.log").read_text().splitlines()
    assert str(tmp_path / "moved") in line


@pytest.mark.parametrize("runtime", ["run", None])
def test_a_link_that_goes_at_logout_is_written_as_its_folder(login, monkeypatch, runtime):
    """fnm links Node for each terminal, on macOS outside a runtime folder. Other links stay."""
    node = login / "node-versions/v26/bin"
    node.mkdir(parents=True)
    links = [login / "run/fnm_multishells/1_2", login / "installs/lts"]
    for link in links:
        link.parent.mkdir(parents=True)
        link.symlink_to(node.parent)
    if runtime:
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(login / runtime))
    monkeypatch.setenv("PATH", os.pathsep.join(f"{link}/bin" for link in links))
    assert at_login.search_path() == f"{node.resolve()}{os.pathsep}{links[1]}/bin"


@pytest.mark.parametrize(
    "system, change, message",
    [
        ("linux", {"DISPLAY": ""}, "only on macOS and on a Linux desktop"),
        ("freebsd15", {}, "only on macOS and on a Linux desktop"),
        ("linux", {"CHAI_URL": "https://chai.example.org"}, "address on this machine"),
        ("linux", {"PATH": "/nowhere"}, "Run this with uv"),
    ],
)
def test_where_it_cannot_work_nothing_is_written(
    tmp_path, monkeypatch, capsys, system, change, message
):
    """A server without a desktop, another system, a chai on another machine, no uv."""
    for name in ("XDG_CONFIG_HOME", "WAYLAND_DISPLAY", "UV", "CHAI_URL"):
        monkeypatch.delenv(name, raising=False)
    settings = {"HOME": tmp_path, "CHAI_HOME": tmp_path / "chai", "DISPLAY": ":0"} | change
    for name, value in settings.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.setattr(sys, "platform", system)
    assert main(["at-login", "on"]) == 2 and message in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("name", ["CHAI_URL", "CHAI_PUBLIC_URL", "CHAI_BACKUP_DIR", "CODEX_HOME"])
@pytest.mark.parametrize(
    "value", ["http://user:synthetic-secret@localhost", "http://localhost/?key=synthetic-secret"]
)
def test_a_secret_in_an_address_never_reaches_the_entry(login, monkeypatch, capsys, name, value):
    """Refuse credentials even in a setting normally used for a folder."""
    monkeypatch.setenv(name, value)
    assert main(["at-login", "on"]) == 2
    error = capsys.readouterr().err
    assert name in error and "synthetic-secret" not in error
    assert not at_login.place().exists()


def test_a_marker_does_not_authorize_an_edit_or_a_link(login):
    """Another file with the same comment, or a link to a real entry, stays intact."""
    assert main(["at-login", "on"]) == 0
    path = at_login.place()
    other = login / "original"
    path.rename(other)
    path.symlink_to(other)
    assert main(["at-login", "off"]) == 1
    assert path.is_symlink()
    path.unlink()
    changed = other.read_text().replace("--no-browser", "--help")
    path.write_text(changed)
    for action in ("on", "off"):
        assert main(["at-login", action]) == 1
        assert path.read_text() == changed


def test_a_second_workspace_keeps_the_first_entry(login, monkeypatch):
    """A second database cannot take over or delete the login of the first."""
    assert main(["at-login", "on"]) == 0
    before = at_login.place().read_bytes()
    monkeypatch.setenv("CHAI_DATABASE", str(login / "second.sqlite"))
    for action in ("on", "off"):
        assert main(["at-login", action]) == 1
        assert at_login.place().read_bytes() == before


def test_old_entry_with_an_unsafe_origin_names_only_the_setting(login, capsys):
    """Report credentials saved by an older version without printing them or the command."""
    from chai.cli.at_login import state

    path = at_login.place()
    path.parent.mkdir(parents=True)
    path.write_text(
        at_login.entry(
            "uv",
            at_login.FOLDER,
            login / "chai/login.log",
            {"PATH": "/bin", "CHAI_PUBLIC_URL": "https://u:synthetic-secret@example.test"},
        )
    )
    summary = state()
    assert "CHAI_PUBLIC_URL in the existing login file" in summary
    assert "synthetic-secret" not in summary
    assert main(["at-login", "on"]) != 0
    error = capsys.readouterr().err
    assert "CHAI_PUBLIC_URL" in error and "synthetic-secret" not in error


def test_the_service_keeps_its_listener_and_explicit_database(login, monkeypatch):
    """An explicit database wins and repeated login starts do not grow PATH."""
    database = login / "the chosen file.sqlite"
    url = "http://127.0.0.1:48923"
    monkeypatch.setenv("CHAI_DATABASE", str(login / "unused"))
    monkeypatch.setenv("PATH", f"{login}:/bin:{login}:.:relative")
    monkeypatch.setenv("CHAI_PUBLIC_URL", "https://chai.example.test:8443")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-7")
    monkeypatch.delenv("DISPLAY")
    at_login.change(True, database=database, url=url)
    path = at_login.place()
    assert path.stat().st_mode & 0o777 == 0o600
    text = at_login.read(database=database).decode()
    _, _, settings = at_login.unpack(text)
    assert settings == {
        "PATH": f"{login}:/bin",
        "CHAI_HOME": str(login / "chai"),
        "CHAI_DATABASE": str(database),
        "CHAI_PUBLIC_URL": "https://chai.example.test:8443",
        "CHAI_URL": url,
    }
    at_login.change(False, database=database)
    assert not path.exists()


def test_a_different_checkout_or_moved_folder_stays(login, monkeypatch):
    """Never claim an entry from another copy, even after its folder disappears."""
    other = login / "other checkout"
    other.mkdir()
    (other / "pyproject.toml").touch()
    with monkeypatch.context() as environment:
        environment.setattr(at_login, "FOLDER", other)
        at_login.change(True)
    path = at_login.place()
    original = path.read_bytes()
    with pytest.raises(at_login.Blocked, match="Another copy"):
        at_login.change(False)
    other.rename(login / "new location")
    with pytest.raises(at_login.Blocked, match="missing"):
        at_login.change(True)
    assert path.read_bytes() == original


@pytest.mark.parametrize("on", [True, False])
def test_another_change_wins(login, monkeypatch, on):
    """A competing editor between the two reads keeps its file."""
    at_login.change(True)
    read = at_login.read
    path = at_login.place()

    def changed(**kwargs):
        """Install the competing edit after the first read."""
        result = read(**kwargs)
        path.write_text("changed")
        return result

    monkeypatch.setattr(at_login, "read", changed)
    with pytest.raises(at_login.Blocked):
        at_login.change(on)
    assert path.read_text() == "changed"
    assert list(path.parent.iterdir()) == [path]
