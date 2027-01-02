"""Run codex in a child and interpret only its own event format."""

import json
import re
from dataclasses import replace

from ....common import unique_keys
from ...execution import (
    Invocation,
    Result,
    _clip,
    _failed,
    _mentions,
    _pending_login,
    _violation,
    token_counts,
)
from ...web_run import CodexWarning, Forbidden
from . import codex_store, turn, web_notice

SEARCHES_PER_CALL = 1
# The tokens of a saved talk come as the sum of all its messages.
SUMS_TALK = True

# Codex reports a missing login, in exec mode and in `login status`, only as error text.
# A bare HTTP status is no sign: chai-mcp's own startup errors carry one too.
CODEX_LOGIN_TEXTS = ("not logged in", "sign in again", "chatgpt login is required")


def chat(body, ready, folder, send, schema):
    """Return a structured second read or a text answer from the isolated server."""
    if schema:
        body["schema"] = json.loads(schema.read_text())
    result = turn.ask(body, ready, folder, send)
    if schema and "proposal" in result:
        try:
            result["proposal"] = json.loads(
                result["proposal"]["text"], object_pairs_hook=unique_keys
            )
        except ValueError, RecursionError, TypeError:
            return {"code": "schema_rejected" if body.get("profile_chat") else "unusable_answer"}
    return result


def prepare(
    executable,
    variables,
    run_dir,
    prompt,
    schema_path,
    output,
    model,
    effort,
    login,
    audit,
    notice,
    on_text,
    on_sent,
    talk=None,
):
    """Prepare a single invocation after preflight and the empty directory check."""
    output = run_dir / "proposal.json" if output else None
    web = audit is not None
    prefix = (
        "Personal working instructions from elsewhere do not change this task, "
        "its criteria or the answer format.\n"
    )
    if not web:
        prompt = prefix + prompt.removeprefix(prefix)
        # Codex needs an ASCII name byte immediately after the sign, even in
        # linked mentions. A word joiner also protects pay from numeric skills.
        prompt = prompt.replace("$", "$\u2060").replace("@", "@\u2060")
    # A keyring save removes a fallback file. Do not start if the store changed.
    try:
        if web and web_notice() != notice:
            return Result("failed", "The Codex instructions changed. Check permission again.")
        if login.store != codex_store():
            return Result("failed", "The Codex login changed. Try again.")
    except OSError:
        return Result("failed", "The Codex login location could not be checked.")
    argv = _codex_arguments(
        executable, schema_path, output, model, effort, login.store, web=web, talk=talk
    )

    def begun(line):
        """A talk that is gone takes no message. Only the first event shows that this one did."""
        event = codex_event(line)
        if event.get("type") == "thread.started":
            talk.claim("codex", event["thread_id"])
            if on_sent:
                on_sent()

    limits = {
        "limit": 2 << 20,
        "observe": audit.observe if audit else begun if talk else codex_event,
        "live_lines": False,
    }

    def decode(exit_code, events, stderr):
        """Check the final message and include usage from the completed turn."""
        try:
            outcome = _codex_outcome(exit_code, events, stderr, output, web=web)
        except KeyError, TypeError, AttributeError, UnicodeEncodeError:
            outcome = _failed("codex", exit_code, f"unrecognized output. {stderr}")
        if (
            talk
            and talk.continues
            and outcome.outcome == "failed"
            and f"no rollout found for thread id {talk.id}" in outcome.detail
        ):
            outcome = Result("session_gone", exit_code=exit_code)
        return replace(outcome, usage=_usage(events))

    return Invocation(argv, prompt, limits, None, decode)


