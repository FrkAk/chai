"""Update an isolated background service from a local Git release, with no network."""

import fcntl
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import httpx
import pytest

from chai.cli import main, update
from chai.cli.client import Failure
from chai.common import now
from chai.web import background, build
from cli.test_chai_start import address

ROOT = Path(__file__).resolve().parents[3]
UV = shutil.which("uv") or os.getenv("UV")


def git(folder, *args, data=None):
    """Use only the test's repositories and configuration."""
    return subprocess.run(
        ["git", *args],
        cwd=folder,
        input=data,
        text=True,
        capture_output=True,
        env={"HOME": str(folder.parent), "PATH": os.defpath},
        check=True,
        timeout=15,
    ).stdout.strip()


def publish(folder, version, files, parent=""):
    """Import an invented release history without a local Git identity or signing keys."""
    changes = "".join(
        f"M 100644 inline {path}\ndata {len(text.encode())}\n{text}\n"
        for path, text in files.items()
    )
    base = f"from {parent}\n" if parent else ""
    git(
        folder,
        "fast-import",
        "--quiet",
        data=(
            "commit refs/heads/stable\ncommitter Publisher <publisher@example.org> 1000000000 +0000\n"
            f"data 7\nrelease\n{base}{changes}\n"
            f"tag v{version}\nfrom refs/heads/stable\ntagger Publisher <publisher@example.org> 1000000000 +0000\n"
            "data 3\ntag\n"
        ),
    )
    return git(folder, "rev-parse", "stable")


@pytest.fixture
def clone(tmp_path, monkeypatch):
    """A real, clean stable clone plus a local publisher with an annotated newer release."""
    source = tmp_path / "source"
    root = tmp_path / "my chai"
    git(tmp_path, "init", "--bare", "-b", "stable", str(source))
    old = publish(
        source,
        "0.1.0",
        {
            ".gitignore": "backend/\n.venv/\nfrontend/dist/\nnode_modules/\n*.log\n",
            "backend/chai/__init__.py": '__version__ = "0.1.0"\n',
            "pyproject.toml": '[project]\nversion = "0.1.0"\n',
            **{f"frontend/{file}": "old" for file in build.SOURCES},
        },
    )
    git(tmp_path, "clone", str(source), str(root))
    git(root, "remote", "set-url", "origin", "git@github.com:FrkAk/chai.git")
    new = publish(
        source,
        "0.1.1",
        {
            "backend/chai/__init__.py": '__version__ = "0.1.1"\n',
            "pyproject.toml": '[project]\nversion = "0.1.1"\n',
            "frontend/index.html": "new",
            "release.log": "published",
        },
        old,
    )
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", os.defpath)
    monkeypatch.setattr(update, "ROOT", root)
    monkeypatch.setattr(update, "REPOSITORY", str(source))
    monkeypatch.setattr(update, "__version__", "0.1.0")
    return SimpleNamespace(root=root, source=source, old=old, new=new)


@pytest.mark.parametrize("change", ["added", "edited", "staged", "ignored", "branch", "origin"])
def test_a_local_change_is_never_an_update_target(clone, tmp_path, change):
    """Even a file Git ignores must survive when the next release adds its path."""
    root = clone.root
    if change == "branch":
        git(root, "switch", "-c", "mine")
    elif change == "origin":
        git(root, "remote", "set-url", "origin", "https://example.org/FrkAk/chai")
    else:
        file = root / {"added": "mine", "ignored": "release.log"}.get(change, "pyproject.toml")
        file.write_text("mine")
        if change == "staged":
            git(root, "add", "pyproject.toml")
    with pytest.raises(Failure) as failure:
        old = update.checkout()
        new, _ = update.release(tmp_path / "download", old)
        update.ready(old, new)
    assert git(root, "rev-parse", "HEAD") == clone.old
    if change not in ("branch", "origin"):
        assert "folder has changes" in str(failure.value)
        assert file.read_text() == "mine"


@pytest.mark.parametrize("change", ["moved", "current", "diverged", "unreachable"])
def test_only_a_newer_release_on_stable_can_move_the_clone(clone, tmp_path, change, monkeypatch):
    """Use the highest numeric tag, never text from a tag as an option or command."""
    if change == "moved":
        git(clone.source, "tag", "v0.1.10", clone.old)
    if change == "current":
        monkeypatch.setattr(update, "__version__", "0.1.1")
    if change == "unreachable":
        monkeypatch.setattr(update, "REPOSITORY", str(tmp_path / "absent"))
    with pytest.raises(Failure) as failure:
        update.release(tmp_path / "download", "0" * 40 if change == "diverged" else clone.old)
    if change == "unreachable":
        assert "GitHub" in str(failure.value) and "connection" in str(failure.value)
    assert git(clone.root, "rev-parse", "HEAD") == clone.old


