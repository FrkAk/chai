"""Subscription and permission checks for Claude Code."""

import json
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

from ....common import encode, unique_keys
from ....jobs.judging import settings

EXECUTABLE = "claude"
NAME = "Claude Code"
INSTALL = "https://code.claude.com/docs/en/setup"
SIGN_IN = "claude auth login"
HOME_VARIABLE = "CLAUDE_CONFIG_DIR"
PATHS = (".claude/local",)
AUTH_METHOD = "claude.ai"
EXACT_WORKSPACE = False
NOTICE_ERROR = None
MESSAGES = {}


def version(stdout):
    """Keep only the released version number."""
    match = re.match(r"(?:codex-cli )?(\d+\.\d+\.\d+)\b", stdout)
    return match[1] if match else None


def environment():
    """Extra variables allowed through the common filter."""
    return {
        # An @ in an ad or an old CV stays plain text.
        "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
        "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
    }


def forget(identifier):
    """Delete the saved talk with exactly this ID. Claude Code has no command for one talk."""
    from ... import detection

    env = detection.environment("claude")
    projects = Path(env.get(HOME_VARIABLE) or Path(env["HOME"]) / ".claude") / "projects"
    for project in projects.iterdir() if projects.exists() else ():
        if project.is_symlink() or not project.is_dir():
            continue
        talk = project / f"{identifier}.jsonl"
        if not talk.is_file(follow_symlinks=False):
            continue
        beside = project / identifier
        if beside.is_dir(follow_symlinks=False):
            shutil.rmtree(beside)
        talk.unlink()
    return True


def auth():
    """Ask for subscription status with user extensions disabled."""
    return ["--restricted", "--safe-mode", "auth", "status", "--json"], None


def web_notice():
    """Restricted searches omit global instructions."""
    return


def login(stdout, stderr):
    """Read the login method and account without forwarding diagnostics."""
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
    return signed_out, method, account, plan


def finish_login(login, status, executable, store, folder, seconds, details, account):
    """Complete the account check from the program's own login data."""
    return login


def ask_plan(executable, login, folder, deadline):
    """The answer and whether Claude Code is too old for it, keeping stdin open until then."""
    from ... import detection

    seconds = deadline - time.monotonic()
    env = detection.environment("claude")
    # The broad switch also blocks get_usage, even when set to "0".
    del env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"]
    env.update(
        DISABLE_TELEMETRY="1",
        DISABLE_ERROR_REPORTING="1",
        DISABLE_AUTOUPDATER="1",
        DISABLE_FEEDBACK_COMMAND="1",
    )
    args = [
        "-p",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
        "--restricted",
        "--safe-mode",
        "--strict-mcp-config",
        "--tools",
        "",
        "--disable-slash-commands",
        "--no-session-persistence",
    ]
    first = {
        "type": "control_request",
        "request_id": "plan",
        "request": {"subtype": "get_usage", "skip_behaviors": True},
    }
    answer = None
    old = False

    def reply(line):
        """Ignore everything but the answer to this request."""
        nonlocal answer, old
        try:
            message = json.loads(line.decode(), object_pairs_hook=unique_keys)
        except ValueError, RecursionError:
            return None
        if not isinstance(message, dict) or message.get("type") != "control_response":
            return None
        result = message["response"]
        if result["request_id"] != "plan":
            return None
        if result["subtype"] == "success":
            answer = result["response"]
        elif result["subtype"] == "error":
            error = result["error"].casefold()
            old = "get_usage" in error and bool(
                re.search(r"unknown|unsupported|unrecognized|not supported", error)
            )
        return ""

    result = detection.execute(
        [executable, *args],
        env,
        folder,
        encode(first) + "\n",
        seconds,
        limit=65536,
        reply=reply,
    )
    # The control reply can be complete even when the program exits with an error.
    return answer, old or bool(result and result[0] and detection.unknown_option(result[2]))


def windows(answer):
    """Claude identifies each window by name."""
    if answer["rate_limits_available"] is True:
        limits = answer["rate_limits"]
        yield 300, limits.get("five_hour")
        yield 7 * settings.DAY, limits.get("seven_day")


def usage(item):
    """Read the reported percentage and ISO reset time."""
    reset = item["resets_at"]
    return item["utilization"], datetime.fromisoformat(reset) if reset is not None else None
