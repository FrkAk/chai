"""Headless harness runs with structured answers or plain text.

The CLI manages its own subscription login and renewal. chai passes a prompt on
stdin in an empty working directory outside Git. Only a separate web run has a search tool.
Codex 0.179.0 loads global AGENTS.md separately from project instructions.
No CLI is retried and there is no fallback to another account or provider.
"""

import json
from dataclasses import replace
from pathlib import Path

from ..ai_runs import Effort
from ..common import unique_keys
from ..models import Harness
from . import detection
from .adapters import service
from .adapters.antigravity import runner as antigravity
from .adapters.claude import runner as claude
from .adapters.codex import runner as codex
from .detection import NAMES
from .execution import Result, _pending_login, token_counts
from .process import execute
from .web_run import CodexWarning, Forbidden, WebEvents

RUNNERS = {"claude": claude, "codex": codex, "antigravity": antigravity}

# Seconds a run may take, and between the signals that stop it: SIGINT (Claude Code
# ends its turn), then SIGTERM, then SIGKILL to the whole process group.
TIMEOUT = 600
# Both signal waits must fit within the four seconds the service gives its helper.
GRACE = 1


def runner_for(name):
    """Only registered programs may receive a prompt."""
    try:
        return RUNNERS[name]
    except KeyError:
        raise ValueError("Unknown harness.") from None


def preflight(name: Harness, *, permission=None, account_digest=None) -> Result:
    """Only a subscription may start a run. Keep the account out of runner results."""
    login = detection.probe(name, account=account_digest, permission=permission)
    code = login.get("exit_code")
    match login["state"]:
        case "signed_in":
            return Result(
                "success",
                exit_code=code,
                store=login.get("store"),
                grant=(permission, account_digest) if permission and account_digest else None,
            )
        case "account_changed":
            return Result("account_changed")
        case "signed_out":
            return _pending_login(name, f"{NAMES[name]} is not signed in", code)
        case "keyring_unavailable":
            return _pending_login(name, "Codex could not read the keyring", code)
        case "unsupported_login":
            method = login["auth_method"]
            label = {"api_key": "an API key", "unknown": "an unrecognized login"}.get(
                method, method.replace("_", " ")
            )
            return _pending_login(name, f"{NAMES[name]} uses {label}", code)
        case "not_installed":
            return Result("failed", f"{name} was not found.")
        case "update_required":
            return Result("update_required", detection.update_hint(name), exit_code=code)
        case "timeout":
            return Result("timeout", f"{NAMES[name]} did not report its login in time.")
        case _:
            detail = f"exited with {code}" if code else "could not be started"
            return Result("failed", f"{NAMES[name]} {detail}.", exit_code=code)


def inside_git(folder: Path) -> bool:
    """A parent work tree could hand its instructions to the program."""
    return any((path / ".git").exists() for path in (folder, *folder.parents))