def test_a_token_cannot_update(monkeypatch, capsys):
    """The local command refuses a key before consulting Git or the running service."""
    monkeypatch.setenv("CHAI_TOKEN", "synthetic")
    assert main(["update"]) == 4
    assert "without CHAI_TOKEN" in capsys.readouterr().err


def test_busy_includes_a_reserved_run_a_cv_and_a_job_already_out(workspace):
    """Cover both sides of the handoff from a reservation to a running task."""
    workspace.maintenance = False
    helper = workspace.helper = SimpleNamespace(
        starting=set(), reading=False, writing=None, proposing=None, answers={}, running={}
    )
    assert not background.busy(workspace)
    for name in vars(helper):
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(helper, name, ["run"])
            assert background.busy(workspace)
    workspace.db.execute(
        "INSERT INTO settings(key,data,version,updated_at) VALUES('matching_runtime',?,1,?)",
        (json.dumps({"started": [[now(), "job"]], "pending": {"job": ["runner", "codex"]}}), now()),
    )
    assert background.busy(workspace)


def script(file, text):
    """Stand in for an installed tool using the test interpreter."""
    # Stand-ins must not import chai through the server's offline sitecustomize.
    file.write_text(f"#!{sys.executable} -S\n" + text)
    file.chmod(0o700)