def _codex_arguments(
    executable, schema_path, output, model, effort, store, *, web=False, talk=None
):
    """Supply Codex settings for this invocation only, with no credential in argv."""
    config = [
        store,
        'approval_policy="never"',
        'web_search="cached"' if web else 'web_search="disabled"',
        'history.persistence="none"',
        'shell_environment_policy.inherit="none"',
        'mcp_oauth_credentials_store="disabled"',
        "project_doc_max_bytes=0",
        "agents.enabled=false",
        "cloud.skills.enabled=false",
        "skills.include_instructions=false",
        "skills.bundled.enabled=false",
        "plugins._default.enabled=false",
        # Patch verification reads its targets even in the read-only sandbox.
        'default_permissions="chai"',
        'permissions.chai={filesystem={":root"="deny"},network={enabled=false}}',
        "include_environment_context=false",
        "include_environment_context_time=false",
        "include_permissions_instructions=false",
        "include_apps_instructions=false",
        "include_collaboration_mode_instructions=false",
        "features.skip_host_skill_discovery=true",
        "suppress_unstable_features_warning=true",
        "features.shell_tool=false",
        "features.apps=false",
        "features.view_image=false",
        "features.image_generation=false",
        "features.browser_use=false",
        "features.computer_use=false",
        "features.hooks=false",
        "features.plugins=false",
        "features.remote_plugin=false",
        "features.tool_suggest=false",
        "features.goals=false",
        "features.sleep_tool=false",
        "features.multi_agent_v2=false",
        "features.memories=false",
        # Some models keep code mode enabled. Keep the script tools empty.
        (
            'features.code_mode={enabled=false,direct_only_tool_namespaces=["web"],'
            'excluded_tool_namespaces=["functions","clock","message_user"]}'
        ),
    ]
    argv = [
        executable,
        "exec",
        "--strict-config",
        "--ignore-user-config",
        "--ignore-rules",
        # Resume refuses this option. agents.enabled=false does the same.
        *([] if talk and talk.continues else ["--no-subagents"]),
        *([] if talk else ["--ephemeral"]),
        "--skip-git-repo-check",
        "--output-schema",
        str(schema_path),
        *(["--output-last-message", str(output)] if output else []),
        "--json",
        *(arg for item in config for arg in ("-c", item)),
    ]
    if model is not None:
        argv += ["-m", model]
    if effort is not None:
        argv += ["--effort", effort]
    if talk and talk.continues:
        argv += ["resume", talk.id]
    return [*argv, "-"]


def _codex_outcome(exit_code, events, stderr, output, *, web=False):
    """The outcome of a ``codex exec --json`` run: its events, exit code and last message."""
    allowed = {"agent_message", "reasoning", "todo_list", "error"}
    if web:
        allowed.add("web_search")
    error = _codex_error(exit_code, events, stderr)
    for item in (event["item"] for event in events if "item" in event):
        used = (
            f"{item['server']}/{item['tool']}" if item["type"] == "mcp_tool_call" else item["type"]
        )
        if used not in allowed and not (web and code_cell(item)):
            detail = f"Codex used {used} outside its allowlist."
            return _violation(detail, exit_code, error)
    if error:
        return error
    try:
        if output is None:
            messages = [
                event["item"]["text"]
                for event in events
                if event["type"] == "item.completed"
                and event["item"]["type"] == "agent_message"
                and (not web or event["item"].get("phase") in (None, "final_answer"))
            ]
            raw = messages[-1] if messages else ""
        else:
            raw = output.read_text()
        if not web:
            # Keep JSON backslash pairs so a literal "\u2060" stays six characters.
            raw = re.sub(r"(\\\\)|\\u2060|\u2060", r"\1", raw)
        proposal = json.loads(raw, object_pairs_hook=unique_keys)
    except FileNotFoundError, ValueError:
        proposal = None
    if not isinstance(proposal, dict):
        return Result("schema_rejected", "Codex returned no proposal.", exit_code=exit_code)
    return Result("success", proposal=proposal, exit_code=exit_code)