def run(
    harness: Harness,
    *,
    run_dir: Path,
    prompt: str,
    schema_path: Path | None,
    model: str | None = None,
    effort: Effort | None = None,
    timeout: int | None = None,
    login: Result | None = None,
    stream_only: bool = False,
    web: bool = False,
    companies: int = 1,
    searches: int | None = None,
    notice: str | None = None,
    on_text=None,
    on_sent=None,
    talk=None,
) -> Result:
    """One headless run of ``harness`` in ``run_dir``, an existing empty directory outside Git.

    The caller must validate the proposal even when the CLI checks its schema.
    With no schema, ``on_text`` gets unverified fragments. The final proposal's
    ``text`` replaces them. Codex text runs use its isolated app server instead.
    With a schema and ``on_text``, a run is as closed off as a text answer but shows nothing.
    With a ``talk`` (talks.Talk) the harness saves it. Every other run leaves nothing behind.
    With ``stream_only``, bound both streams and keep even the last message off disk.
    """
    runner = runner_for(harness)
    if web and (schema_path is None or on_text is not None):
        raise ValueError("A web search requires a schema and streams no text.")
    if schema_path is not None and on_sent is not None and on_text is None:
        raise ValueError("Only chat answers report when the prompt was sent.")
    if talk and (web or schema_path is None):
        raise ValueError("A saved talk requires a schema and no web search.")
    adapter = service(harness)
    if notice is not None and not (web and adapter.NOTICE_ERROR):
        raise ValueError("Only Codex web searches accept an instruction notice.")
    executable = detection.find_cli(harness)
    if executable is None:
        return Result("failed", f"{harness} was not found.")
    run_dir = run_dir.resolve()
    if schema_path is None:
        if hasattr(runner, "chat"):
            raise ValueError("Codex exec requires a schema.")
        stream_only = True
    else:
        schema_path = schema_path.resolve()
    if any(run_dir.iterdir()) or inside_git(run_dir):
        return Result("failed", f"{run_dir} is not an empty directory outside any Git work tree.")
    variables = detection.environment(harness, answer=schema_path is None or on_text is not None)
    if login is None:
        login = preflight(harness)
    if login.outcome != "success":
        return login
    audit = WebEvents(runner, companies, searches) if web else None
    if web or talk:
        stream_only = True
    if web:
        timeout = min(timeout or 300, 300)
        if "$" in prompt or "@" in prompt:
            return Result("failed", "The web question contains a mention.")
        if len(prompt.encode()) > 16384:
            return Result("failed", "The web question is too long.")
    started = False
    try:
        if talk and talk.continues:
            talk.claim(harness, talk.id)
        invocation = runner.prepare(
            executable,
            variables,
            run_dir,
            prompt,
            schema_path,
            output=not stream_only,
            model=model,
            effort=effort,
            login=login,
            audit=audit,
            notice=notice,
            on_text=on_text,
            on_sent=on_sent,
            talk=talk,
        )
        if isinstance(invocation, Result):
            return invocation
        started = True
        outcome = _run(
            harness,
            invocation,
            variables,
            run_dir,
            TIMEOUT if timeout is None else timeout,
            stream_only,
            audit,
        )
        if talk and outcome.usage and getattr(runner, "SUMS_TALK", False):
            outcome = _last_message(talk, outcome)
        return outcome
    finally:
        if started and invocation.cleanup:
            invocation.cleanup()
        if talk:
            talk.finish(harness, started)


def _last_message(talk, outcome):
    """Count only what this message added to the sum of the whole talk."""
    before, talk.used = talk.used or {}, outcome.usage
    talk.tell(talk)
    added = {name: count - before.get(name, 0) for name, count in outcome.usage.items()}
    usage = token_counts(
        added["input_tokens"], cached=added["cached_input_tokens"], output=added["output_tokens"]
    )
    return replace(outcome, usage=usage)


def _run(harness, invocation, variables, run_dir, timeout, stream_only, audit):
    """Keep cleanup outside every exit from execution and decoding."""
    limits = {"limit": 2 << 20} if stream_only else {"grace": GRACE}
    limits.update(invocation.limits)
    if audit:
        limits.setdefault("observe", audit.observe)
        limits["live_lines"] = False
    try:
        completed = execute(
            invocation.argv, variables, run_dir, invocation.prompt, timeout, **limits
        )
    except CodexWarning:
        return Result("codex_warning")
    except Forbidden:
        return Result("tool_violation")
    except ValueError, RecursionError, KeyError, TypeError:
        return Result("failed", "The harness returned an unreadable answer.")
    except OSError as error:
        return Result("failed", f"{harness} could not be started: {error}")
    if completed is None:
        return Result("timeout", f"{harness} gave no result within {timeout} s and was stopped.")
    exit_code, stdout, stderr = completed
    events = (
        _events(stdout, unique_keys if stream_only else None)
        if invocation.events is None
        else invocation.events
    )
    if exit_code and not events and detection.unknown_option(stderr + "\n" + stdout):
        return Result("update_required", detection.update_hint(harness), exit_code=exit_code)
    outcome = invocation.decode(exit_code, events, stderr)
    if audit and outcome.outcome == "success" and not audit.completed:
        return Result("schema_rejected", "No completed web search.", usage=outcome.usage)
    return replace(
        outcome,
        urls=tuple(sorted(audit.urls)) if audit else (),
        searches_complete=bool(audit and audit.completed == audit.searches and not audit.calls),
    )


def _events(stdout, hook=None):
    """The JSON objects of a JSON Lines stream; any other line is ignored."""
    return [event for line in stdout.split("\n") if "type" in (event := _json_object(line, hook))]


def _json_object(text, hook=None):
    """``text`` as a JSON object, or an empty dict when it is not one."""
    try:
        value = json.loads(text, object_pairs_hook=hook)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}