@pytest.fixture
def installed(clone, tmp_path, owned_database, offline_python):
    """Install chai's real command and server with stand-ins for package downloads only."""
    root = clone.root
    package = root / "backend/chai"
    original = (package / "__init__.py").read_bytes()
    shutil.copytree(
        ROOT / "backend/chai",
        package,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    (package / "__init__.py").write_bytes(original)
    tools = tmp_path / "tools"
    tools.mkdir()
    script(tools / "node", 'print("v26.1.0")')
    script(
        tools / "npm",
        """
import os, sys
from pathlib import Path
if "npm_config_prefix" in os.environ and sys.argv[1] != "--version":
    assert "--prefix" in sys.argv and Path(sys.argv[sys.argv.index("--prefix") + 1]) == Path.cwd()
    assert "--no-global" in sys.argv
if sys.argv[1] == "--version":
    print("11.1.0")
elif sys.argv[1] == "ci":
    Path("node_modules").mkdir()
else:
    if os.getenv("FAULT") == "build":
        sys.exit(1)
    target = Path(sys.argv[-1])
    target.mkdir()
    (target / "index.html").write_text(Path("index.html").read_text())
""",
    )
    script(
        tools / "uv",
        """
import os, sys, shutil
from pathlib import Path
env = Path(os.environ["UV_PROJECT_ENVIRONMENT"])
assert env == Path.cwd() / ".venv"
fault = os.getenv("FAULT")
offline = "--offline" in sys.argv
if "UV_PROJECT" in os.environ:
    for option in ("--project", "--directory"):
        assert Path(sys.argv[sys.argv.index(option) + 1]) == Path.cwd()
if offline and fault == "reset":
    Path(".git/index.lock").touch()
    sys.exit(1)
if fault == "download" or offline and fault == "sync":
    sys.exit(1)
(env / "bin").mkdir(parents=True)
shutil.copy(Path(sys.prefix) / "pyvenv.cfg", env)
python = env / "bin/python"
if offline and fault in ("start", "write"):
    python.symlink_to(os.environ["BROKEN"])
else:
    python.symlink_to(sys.executable)
(env / "version").write_text("new" if offline else "old")
""",
    )
    database = tmp_path / "this database.sqlite"
    shutil.copyfile(owned_database, database)
    script(
        tools / "broken",
        """
import os, sqlite3, sys
import chai
assert chai.__version__ == "0.1.1"
if os.getenv("FAULT") == "write":
    sqlite3.connect(os.environ["DATABASE"]).execute("PRAGMA user_version=999").close()
sys.exit(1)
""",
    )
    env = {
        "HOME": str(tmp_path),
        "PATH": f"{tools}:{os.defpath}",
        "CHAI_HOME": str(tmp_path / "home"),
        "CHAI_URL": address(),
        "CHAI_AI_HELPER": "off",
        "CHAI_BACKUP_KEEP": "0",
        "DATABASE": str(database),
        "BROKEN": str(tools / "broken"),
        "UV_PROJECT_ENVIRONMENT": str(root / ".venv"),
        "PYTHONPATH": f"{offline_python}:{root / 'backend'}:{Path(httpx.__file__).parents[1]}",
    }
    subprocess.run(["uv", "sync"], env=env, cwd=root, check=True, timeout=5)

    def cli(*args, expected=0, **options):
        """Run the actual entry point with only the fixed GitHub URL replaced."""
        command = (
            "import sys; from chai.cli import main, update; "
            "update.REPOSITORY=sys.argv.pop(1); sys.exit(main())"
        )
        result = subprocess.run(
            [root / ".venv/bin/python", "-P", "-c", command, clone.source, *args],
            env=env | options,
            check=False,
            cwd=root,
            capture_output=True,
            timeout=45,
            text=True,
        )
        output = result.stdout + result.stderr
        assert result.returncode == expected, output
        assert "Traceback" not in output
        return output

    try:
        cli("start", "--no-browser", "--database", str(database))
        yield cli, env
    finally:
        if list(Path(env["CHAI_HOME"]).glob("*.sock")):
            cli("stop")


@pytest.mark.parametrize("fault", ["", "build", "download", "sync", "start", "write"])
def test_the_switch_keeps_the_workspace_and_recovers_only_before_a_write(
    clone, installed, tmp_path, fault
):
    """Exercise Git, dashboard installation, backup, shutdown, startup and both recovery paths."""
    cli, env = installed
    root = clone.root
    url = env["CHAI_URL"]
    old = git(root, "rev-parse", "HEAD")
    output = cli("update", expected=1 if fault else 0, FAULT=fault)
    changed = fault in ("", "write")
    assert git(root, "rev-parse", "HEAD") == (clone.new if changed else old), output
    assert (root / ".venv/version").read_text() == ("new" if changed else "old")
    assert (root / "frontend/dist/index.html").read_text() == ("new" if changed else "old")
    assert build._current(root / "frontend/dist", build.SOURCES)
    assert not (Path(env["CHAI_HOME"]) / "chai.sqlite").exists()
    backups = list(tmp_path.glob("this database.pre-update-*.sqlite"))
    if fault in ("build", "download"):
        assert not backups and "prepare" in output
        if fault == "download":
            assert "uv version" in output
    else:
        [backup] = backups
        assert str(backup) in output and backup.stat().st_mode & 0o777 == 0o600
        with closing(sqlite3.connect(backup)) as copy:
            assert copy.execute("PRAGMA quick_check").fetchone() == ("ok",)
            assert json.loads(
                copy.execute("SELECT data FROM settings WHERE key='continuity'").fetchone()[0]
            ) == {"backup": True}
    if fault == "write":
        assert "Keep the new version" in output
        with closing(sqlite3.connect(env["DATABASE"])) as db:
            assert db.execute("PRAGMA user_version").fetchone() == (999,)
        return
    with httpx.Client(base_url=url, trust_env=False, timeout=3) as client:
        assert client.get("/health").json()["version"] == ("0.1.1" if changed else "0.1.0")
        assert client.get("/").text == ("new" if changed else "old")
        if fault in ("sync", "start"):
            assert "previous chai is running again" in output
            login = client.post("/api/v1/auth/login", json={"password": "synthetic-password"})
            assert login.json()["authenticated"]


def test_rollback_keeps_the_database_and_backup_in_a_cache_directory(clone, installed):
    """Only compiled Python files belong to rollback, even beside a custom workspace."""
    cli, env = installed
    cli("stop")
    cache = clone.root / "backend/chai/__pycache__"
    cache.mkdir(exist_ok=True)
    database = cache / "work.sqlite"
    shutil.copyfile(env["DATABASE"], database)
    cli("start", "--no-browser", "--database", str(database))
    output = cli("update", expected=1, FAULT="sync")
    assert "previous chai is running again" in output
    [backup] = cache.glob("work.pre-update-*.sqlite")
    assert str(backup) in output
    with httpx.Client(base_url=env["CHAI_URL"], trust_env=False, timeout=3) as browser:
        assert browser.get("/api/v1/auth/session").json()["configured"]


@pytest.mark.parametrize("node,npm", [("v24.1.0", "11.1.0"), ("v26.1.0", "10.1.0")])
def test_old_tools_stop_before_fetching(clone, tmp_path, monkeypatch, node, npm):
    """No server stop or network access is needed to diagnose the tools."""
    script(tmp_path / "node", f"print({node!r})")
    script(tmp_path / "npm", f"print({npm!r})")
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(Failure, match="Install Node"):
        update.prepare(tmp_path / "unused", clone.old)


def test_the_server_checks_work_again_after_the_backup(installed):
    """A second check on the socket catches a job handed out during preparation."""
    _, env = installed
    [path] = Path(env["CHAI_HOME"]).glob("*.sock")
    since, *_ = json.loads(update.request(path, "update-check"))
    backup = json.loads(update.request(path, f"update-backup {since}"))
    assert Path(backup).is_file()
    with closing(sqlite3.connect(env["DATABASE"])) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO settings(key,data,version,updated_at) VALUES('matching_runtime',?,1,?)",
            (
                json.dumps({"started": [[now(), "job"]], "pending": {"job": ["runner", "codex"]}}),
                now(),
            ),
        )
    with pytest.raises(Failure, match="busy"):
        update.request(path, f"update-stop {since}")
    assert update.request(path, "status") == since


