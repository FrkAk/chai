"""Status checks for local AI programs. The service never imports the model runner."""

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from threading import Lock

from .. import __version__
from ..actors import require_owner
from ..common import encode, unique_keys
from ..errors import DomainError
from ..home import chai_home
from ..jobs.judging import account_digest, login_version, matches_login
from ..models import Harness
from .process import execute

NAMES = {"claude": "Claude Code", "codex": "Codex"}
INSTALL = {
    "claude": "https://code.claude.com/docs/en/setup",
    "codex": "https://learn.chatgpt.com/docs/codex/cli",
}
SIGN_IN = {"claude": "claude auth login", "codex": "codex login"}
HOME_VARIABLES = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}
KEYRING = 'cli_auth_credentials_store="keyring"'
# No start of Codex's own server reports how it is used.
CODEX_UNTRACKED = (
    "analytics.enabled=false",
    'otel.exporter="none"',
    'otel.trace_exporter="none"',
    'otel.metrics_exporter="none"',
    "otel.log_user_prompt=false",
    "otel.log_agent_responses=false",
    "otel.log_sse_deltas=false",
)


def install_hint(name: Harness) -> str:
    """Where to install the CLI or find an installation managed by a shell."""
    return (
        f"If it is installed, start chai from a terminal where `{name}` works. "
        f"Otherwise, install it from {INSTALL[name]}."
    )


def unknown_option(text: str) -> bool:
    """Recognize CLI argument errors without exposing the diagnostic."""
    return bool(
        re.search(
            r"(?:unknown|unexpected|unrecognized|invalid) (?:option|flag|configuration field)"
            r"|(?:unknown|unexpected|unrecognized) argument",
            text,
            re.IGNORECASE,
        )
    )


def update_hint(name: Harness) -> str:
    """What to do when a required flag is unavailable."""
    return f"Update {NAMES[name]} and try again."


def search_path(name: Harness) -> str:
    """The same path for discovery and the launcher's interpreter, without a shell."""
    user = Path.home()
    folders = [
        os.environ.get("PATH") or os.defpath,
        str(user / ".local/bin"),
        *([str(user / ".claude/local")] if name == "claude" else []),
        str(user / ".npm-global/bin"),
        str(user / ".npm/bin"),
        str(user / "npm/bin"),
        str(user / ".local/share/mise/shims"),
        str(user / ".volta/bin"),
        str(user / ".bun/bin"),
        str(user / ".linuxbrew/bin"),
        "/home/linuxbrew/.linuxbrew/bin",
        "/opt/homebrew/bin",
        "/usr/local/bin",
    ]
    return os.pathsep.join(folders)


def find_cli(name: Harness) -> str | None:
    """Find a CLI on PATH or in a fixed install location."""
    path = shutil.which(name, path=search_path(name))
    return os.path.abspath(path) if path else None


def environment(harness: Harness, *, answer=False) -> dict[str, str]:
    """Keep proxy URLs in the environment alone, across both starts of a text answer."""
    variables = {
        "HOME": str(Path.home()),
        "PATH": search_path(harness),
        "LANG": "C.UTF-8",
        "TERM": "dumb",
    }
    if answer:
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
            for name in (key, key.lower()):
                if name in os.environ:
                    variables[name] = os.environ[name]
    folder = HOME_VARIABLES[harness]
    if value := os.environ.get(folder):
        # Claude Code uses this directory to identify the Keychain entry.
        variables[folder] = (
            value if os.path.isabs(value) else os.path.abspath(os.path.expanduser(value))
        )
    if harness == "claude":
        variables |= {
            "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
            "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
            "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
        }
    elif sys.platform == "linux":
        # A desktop keyring uses the user's session bus.
        for key in ("DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR"):
            if key in os.environ:
                variables[key] = os.environ[key]
    return variables


def codex_folder() -> Path:
    """The Codex folder selected by the owner or the CLI default."""
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()


def codex_store() -> str:
    """Select the existing login store without opening it. Auto can move it on refresh."""
    try:
        (codex_folder() / "auth.json").lstat()
    except FileNotFoundError:
        return KEYRING
    return 'cli_auth_credentials_store="file"'


def _global_instructions():
    """Check only the sizes of the two files Codex considers, never their contents."""
    folder = codex_folder()
    for name in ("AGENTS.override.md", "AGENTS.md"):
        try:
            if (folder / name).stat().st_size:
                return True
        except FileNotFoundError:
            continue
    return False


