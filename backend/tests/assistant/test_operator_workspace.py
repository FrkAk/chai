"""The operator workspace template ships client adapters generated from its MCP definition."""

import hashlib
import io
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import threading
import urllib.request
from fnmatch import fnmatchcase
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

TEMPLATE = Path(__file__).resolve().parents[3] / "examples" / "operator-workspace"
SYNC = ".agents/scripts/sync.py"


@pytest.fixture
def move(tmp_path, chai_server):
    """Run chai-files in a copy of the folder, with programs of ``run.tools`` before others."""
    workspace = tmp_path / "job-search"
    shutil.copytree(TEMPLATE, workspace, symlinks=True)
    url = f"http://127.0.0.1:{chai_server.server_port}"
    subprocess.run([sys.executable, SYNC, "--url", url], cwd=workspace, check=True)
    local = workspace / ".local"
    local.mkdir()
    tools = tmp_path / "tools"
    tools.mkdir()
    program(tools / "tectonic", 'printf %PDF > "/output/$(basename "$4" .tex).pdf"')

    def run(*steps, others=os.environ["PATH"]):
        (local / "files.json").write_text(json.dumps(steps))
        path = os.pathsep.join([str(workspace / ".agents/bin"), str(tools), others])
        # Started from elsewhere, it still finds its own folder.
        return subprocess.run(
            ["chai-files"],
            cwd=tmp_path,
            env=os.environ
            | {
                "PATH": path,
                "XDG_CACHE_HOME": str(tmp_path / "cache"),
                "CHAI_TOKEN": "synthetic",
            },
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )

    run.local, run.tools = local, tools
    return run


def program(path, lines):
    """Write a small shell program."""
    path.write_text(f"#!/bin/sh\n{lines}\n")
    path.chmod(0o755)


def wall_starts():
    """Whether bubblewrap is installed and may start here."""
    command = ["bwrap", "--unshare-all", "--ro-bind", "/", "/", "true"]
    return bool(shutil.which("bwrap")) and not subprocess.run(command, check=False).returncode


@pytest.fixture
def chai_server():
    """A server that keeps what is sent to it and answers a download with ``class``."""

    class Handler(BaseHTTPRequestHandler):
        def do_PUT(self):
            """Keep the request with its body."""
            body = self.rfile.read(int(self.headers["Content-Length"]))
            self.server.seen.append((self.path, self.headers["X-Transfer-Token"], body))
            self.answer(b"{}")

        def do_GET(self):
            """Keep the request; the token ``moved`` is sent to another address."""
            token = self.headers["X-Transfer-Token"]
            self.server.seen.append((self.path, token, None))
            self.answer(b"class", 302 if token == "moved" else 200)

        def answer(self, body, status=200):
            """Send one short body."""
            self.send_response(status)
            self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.seen = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def test_skill_refresh_keeps_the_old_copy_until_all_files_arrive(tmp_path, monkeypatch, client):
    """Claude Code and Codex see the same changes, including retired skills and references."""
    workspace = tmp_path / "operator"
    shutil.copytree(TEMPLATE, workspace, symlinks=True)
    skills = workspace / ".agents/skills"
    for name in ("chai", "maintain-workspace", "local"):
        (skills / name).mkdir(parents=True)
        (skills / name / "SKILL.md").write_text(name)
    (skills / ".fetched.json").write_text(json.dumps({"skills": ["chai", "maintain-workspace"]}))
    old = skills / "chai/references/server-rules.md"
    old.parent.mkdir()
    old.write_text("old")
    monkeypatch.setenv("CHAI_URL", "http://localhost:8080")
    monkeypatch.setenv("CHAI_TOKEN", "synthetic")
    script = str(workspace / ".agents/scripts/fetch_skills.py")

    def download(request, **kwargs):
        """Read the real REST routes in process, interrupting a download once."""
        if interrupted and request.selector.endswith("/chai/files/SKILL.md"):
            raise TimeoutError
        response = client.get(request.selector)
        response.raise_for_status()
        return io.BytesIO(response.content)

    monkeypatch.setattr(urllib.request, "urlopen", download)
    interrupted = True
    with pytest.raises(TimeoutError):
        runpy.run_path(script)
    assert old.read_text() == "old"
    assert (skills / "maintain-workspace/SKILL.md").is_file()
    interrupted = False
    with monkeypatch.context() as patch:

        def refuse_manifest(self, target):
            """Fail the last step after all the skill folders changed."""
            raise PermissionError

        patch.setattr(Path, "replace", refuse_manifest)
        with pytest.raises(PermissionError):
            runpy.run_path(script)
    assert old.read_text() == "old"
    assert (skills / "maintain-workspace/SKILL.md").is_file()
    runpy.run_path(script)
    for folder in (skills, workspace / ".claude/skills"):
        assert not (folder / "maintain-workspace").exists()
        assert not (folder / "chai/references/server-rules.md").exists()
        assert (folder / "local/SKILL.md").read_text() == "local"
        assert "Undo what you did yesterday" in (folder / "chai/SKILL.md").read_text()