@pytest.mark.parametrize("fault", ["backup", "stop"])
def test_a_failed_backup_or_unconfirmed_stop_cannot_switch(
    clone, installed, tmp_path, monkeypatch, fault
):
    """Keep the original server and checkout when the socket refuses a step."""
    _, env = installed
    [path] = Path(env["CHAI_HOME"]).glob("*.sock")
    command = update.start.command

    def refuse(path, action, **kwargs):
        """Refuse one control operation without stopping the real server."""
        if action.startswith(f"update-{fault} "):
            return "failed"
        return command(path, action, **kwargs)

    monkeypatch.setattr(update.start, "command", refuse)
    monkeypatch.setattr(update, "prepare", update.release)
    with update.Client(url=env["CHAI_URL"]) as client, pytest.raises(Failure, match=fault):
        update.update(client, path, tmp_path / "release")
    assert git(clone.root, "rev-parse", "HEAD") == clone.old
    assert command(path, "status")


@pytest.mark.parametrize("fault", ["merge", "late", "bytecode", "dashboard", "edited", "alive"])
def test_a_failed_switch_only_reverts_a_clean_exact_release_after_exit(
    clone, tmp_path, monkeypatch, fault
):
    """Interrupt each side of the Git change and refuse rollback over another edit or process."""
    folder = tmp_path / "work/release"
    new, version = update.release(folder, clone.old)
    root = clone.root
    for target in (root / "frontend/dist", root / ".venv", folder / "frontend/dist"):
        target.mkdir()
        (target / "marker").write_text("new" if folder in target.parents else "old")
    original = update.tool
    launches = []
    module = root / "backend/chai/__init__.py"

    def imported_version():
        """Import in a fresh process with the same timestamp for both equal-sized versions."""
        os.utime(module, (1000000000, 1000000000))
        return subprocess.check_output(
            [sys.executable, "-c", "import chai; print(chai.__version__)"],
            cwd=root / "backend",
            env={"HOME": str(tmp_path)},
            text=True,
            timeout=5,
        ).strip()

    def launch(*args, **kwargs):
        """Check the version a restart would import before reporting recovery."""
        if fault == "bytecode":
            assert imported_version() == "0.1.0"
        launches.append(args)

    def step(*args, **kwargs):
        """Fail the merge, remove the build, or change the checkout during sync."""
        if args[:2] == ("git", "merge") and fault == "late":
            original(*args, **kwargs)
            raise Failure("timeout")
        if args[:2] == ("git", "reset") and fault == "late":
            assert not (root / ".venv").exists()
            assert not (root / "frontend/dist").exists()
        if args[:2] == ("git", "merge") and fault == "merge":
            raise Failure("merge")
        if args[0] == "uv":
            if fault == "bytecode":
                assert imported_version() == "0.1.1"
                outside = tmp_path / "outside/__pycache__"
                outside.mkdir(parents=True)
                (module.parent / "linked").symlink_to(outside.parent)
                (module.parent / "nested").mkdir()
                (module.parent / "nested/__pycache__").symlink_to(outside)
                raise Failure("sync")
            if fault == "edited":
                (root / "pyproject.toml").write_text("mine")
                raise Failure("sync")
            (root / ".venv").mkdir()
            return ""
        return original(*args, **kwargs)

    def slow(*args):
        """Model a candidate that still owns its workspace."""
        raise Failure("slow")

    if fault == "dashboard":
        (folder / "frontend/dist").rename(folder / "missing")
    monkeypatch.setattr(update, "tool", step)
    monkeypatch.setattr(update.start, "launch", launch)
    monkeypatch.setattr(update.start, "spawn", lambda *_, **kw: SimpleNamespace(poll=lambda: None))
    monkeypatch.setattr(update.start, "wait_for_start", slow)
    database = tmp_path / "database"
    database.write_text("unchanged")
    with pytest.raises(Failure) as failure:
        update.switch(None, None, database, folder, clone.old, new, version, root, {})
    if fault in ("edited", "alive"):
        assert not launches and git(root, "rev-parse", "HEAD") == new
        if fault == "edited":
            assert (root / "pyproject.toml").read_text() == "mine"
    else:
        assert len(launches) == 1 and git(root, "rev-parse", "HEAD") == clone.old, str(
            failure.value
        )
        if fault == "bytecode":
            assert (module.parent / "nested/__pycache__").is_dir()
        assert (root / "frontend/dist/marker").read_text() == "old"
        assert (root / ".venv/marker").read_text() == "old"