def _login(name, code, stdout, stderr):
    """Recognize a subscription without forwarding diagnostics or key hints."""
    if name == "claude":
        try:
            status = json.loads(stdout)
        except json.JSONDecodeError:
            status = {}
        if not isinstance(status, dict):
            status = {}
        method = status.get("authMethod")
        signed_out = status.get("loggedIn") is False or method == "none"
        account = status.get("email") or status.get("account")
        plan = status.get("subscriptionType")
    else:
        text = (stderr + "\n" + stdout).casefold()
        signed_out = "not logged in" in text
        methods = {
            "Logged in using ChatGPT": "chatgpt",
            "Logged in using an API key": "api_key",
            "Logged in using access token": "access_token",
            "Logged in using personal access token": "personal_access_token",
            "Logged in using Amazon Bedrock API key": "bedrock_api_key",
            "Logged in using Amazon Bedrock AWS access keys": "bedrock_aws",
            "Logged in using workload identity": "workload_identity",
        }
        found = [method for phrase, method in methods.items() if phrase.casefold() in text]
        method = found[0] if len(found) == 1 else None
        if "api key configured" in text:
            method = "api_key"
        account = plan = None  # it names neither here, see ``_codex_account``
    if code and unknown_option(stderr + "\n" + stdout):
        return {"state": "update_required"}
    if signed_out and code in (0, 1):
        return {"state": "signed_out"}
    if code:
        return {"state": "failed"}
    if not isinstance(method, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,48}", method):
        method = "unknown"
    expected = "claude.ai" if name == "claude" else "chatgpt"
    return {
        "state": "signed_in" if method == expected else "unsupported_login",
        "auth_method": method,
        "account": account if isinstance(account, str) else None,
        "plan": plan if isinstance(plan, str) else None,
    }


def ask_codex(executable, store, folder, seconds, method, **params):
    """The answer of Codex's own server and whether Codex is too old for it, without a model turn.

    The answer is None if there was none in time.
    """
    answer = None
    initialized = old = False

    def reply(line):
        """Ignore notifications and send the request only after initialization."""
        nonlocal answer, initialized, old
        try:
            message = json.loads(line.decode(), object_pairs_hook=unique_keys)
        except ValueError, RecursionError:
            return None
        if not isinstance(message, dict):
            return None
        if not initialized:
            if message.get("id") != "init":
                return None
            if not isinstance(message.get("result"), dict):
                return ""
            initialized = True
            request = {"id": "ask", "method": method} | ({"params": params} if params else {})
            return '{"method":"initialized"}\n' + encode(request) + "\n"
        if message.get("id") != "ask":
            return None
        if "error" in message:
            error = message["error"]
            old = error["code"] == -32601 or (
                error["code"] == -32600 and "unknown variant" in error["message"]
            )
        else:
            answer = message["result"]
        return ""

    first = {
        "id": "init",
        "method": "initialize",
        "params": {
            "clientInfo": {"name": "chai", "version": __version__},
            "capabilities": {"experimentalApi": True},
        },
    }
    settings = ("plugins._default.enabled=false", *CODEX_UNTRACKED, store)
    result = execute(
        [
            executable,
            "app-server",
            "--disable",
            "plugins",
            *(arg for setting in settings for arg in ("-c", setting)),
        ],
        environment("codex"),
        folder,
        encode(first) + "\n",
        seconds,
        limit=65536,
        reply=reply,
    )
    # The answer can be complete even when the program exits with an error.
    return answer, old or bool(result and result[0] and unknown_option(result[2]))


def codex_workspace(answer):
    """The digest of the workspace in an answer to ``account/read``, never the ID itself."""
    workspace = (answer.get("workspaceRouting") or {}).get("chatgptAccountId")
    if not isinstance(workspace, str) or not workspace.strip():
        return None
    return account_digest("codex-workspace", workspace)


def _codex_account(executable, store, folder, seconds):
    """The address of the ChatGPT account, "" if Codex shows none, and the workspace.

    None if Codex did not answer.
    """
    try:
        answer, old = ask_codex(
            executable, store, folder, seconds, "account/read", refreshToken=False
        )
        if answer is None and old:
            return "", None
        email = (answer["account"] or {}).get("email")
        workspace = codex_workspace(answer)
    except OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError:
        return None
    return (email, workspace) if isinstance(email, str) and email.strip() else ("", workspace)