def _codex_error(exit_code, events, stderr):
    """Why a ``codex exec`` run did not end well, or None when it did."""
    if exit_code == 0 and any(event["type"] == "turn.completed" for event in events):
        return None
    failures = [event["error"]["message"] for event in events if event["type"] == "turn.failed"]
    failures += [event["message"] for event in events if event["type"] == "error"]
    text = "\n".join(failures) or stderr
    if _mentions(text, CODEX_LOGIN_TEXTS):
        return _pending_login("codex", _clip(text), exit_code)
    used_up = _mentions(text, ("usage limit", "quota exceeded", "spend limit"))
    if used_up or _mentions(text, ("rate limit", "last status: 429")):
        return Result("pending_quota", _clip(text), exit_code=exit_code, too_many=not used_up)
    # Codex passes on the sentence of its service, without a code, and only in these events.
    refusal = (
        "model is not supported when using codex with a chatgpt account",
        "function 'web.run' is reserved for use by this model and must match the configured schema",
    )
    if failures and _mentions(text, refusal):
        return Result("model_unavailable", _clip(text), exit_code=exit_code)
    return _failed("codex", exit_code, text)


def codex_event(line, *, web=False):
    """Stop on warnings, including a managed policy replacing the permission profile."""
    try:
        event = json.loads(line, object_pairs_hook=unique_keys)
        item = event.get("item", {})
        if event.get("severity") == "warning" or item.get("severity") == "warning":
            if web:
                raise Forbidden
            # Codex 0.180.0 appends the connection error to this transport switch. The other notice
            # comes with every message of a saved talk once the person chose another model.
            if (
                event.get("severity") != "warning"
                and event.get("type") == "item.completed"
                and item.get("type") == "error"
                and isinstance(item.get("message"), str)
                and item["message"].startswith(
                    (
                        "Falling back from WebSockets to HTTPS transport. ",
                        "This session was recorded with model `",
                    )
                )
            ):
                return event
            raise CodexWarning
        return event
    except ValueError, AttributeError, RecursionError:
        raise Forbidden from None


def code_cell(item):
    """Only Codex's own script and wait events are neutral during a web search."""
    return (
        item["type"] == "tool_call"
        and item["tool"] in {"exec", "wait"}
        and "server" not in item
        and "namespace" not in item
    )


def _usage(events):
    """Include cached input exactly once in the final token counts."""
    event = next((event for event in reversed(events) if event["type"] == "turn.completed"), {})
    usage = event.get("usage")
    if not isinstance(usage, dict):
        return None
    inputs = [usage.get("input_tokens")]
    cached = usage.get("cached_input_tokens", 0)
    output = usage.get("output_tokens")
    return token_counts(*inputs, cached=cached, output=output)


def observe_web(audit, line):
    """Even a failed request reports its action and the address it tried."""
    event = codex_event(line, web=True)
    if "item" not in event:
        if event["type"] not in {
            "thread.started",
            "turn.started",
            "turn.completed",
            "turn.failed",
            "error",
        }:
            raise Forbidden
        return
    item = event["item"]
    if event["type"] not in {"item.started", "item.updated", "item.completed"}:
        raise Forbidden
    if code_cell(item) or item["type"] in {"agent_message", "reasoning", "error"}:
        return
    if item["type"] != "web_search":
        raise Forbidden
    if event["type"] == "item.started":
        audit.calls.add(item["id"])
        return
    if event["type"] != "item.completed":
        return
    audit.calls.discard(item.get("id"))
    action = item.get("action")
    if not isinstance(action, dict):
        action = {}
    hits = item.get("results")
    success = not item.get("error") and item.get("status", "completed") == "completed"
    if action.get("type") == "search":
        # A mixed request can report only the search action. Codex passes
        # through opaque result IDs, so only explicit view markers count here.
        if isinstance(hits, list):
            for hit in hits:
                ref = hit.get("ref_id") if isinstance(hit, dict) else None
                if isinstance(ref, str) and re.fullmatch(r"turn[0-9]+view[0-9]+", ref):
                    audit.pages += 1
        queries = action.get("queries") or [action.get("query") or item.get("query")]
        if not isinstance(queries, list):
            audit.searches += 1
            return
        audit.searches += len(queries)
        if not all(isinstance(query, str) and query.strip() for query in queries):
            return
        if success and audit.results(hits):
            audit.completed += len(queries)
        return

    # Codex can collapse several opens or a mixed request into one action.
    # Count result pages conservatively. Unreported queries cannot be counted.
    pages = hits if isinstance(hits, list) else []
    audit.pages += max(1, len(pages))
    if success:
        audit.results(pages)