@pytest.mark.parametrize("fault", ["", "sync"])
def test_restart_keeps_the_services_backup_policy(installed, tmp_path, owned_database, fault):
    """Neither a new server nor a rollback may rotate previously retained copies."""
    cli, env = installed
    del env["CHAI_BACKUP_KEEP"]
    backups = tmp_path / "backups"
    backups.mkdir()
    copies = [backups / f"chai-2026010{i}T000000Z.sqlite" for i in range(1, 6)]
    for copy in copies:
        shutil.copyfile(owned_database, copy)
    output = cli(
        "update",
        FAULT=fault,
        expected=1 if fault else 0,
        CHAI_PASSWORD="shell-secret",
        CHAI_TRUSTED_PROXIES="invalid",
    )
    assert "shell-secret" not in output
    assert set(backups.iterdir()) == set(copies)
    [path] = Path(env["CHAI_HOME"]).glob("*.sock")
    settings = json.loads(update.request(path, "update-check"))[-1]
    assert settings["CHAI_BACKUP_KEEP"] == "0" and "CHAI_PASSWORD" not in settings


def test_a_squash_setting_cannot_leave_the_release_staged(clone, installed):
    """A successful update is an actual fast-forward even with a branch preference."""
    cli, _ = installed
    git(clone.root, "config", "branch.stable.mergeOptions", "--squash")
    cli("update")
    assert update.checkout() == clone.new


def test_a_hook_edit_keeps_the_previous_dashboard_and_packages(clone, installed):
    """Keep the editor's changes even if the merge command itself reported success."""
    cli, _ = installed
    script(clone.root / ".git/hooks/post-merge", 'open("pyproject.toml", "w").write("mine")')
    output = cli("update", expected=1)
    assert "changes" in output
    assert (clone.root / "pyproject.toml").read_text() == "mine"
    assert (clone.root / "frontend/dist/index.html").read_text() == "old"
    assert (clone.root / ".venv/version").read_text() == "old"


