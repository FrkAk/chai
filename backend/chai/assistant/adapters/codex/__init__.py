"""Subscription and permission checks for Codex."""

import asyncio
import json
import os
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from .... import __version__
from ....common import encode, unique_keys
from ....errors import DomainError
from ....home import chai_home
from ....jobs.judging import account_digest

EXECUTABLE = "codex"
NAME = "Codex"
INSTALL = "https://learn.chatgpt.com/docs/codex/cli"
SIGN_IN = "codex login"
HOME_VARIABLE = "CODEX_HOME"
PATHS = ()
AUTH_METHOD = "chatgpt"
EXACT_WORKSPACE = True
NOTICE_ERROR = "Could not check the Codex instructions."
MESSAGES = {
    "update_required": "Your Codex is too old for this. Update it, then try again.",
    "isolation_failed": "Chai could not make sure that Codex works closed off here. Check your Codex settings and try again.",
    "login_check_failed": "Chai could not check the Codex account and workspace. Check your connection and sign-in, then try again.",
    "account_changed": "The Codex account or workspace changed. Check both before allowing another answer.",
    "signed_out": "Sign in to Codex with ChatGPT, then try again.",
}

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


async def preview(ws, request):
    """Get the owner's display names and ID digests for consent, without a thread or turn."""
    from ... import answer

    answer.local(request)
    await asyncio.to_thread(answer._allowed, ws, request)
    try:
        with answer._folder():
            async with (
                asyncio.timeout(30),
                answer.run_child(
                    "codex", b'{"provider":"codex","preview":true}', "answer"
                ) as child,
            ):
                reply = json.loads(await child.stdout.readline())
                if await child.wait():
                    raise ValueError
        await asyncio.to_thread(answer._allowed, ws, request)
        if "account" in reply:
            return reply["account"]
        code = reply["code"]
    except TimeoutError:
        code = "timeout"
    except OSError, ValueError, KeyError:
        code = "login_check_failed"
    raise DomainError(409, code, answer.failure("codex", code))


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


def ask_codex(executable, store, folder, seconds, method, **params):
    """The answer of Codex's own server and whether Codex is too old for it, without a model turn.

    The answer is None if there was none in time.
    """
    from ... import detection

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
    result = detection.execute(
        [
            executable,
            "app-server",
            "--disable",
            "plugins",
            *(arg for setting in settings for arg in ("-c", setting)),
        ],
        detection.environment("codex"),
        folder,
        encode(first) + "\n",
        seconds,
        limit=65536,
        reply=reply,
    )
    # The answer can be complete even when the program exits with an error.
    return answer, old or bool(result and result[0] and detection.unknown_option(result[2]))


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


def version(stdout):
    """Keep only the released version number."""
    match = re.match(r"(?:codex-cli )?(\d+\.\d+\.\d+)\b", stdout)
    return match[1] if match else None


def forget(identifier):
    """Delete one saved talk by its exact ID. One that is already gone counts as deleted."""
    from ... import detection

    executable = detection.find_cli("codex")
    result = executable and detection.execute(
        [
            executable,
            *(arg for item in CODEX_UNTRACKED for arg in ("-c", item)),
            "delete",
            identifier,
            "--force",
        ],
        detection.environment("codex"),
        chai_home(),
        "",
        10,
        limit=65536,
    )
    if not result:
        return False
    missing = f"no rollout found for thread id {identifier}", f"thread not found: {identifier}"
    return result[0] == 0 or any(text in result[2] for text in missing)


def environment():
    """Extra variables allowed through the common filter."""
    variables = {}
    if sys.platform == "linux":
        # A desktop keyring uses the user's session bus.
        for key in ("DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR"):
            if key in os.environ:
                variables[key] = os.environ[key]
    return variables


def auth():
    """Pin the credentials store for this check and the following run."""
    store = codex_store()
    return ["login", "status", "-c", store], store


def web_notice():
    """Describe the global instructions included with a web search."""
    if _global_instructions():
        return (
            "Your own instructions for Codex (AGENTS.md) go too, but chai never sends "
            "your CV, wishes or applications with a web search."
        )
    return None


def login(stdout, stderr):
    """Read the login method and account without forwarding diagnostics."""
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
    return signed_out, method, account, plan


def finish_login(login, status, executable, store, folder, seconds, details, account):
    """Complete the account check from the program's own login data."""
    if login["state"] == "signed_in" and (details or account is not None):
        seen = _codex_account(executable, store, folder, seconds)
        if seen is None and account:
            # Without an answer nobody knows whether the account changed. The next check asks again.
            return {"state": "timeout"}
        login["account_unanswered"] = seen is None
        address, login["workspace"] = seen or ("", None)
        login["account"] = address or None
    # Without a login file a headless machine may lack the keyring too. The runner
    # can suggest a sign-in, but a failed read does not prove the owner is signed out.
    if (
        not details
        and store == KEYRING
        and status[0] == 1
        and login["state"] == "failed"
        and "keyring" in (status[1] + "\n" + status[2]).casefold()
    ):
        login = {"state": "keyring_unavailable"}
    return login


def ask_plan(executable, login, folder, deadline):
    """Read account limits only from the same credentials store."""
    if login["store"] != codex_store():
        return None, False
    return ask_codex(
        executable, login["store"], folder, deadline - time.monotonic(), "account/rateLimits/read"
    )


def windows(answer):
    """Codex may put either kind of window first."""
    limits = answer["rateLimits"]
    if limits.get("limitId") in (None, "codex"):
        for key in ("primary", "secondary"):
            item = limits.get(key)
            yield item.get("windowDurationMins") if isinstance(item, dict) else None, item


def usage(item):
    """Read the reported percentage and Unix reset time."""
    reset = item["resetsAt"]
    if reset is not None:
        if type(reset) is not int:
            raise ValueError
        reset = datetime.fromtimestamp(reset, UTC)
    return item["usedPercent"], reset