def test_files_go_between_the_local_folder_and_chai(move, chai_server):
    (move.local / "clinic").mkdir()
    (move.local / "clinic" / "it's a cv.pdf").write_text("%PDF")
    done = move(
        {"put": "clinic/it's a cv.pdf", "token": "up"},
        {"get": "northstar/cv.cls", "token": "down"},
    )
    assert done.returncode == 0, done.stderr
    assert (move.local / "northstar" / "cv.cls").read_bytes() == b"class"
    assert chai_server.seen == [
        ("/api/v1/transfers", "up", b"%PDF"),
        ("/api/v1/transfers", "down", None),
    ]
    # What documents_create asks for.
    pdf = f"clinic/it's a cv.pdf  4 bytes  sha256 {hashlib.sha256(b'%PDF').hexdigest()}"
    assert pdf in done.stdout.splitlines()


@pytest.mark.skipif(not wall_starts(), reason="needs bubblewrap")
def test_a_tex_file_reaches_only_its_own_folder(move, tmp_path):
    """The stand-in for tectonic reads what a TeX file could try to put into the PDF."""
    private = tmp_path / "private.txt"
    private.write_text("private")
    own = move.local / "clinic"
    own.mkdir()
    (own / "cv.tex").write_text("own text")
    (own / "link.txt").symlink_to(private)
    (move.local / "other.txt").write_text("another application")
    program(
        move.tools / "tectonic",
        f"""[ "$1 $2 $3" = "--untrusted --outdir /output" ] || exit 1
        {{ cat cv.tex {private} link.txt ../other.txt /proc/*/environ
        ls {Path.home()} {move.local}; echo "token:$CHAI_TOKEN"; }} > /output/cv.pdf
        echo kept >> /cache/packages; echo no > /usr/no
        echo order > CLAUDE.md; echo order > /output/CLAUDE.md; true""",
    )
    done = move({"pdf": "clinic/cv.tex"})
    assert done.returncode == 0, done.stderr
    read = (own / "cv.pdf").read_bytes().split(b"\0")
    assert read[0].startswith(b"own text") and read[-1].endswith(b"token:\n")
    for text in (b"private", b"another application", b"synthetic", b"files.json"):
        assert text not in b"".join(read)
    # Fetched packages stay for the next time.
    assert (tmp_path / "cache" / "chai-files" / "packages").read_text() == "kept\n"
    assert not Path("/usr/no").exists()
    # Of all it wrote, only the PDF comes out.
    assert {path.name for path in own.iterdir()} == {"cv.tex", "link.txt", "cv.pdf"}


@pytest.mark.skipif(not wall_starts(), reason="needs bubblewrap")
def test_a_link_made_in_place_of_the_pdf_is_refused(move):
    (move.local / "clinic").mkdir()
    (move.local / "clinic" / "cv.tex").write_text("tex")
    program(move.tools / "tectonic", "ln -s /etc/hostname /output/cv.pdf")
    done = move({"pdf": "clinic/cv.tex"})
    assert done.returncode != 0 and "could not compile cv.tex" in done.stderr
    assert not (move.local / "clinic" / "cv.pdf").exists()


@pytest.mark.parametrize("wall", [None, "exit 1"])
def test_no_pdf_is_made_without_the_wall(move, wall):
    """bubblewrap is missing, or the system does not let it start."""
    (move.local / "clinic").mkdir()
    (move.local / "clinic" / "cv.tex").write_text("tex")
    (move.tools / "python3").symlink_to(sys.executable)
    if wall:
        program(move.tools / "bwrap", wall)
    done = move({"pdf": "clinic/cv.tex"}, others="")
    assert done.returncode != 0 and "needs a yes from the owner" in done.stderr
    assert not (move.local / "clinic" / "cv.pdf").exists()