def _empty(state):
    """The public shape for a check without account data."""
    return {
        "version": None,
        "state": state,
        "auth_method": None,
        "account": None,
        "account_unanswered": False,
        "plan": None,
        "adds_global_instructions": False,
    }


def probe(
    name: Harness, *, details=False, account=None, permission=None, exact=False, timeout=None
):
    """Run only version and sign-in checks. The page has a shorter wait than the runner.

    Codex tells its account in a start of its own, which is left out where nobody needs it.
    """
    executable = find_cli(name)
    if not executable:
        return _empty("not_installed")
    info = _empty("failed")
    try:
        folder = chai_home() / "runs"
        folder.mkdir(mode=0o700, exist_ok=True)
        env = environment(name)
        if details:
            info["adds_global_instructions"] = name == "codex" and _global_instructions()
            version = execute([executable, "--version"], env, folder, "", 3)
            if version and not version[0]:
                match = re.match(r"(?:codex-cli )?(\d+\.\d+\.\d+)\b", version[1])
                info["version"] = match[1] if match else None
        store = codex_store() if name == "codex" else None
        args = (
            ["login", "status", "-c", store]
            if store
            else ["--restricted", "--safe-mode", "auth", "status", "--json"]
        )
        limits = {"limit": 65536} if account is not None or timeout is not None else {}
        seconds = timeout if timeout is not None else (5 if details else 30)
        end = time.monotonic() + seconds
        status = execute([executable, *args], env, folder, "", seconds, **limits)
    except OSError:
        return info
    if status is None:
        return info | {"state": "timeout"}
    login = _login(name, *status)
    if store and login["state"] == "signed_in" and (details or account is not None):
        left = seconds if timeout is None else end - time.monotonic()
        seen = _codex_account(executable, store, folder, left)
        if seen is None and account:
            # Without an answer nobody knows whether the account changed. The next check asks again.
            return {"state": "timeout"}
        login["account_unanswered"] = seen is None
        address, login["workspace"] = seen or ("", None)
        login["account"] = address or None
    if details:
        return info | login
    if (
        account is not None
        and login["state"] == "signed_in"
        and not matches_login(login, account, permission, exact=exact)
    ):
        return {"state": "account_changed"}
    # Without a login file a headless machine may lack the keyring too. The runner
    # can suggest a sign-in, but a failed read does not prove the owner is signed out.
    if (
        store == KEYRING
        and status[0] == 1
        and login["state"] == "failed"
        and "keyring" in (status[1] + "\n" + status[2]).casefold()
    ):
        login = {"state": "keyring_unavailable"}
    return {
        "state": login["state"],
        "auth_method": login.get("auth_method"),
        "exit_code": status[0],
        "store": store,
    }


class Detection:
    """Share a short-lived result only between owner requests in this workspace."""

    def __init__(self):
        """Begin without an account or a running check."""
        self.lock = Lock()
        self.checked = None
        self.programs = {}

    @staticmethod
    def web_notice(program):
        """Check again outside the sign-in cache before a web search."""
        if program == "codex" and _global_instructions():
            return (
                "Your own instructions for Codex (AGENTS.md) go too, but chai never sends "
                "your CV, wishes or applications with a web search."
            )
        return None

    def workspace(self, program, account):
        """The digest of the workspace in which the owner last saw this account, if chai knows it."""
        seen = self.programs.get(program, {})
        return seen.get("workspace") if account and seen.get("account") == account else None

    def check_login(self, body):
        """Use one snapshot for the comparison and the login bound to the grant."""
        login = self.programs.get(body.provider, {})
        if (
            login.get("state") != "signed_in"
            or login["account"] != body.account
            or login.get("login_version") != body.login_version
        ):
            raise DomainError(
                409, "account_changed", "The account changed. Check the sign-in again."
            )
        return login

    def read(self, refresh, demo):
        """Coalesce concurrent requests, including simultaneous refreshes."""
        require_owner("check local harnesses")
        if demo:
            return {name: _empty("demo") for name in NAMES}
        requested = time.monotonic()
        with self.lock:
            if self.checked is None or requested >= self.checked + (0 if refresh else 30):
                programs = {name: probe(name, details=True) for name in NAMES}
                for name, program in programs.items():
                    if version := login_version(name, program):
                        program["login_version"] = version
                self.programs = programs
                self.checked = time.monotonic()
            return self.programs
