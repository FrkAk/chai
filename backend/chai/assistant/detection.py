"""Status checks for local AI programs. The service never imports the model runner."""

import os
import re
import shutil
import time
from pathlib import Path
from threading import Lock

from ..actors import require_owner
from ..errors import DomainError
from ..home import chai_home
from ..jobs.judging import login_id, login_version, matches_login, settings
from ..models import Harness
from .adapters import SERVICES, service
from .process import execute

NAMES = {key: module.NAME for key, module in SERVICES.items()}
INSTALL = {key: module.INSTALL for key, module in SERVICES.items()}
SIGN_IN = {key: module.SIGN_IN for key, module in SERVICES.items()}
HOME_VARIABLES = {
    key: module.HOME_VARIABLE for key, module in SERVICES.items() if module.HOME_VARIABLE
}


def install_hint(name: Harness) -> str:
    """Where to install the CLI or find an installation managed by a shell."""
    return (
        f"If it is installed, start chai from a terminal where `{service(name).EXECUTABLE}` works. "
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
        *(str(user / path) for path in service(name).PATHS),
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
    path = shutil.which(service(name).EXECUTABLE, path=search_path(name))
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
    folder = service(harness).HOME_VARIABLE
    if folder and (value := os.environ.get(folder)):
        # Claude Code uses this directory to identify the Keychain entry.
        variables[folder] = (
            value if os.path.isabs(value) else os.path.abspath(os.path.expanduser(value))
        )
    return variables | service(harness).environment()


def _login(adapter, code, stdout, stderr):
    """Apply the common subscription and error rules."""
    signed_out, method, account, plan = adapter.login(stdout, stderr)
    if code and unknown_option(stderr + "\n" + stdout):
        return {"state": "update_required"}
    if signed_out and code in (0, 1):
        return {"state": "signed_out"}
    if code:
        return {"state": "failed"}
    if not isinstance(method, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,48}", method):
        method = "unknown"
    return {
        "state": "signed_in" if method == adapter.AUTH_METHOD else "unsupported_login",
        "auth_method": method,
        "account": account if isinstance(account, str) else None,
        "plan": plan if isinstance(plan, str) else None,
    }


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
        "models": None,
        "startup": None,
        "cleanup_warning": False,
    }


def probe(
    name: Harness, *, details=False, account=None, permission=None, exact=False, timeout=None
):
    """Check the login and, for the owner, the version and available models.

    Codex tells its account in a start of its own, which is left out where nobody needs it.
    """
    adapter = service(name)
    executable = find_cli(name)
    if not executable:
        return _empty("not_installed")
    info = _empty("failed")
    try:
        folder = chai_home() / "runs"
        folder.mkdir(mode=0o700, exist_ok=True)
        env = environment(name)
        limits = {"limit": 65536} if name == "antigravity" else {}
        if details:
            info["adds_global_instructions"] = bool(adapter.web_notice())
            info["cleanup_warning"] = (folder.parent / f"{name}-warning").exists()
            version = execute([executable, "--version"], env, folder, "", 3, **limits)
            if version and not version[0]:
                info["version"] = adapter.version(version[1])
        args, store = adapter.auth()
        if account is not None or timeout is not None:
            limits["limit"] = 65536
        seconds = timeout if timeout is not None else (5 if details else 30)
        end = time.monotonic() + seconds
        status = execute([executable, *args], env, folder, "", seconds, **limits)
    except OSError:
        return info
    if status is None:
        return info | {"state": "timeout"}
    left = seconds if timeout is None else end - time.monotonic()
    login = adapter.finish_login(
        _login(adapter, *status), status, executable, store, folder, left, details, account
    )
    if login["state"] == "timeout":
        return login
    if details:
        return info | login
    if (
        account is not None
        and login["state"] == "signed_in"
        and not matches_login(
            login,
            account,
            permission,
            exact=exact or (name == "antigravity" and permission is not None),
        )
    ):
        return {"state": "account_changed"}
    return {
        "state": login["state"],
        "auth_method": login.get("auth_method"),
        "exit_code": status[0],
        "store": store,
        **(
            {"workspace": login.get("workspace")}
            if name == "antigravity" and account is not None
            else {}
        ),
    }


class Detection:
    """Share a short-lived result only between owner requests in this workspace."""

    def __init__(self, ws=None):
        """Begin without an account or a running check."""
        self.ws = ws
        self.lock = Lock()
        self.checked = None
        self.programs = {}

    @staticmethod
    def web_notice(program):
        """Check again outside the sign-in cache before a web search."""
        return service(program).web_notice()

    @staticmethod
    def notice_error(program):
        """Only grants for programs with a notice must record its explicit absence."""
        return service(program).NOTICE_ERROR

    @staticmethod
    def exact_workspace(program):
        """Whether permissions require a fresh version for a known workspace."""
        return service(program).EXACT_WORKSPACE

    def workspace(self, program, account):
        """The digest of the workspace in which the owner last saw this account, if chai knows it."""
        seen = self.programs.get(program, {})
        return seen.get("workspace") if account and seen.get("account") == account else None

    def _allowed_models(self, login):
        """A saved job or company grant may cover the servers a model listing starts."""
        ws = self.ws
        if not ws or ws.maintenance or login["state"] != "signed_in" or not login.get("workspace"):
            return
        components = login.get("startup")
        if components and not (components["servers"] or components["plugins"]):
            return
        with ws.db.connect() as conn:
            if ws.discovery.providers.hold(connection=conn):
                return
            jobs = settings.plan_grant(ws, conn, "antigravity", None)
        companies = ws.get_settings("lookups")["data"]
        grant = companies.get("grant", {})
        job_login = jobs and settings.login_of(jobs) == login_id(
            login["account"], login["workspace"]
        )
        company_login = (
            grant.get("provider") == "antigravity"
            and companies.get("code") != "account_changed"
            and login_version(grant["permission"], login) == grant["account"]
        )
        if not (job_login or company_login):
            return
        if executable := find_cli("antigravity"):
            service("antigravity").load_models(
                login, executable, chai_home() / "runs", 3, login["workspace"]
            )

    def check_model(self, value, demo, login=None):
        """Refuse an override missing from the harness's current list."""
        if value.provider == "antigravity" and value.model:
            login = login or self.read(True, demo)[value.provider]
            if value.model not in (login["models"] or {}):
                if login.get("listing_failed"):
                    raise DomainError(
                        409, "listing_failed", "Antigravity could not list its models. Try again."
                    )
                raise DomainError(409, "model_unavailable", "Choose a listed Antigravity model.")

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
                self._allowed_models(programs["antigravity"])
                self.programs = programs
                self.checked = time.monotonic()
            return self.programs