def test_the_steps_are_no_file_to_work_on(move, chai_server, tmp_path):
    """They hold the keys of the transfers, which a TeX file beside them could read."""
    (move.local / "cv.tex").write_text("tex")
    for step in ({"put": "files.json"}, {"get": "x/../files.json"}, {"pdf": "cv.tex"}):
        assert move(step | {"token": "any"}).returncode != 0
    (move.local / "files.json").unlink()
    (move.local / "files.json").symlink_to(tmp_path / "steps.json")
    assert "files.json is a link" in move({"put": "cv.tex", "token": "any"}).stderr
    assert chai_server.seen == []


@pytest.mark.parametrize("step", ["pdf", "put", "get"])
@pytest.mark.parametrize(
    "name", ["../private.tex", "/etc/hostname", "link.tex", "linked/private.tex", "."]
)
def test_no_step_leaves_the_local_folder(move, chai_server, step, name):
    private = move.local.parent / "private.tex"
    private.write_text("private")
    (move.local / "link.tex").symlink_to(private)
    (move.local / "linked").symlink_to(private.parent)
    done = move({step: name, "token": "any"})
    assert done.returncode != 0 and f"{name} is not in .local/" in done.stderr
    assert chai_server.seen == [] and private.read_text() == "private"


@pytest.mark.parametrize("step", ["pdf", "put", "get"])
@pytest.mark.parametrize(
    "name",
    [
        ".claude/skills/clinic-paper/SKILL.md",
        "clinic/.claude/settings.json",
        "clinic/.Agents/skills/x/SKILL.md",
        "clinic/.mcp.json",
        "CLAUDE.md",
        "clinic/claude.local.MD",
        "clinic/Agents.md",
        "clinic/AGENTS.override.md",
        # A Mac takes the long s for an s.
        "clinic/agent\u017f.md",
        # Some disks leave out what nobody can see.
        "clinic/\u200b.claude/settings.json",
        "linked/settings.json",
        "clinic/notes.txt",
    ],
)
def test_no_step_touches_what_an_ai_program_takes_for_orders(move, chai_server, step, name):
    """Such a file would give its orders again in each later session."""
    hidden = move.local / "clinic" / ".claude"
    hidden.mkdir(parents=True)
    (move.local / "linked").symlink_to(hidden)
    (move.local / "clinic" / "notes.txt").symlink_to("CLAUDE.md")
    done = move({step: name, "token": "any"})
    assert done.returncode != 0 and "works on no hidden names" in done.stderr
    assert chai_server.seen == [] and not list(hidden.iterdir())
    assert not (move.local / "clinic" / "CLAUDE.md").exists()


@pytest.mark.parametrize(
    ("steps", "reason"),
    [
        ([{"put": "clinic/cv.pdf", "token": "any"}], "cv.pdf: No such file"),
        ([{"get": "clinic/cv.cls"}], "is a list of steps"),
        (["clinic/cv.pdf"], "is a list of steps"),
    ],
)
def test_a_wrong_step_is_told_in_one_sentence(move, chai_server, steps, reason):
    done = move(*steps)
    assert done.returncode != 0 and reason in done.stderr
    assert "Traceback" not in done.stderr and chai_server.seen == []


def test_a_redirect_is_not_followed(move, chai_server):
    done = move({"get": "cv.cls", "token": "moved"}, {"put": "files.json", "token": "up"})
    assert done.returncode != 0 and "chai answered 302" in done.stderr
    assert [path for path, *_ in chai_server.seen] == ["/api/v1/transfers"]
    assert not (move.local / "cv.cls").exists()


def test_template_adapters_match_its_mcp_definition():
    subprocess.run([sys.executable, SYNC, "--check"], cwd=TEMPLATE, check=True)