def test_an_ordinary_start_cannot_enter_the_switch(clone, installed):
    """The same checkout must be locked before an ordinary start can build or bind."""
    cli, _ = installed
    cli("stop")
    lock = os.open(clone.root / ".git", os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        assert "other start" in cli("update", expected=1)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert "update" in cli("start", "--no-browser", expected=1)
    finally:
        os.close(lock)


@pytest.mark.skipif(not UV, reason="needs uv on PATH")
def test_uv_sync_before_a_refused_start_cannot_change_the_rollback(clone, installed, tmp_path):
    """Run real uv between the fast-forward and a failed sync, then serve the old page."""
    cli, env = installed
    cli("stop")
    env.update(UV_OFFLINE="1", UV_PYTHON=str(Path(sys.executable).resolve()))
    # Some versions of uv write the path of the wheel relative to the lockfile.
    beside = tmp_path / "beside the clone"
    beside.mkdir()

    def release(version, api, parent):
        """Only the matching local wheel can import this version of chai."""
        wheel = tmp_path / f"part-{version}-py3-none-any.whl"
        info = f"part-{version}.dist-info"
        with ZipFile(wheel, "w") as archive:
            archive.writestr("part.py", f"{api} = True\n")
            archive.writestr(
                f"{info}/METADATA", f"Metadata-Version: 2.1\nName: part\nVersion: {version}\n"
            )
            archive.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n")
            archive.writestr(
                f"{info}/entry_points.txt", "[console_scripts]\nchai = chai.cli:main\n"
            )
            archive.writestr(
                f"{info}/RECORD", "".join(f"{name},,\n" for name in archive.namelist())
            )
        project = (
            f'[project]\nname = "example"\nversion = "{version}"\nrequires-python = ">=3.14"\n'
            f'dependencies = ["part @ {wheel.as_uri()}"]\n'
        )
        (beside / "pyproject.toml").write_text(project)
        subprocess.run([UV, "lock"], cwd=beside, env=env, check=True, timeout=15)
        return publish(
            clone.source,
            version,
            {
                "pyproject.toml": project,
                "uv.lock": (beside / "uv.lock").read_text(),
                "backend/chai/__init__.py": f'from part import {api}\n__version__ = "{version}"\n',
                "frontend/index.html": api,
            },
            parent,
        )

    old = release("0.1.2", "old_api", clone.new)
    release("0.1.3", "revised_api", old)
    git(clone.root, "fetch", str(clone.source), "stable")
    git(clone.root, "merge", "--ff-only", old)
    start = [UV, "run", "chai", "start", "--no-browser"]
    subprocess.run(
        [*start, "--database", env["DATABASE"]], cwd=clone.root, env=env, check=True, timeout=45
    )
    script(
        clone.root / ".git/hooks/post-merge",
        f"""
import subprocess
with open(".git/other-start", "w") as log:
    subprocess.run({start!r}, stdout=log, stderr=log, timeout=20, check=False)
""",
    )
    output = cli("update", FAULT="sync", expected=1)
    other = (clone.root / ".git/other-start").read_text()
    assert "Wait for the update" in other, other
    assert update.checkout() == old
    assert "previous chai is running again" in output, output
    subprocess.run(
        [UV, "sync", "--locked", "--check"], cwd=clone.root, env=env, check=True, timeout=15
    )
    with httpx.Client(base_url=env["CHAI_URL"], trust_env=False, timeout=3) as client:
        assert client.get("/health").json()["version"] == "0.1.2"
        assert client.get("/").text == "old_api"


@pytest.mark.parametrize("rule", ["", "*.log\n!memo.log"])
def test_an_ignored_note_must_stay_ignored_after_the_update(clone, installed, tmp_path, rule):
    """Do not stop if an ignored path would prevent a clean rollback."""
    cli, env = installed
    [path] = Path(env["CHAI_HOME"]).glob("*.sock")
    since = update.request(path, "status")
    note = clone.root / "memo.log"
    note.write_text("mine")
    publish(
        clone.source,
        "0.1.2",
        {
            ".gitignore": (clone.root / ".gitignore").read_text().replace("*.log", rule),
            "pyproject.toml": '[project]\nversion = "0.1.2"\n',
        },
        clone.new,
    )
    assert "changes" in cli("update", expected=1)
    assert update.request(path, "status") == since
    assert note.read_text() == "mine" and not list(tmp_path.glob("*.pre-update-*.sqlite"))


def test_the_fallback_survives_a_failed_reset(clone, installed):
    """Check after the command has left its temporary directory context."""
    cli, env = installed
    output = cli("update", FAULT="reset", expected=1)
    [saved] = (clone.root / ".git").glob("*/.venv/version")
    assert saved.read_text() == "old"
    assert (saved.parents[1] / "dist/index.html").read_text() == "old"
    assert str(saved.parents[1]) in output
    assert f"uv run chai start --database '{env['DATABASE']}'" in output


def test_the_running_version_mismatch_is_not_a_slow_start(clone, installed):
    """A responsive server cannot fix a wrong version by waiting."""
    cli, _ = installed
    publish(clone.source, "0.1.2", {"pyproject.toml": '[project]\nversion = "0.1.2"\n'}, clone.new)
    output = cli("update", expected=1)
    assert "version differs" in output and "Give it time" not in output


def test_a_lost_stop_confirmation_names_the_right_workspace(
    clone, installed, tmp_path, monkeypatch
):
    """Lose only the reply, after a real stop."""
    _, env = installed
    [path] = Path(env["CHAI_HOME"]).glob("*.sock")
    command = update.start.command

    def lose_reply(path, action, **kwargs):
        """Simulate EOF after closing the workspace."""
        answer = command(path, action, **kwargs)
        if action.startswith("update-stop "):
            assert answer == "stopped"
            raise TimeoutError
        return answer

    monkeypatch.setattr(update.start, "command", lose_reply)
    monkeypatch.setattr(update, "prepare", update.release)
    with update.Client(url=env["CHAI_URL"]) as client, pytest.raises(Failure) as failure:
        update.update(client, path, tmp_path / "release")
    assert "did not confirm the stop" in str(failure.value)
    assert f"uv run chai start --database '{env['DATABASE']}'" in str(failure.value)


def test_requests_during_an_update_do_not_report_a_restore(client, app):
    """Tell the page why the workspace is closed."""
    app.state.workspace.maintenance = "update"
    response = client.get("/api/v1/auth/session")
    assert response.status_code == 503 and "updating" in response.text.lower()
    assert "restor" not in response.text.lower()


def test_package_tools_use_the_named_clone(installed, tmp_path):
    """Ignore another project or prefix from the invoking terminal."""
    cli, _ = installed
    cli(
        "update",
        UV_PROJECT=str(tmp_path),
        UV_WORKING_DIR=str(tmp_path),
        npm_config_prefix=str(tmp_path),
        npm_config_global="true",
    )


@pytest.mark.parametrize("offer,fault", [("0.1.1", ""), ("0.1.1", "sync"), ("0.1.2", "")])
def test_local_owner_can_follow_a_detached_update_across_the_stop(
    clone, installed, tmp_path, offline_python, offer, fault
):
    """Use a real signed session, the normal command and a local-only publisher."""
    cli, env = installed
    cli("stop")
    with (Path(offline_python) / "sitecustomize.py").open("a") as setup:
        setup.write(f"from chai.cli import update\nupdate.REPOSITORY = {str(clone.source)!r}\n")
    with closing(sqlite3.connect(env["DATABASE"])) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO settings(key,data,version,updated_at) VALUES('update_check',?,1,?)",
            (json.dumps({"latest": offer}), now()),
        )
    cli("start", "--no-browser", "--database", env["DATABASE"], FAULT=fault)
    url = env["CHAI_URL"]
    endpoint = "/api/v1/updates"
    with httpx.Client(base_url=url, timeout=3, trust_env=False, headers={"Origin": url}) as browser:
        session = browser.post("/api/v1/auth/login", json={"password": "synthetic-password"}).json()
        browser.headers["X-CSRF-Token"] = session["csrf_token"]

        def status():
            """Read a fresh answer with the original cookie."""
            response = browser.get(endpoint)
            assert response.status_code == 200, response.text
            return response.json()

        assert status()["installation"] == "ready"
        note = clone.root / "my-change"
        note.touch()
        assert "installation" not in status()
        note.unlink()
        for version in ("0.1.0", offer, offer):
            answer = browser.post(endpoint + "/now", json={"version": version})
            if version == "0.1.0":
                assert answer.status_code == 409
            else:
                assert answer.status_code == 200, answer.text
                assert answer.json()["installation"] == "preparing"
        # Wait on the command itself. A stream of requests can prevent a safe stop.
        deadline = time.monotonic() + 35
        with next(Path(env["CHAI_HOME"]).glob("*.update")).open("rb") as progress:
            while time.monotonic() < deadline:
                try:
                    fcntl.flock(progress, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    time.sleep(0.1)
            assert progress.read() == (b"R" if offer == "0.1.1" else b"P") + offer.encode()
        log = next(Path(env["CHAI_HOME"]).glob("*.update.log")).read_text()
        assert time.monotonic() < deadline, log
        assert "Getting the release from GitHub" in log
        assert ("Saving a backup." in log) == (offer == "0.1.1")
        assert ("Restarting chai." in log) == (offer == "0.1.1")
        success = not fault and offer == "0.1.1"
        assert status()["running"] == ("0.1.1" if success else "0.1.0"), log
        assert browser.get("/").text == ("new" if success else "old")
        assert len(list(tmp_path.glob("*.pre-update-*.sqlite"))) == int(offer == "0.1.1")
        if not success:
            assert status()["installation"] == "failed"
            assert ("previous chai" if fault else "version changed") in log, log