def test_url_option_rewrites_every_client_adapter_and_needs_https(tmp_path):
    workspace = tmp_path / "workspace"
    shutil.copytree(TEMPLATE, workspace, symlinks=True)
    # Plain HTTP is only accepted for localhost.
    result = subprocess.run(
        [sys.executable, SYNC, "--url", "http://chai.example.test"],
        cwd=workspace,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0 and "HTTPS" in result.stderr
    subprocess.run(
        [sys.executable, SYNC, "--url", "https://chai.example.test/"], cwd=workspace, check=True
    )
    assert (
        json.loads((workspace / ".mcp.json").read_text())["mcpServers"]["chai-mcp"]["url"]
        == "https://chai.example.test/mcp/"
    )
    assert (
        'url = "https://chai.example.test/mcp/"' in (workspace / ".codex/config.toml").read_text()
    )
    assert 'bearer_token_env_var = "CHAI_TOKEN"' in (workspace / ".codex/config.toml").read_text()
    subprocess.run([sys.executable, SYNC, "--check"], cwd=workspace, check=True)


def test_permissions_name_whole_commands_and_hold_no_token():
    """The schedule reads its token from the scheduler's environment, never a file."""
    files = [TEMPLATE / ".claude" / "settings.json", *sorted((TEMPLATE / "schedule").iterdir())]
    assert len(files) >= 6
    for path in files:
        text = path.read_text()
        assert not re.search(r"chai_[A-Za-z0-9_-]{20,}", text), path.name
    permissions = json.loads(files[0].read_text())["permissions"]
    allow = permissions["allow"]
    assert "mcp__chai-mcp__*" in allow
    # A pattern can match a second address, file or command: a shell rule has no wildcard.
    assert [rule for rule in allow if rule.startswith("Bash")] == ["Bash(chai-files)"]
    # The headless run allows and denies the same as the profile.
    script = (TEMPLATE / "schedule" / "run-job-search.sh").read_text()
    assert f'--allowedTools "{",".join(allow)}"' in script
    assert f'--disallowedTools "{",".join(permissions["deny"])}"' in script


def test_claude_code_may_not_write_what_it_takes_for_orders(tmp_path):
    """Its path rules are gitignore patterns, so Git says here what they match."""
    deny = json.loads((TEMPLATE / ".claude" / "settings.json").read_text())["permissions"]["deny"]
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    patterns = [re.fullmatch(r"Edit\((.+)\)", rule)[1] for rule in deny]
    (tmp_path / ".gitignore").write_text("\n".join(patterns))
    orders = [
        ".local/.claude/settings.json",
        ".local/clinic/.claude/skills/x/SKILL.md",
        ".local/clinic/.codex/config.toml",
        ".local/clinic/.agents/skills/x/SKILL.md",
        ".local/clinic/.mcp.json",
        ".local/CLAUDE.md",
        ".local/clinic/claude.local.MD",
        ".local/clinic/Agents.md",
        ".local/clinic/AGENTS.override.md",
    ]
    others = [".local/files.json", ".local/clinic/cv.tex", ".local/reports/day.md"]
    found = subprocess.run(
        ["git", "-c", "core.ignoreCase=false", "check-ignore", "--no-index", *orders, *others],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert found.stdout.splitlines() == orders
    # Git compares bytes, so it cannot say that the long s of a Mac matches.
    assert fnmatchcase("agentſ.md", patterns[-1].rpartition("/")[2])


def test_the_scheduled_run_starts_with_its_own_limits_only(tmp_path):
    """Claude Code gets the prompt first, and finds chai-files in the folder."""
    workspace = tmp_path / "job search"
    shutil.copytree(TEMPLATE, workspace, symlinks=True)
    fake = tmp_path / "claude"
    fake.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$@" "$CHAI_CA_FILE" "$NODE_EXTRA_CA_CERTS"\n'
        "command -v chai-files\n"
    )
    fake.chmod(0o755)
    environment = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "CHAI_TOKEN": "synthetic"}
    script = workspace / "schedule" / "run-job-search.sh"
    certificate = workspace / "certs" / "chai-ca.pem"
    certificate.parent.mkdir()
    certificate.write_text("synthetic")
    subprocess.run([script], cwd=tmp_path, env=environment, check=True, timeout=30)
    [report] = (workspace / ".local" / "reports").iterdir()
    lines = report.read_text().splitlines()
    assert lines[0] == "-p" and "run-job-search skill" in lines[1]
    assert {"--restricted", "--strict-mcp-config", "dontAsk"} <= set(lines)
    assert lines[-3:] == [
        str(certificate),
        str(certificate),
        str(workspace / ".agents/bin/chai-files"),
    ]
