"""One isolated web question, with sources from the program's own events."""

import asyncio
import fcntl
import json
import re
from urllib.parse import urlsplit

from ..ai_runs import AiRun
from ..common import encode, unique_keys
from ..errors import DomainError
from ..home import chai_home
from ..web_lines import source_url
from .cv_run import TIMEOUT, exchange
from .helper import run_child

SEARCHES_PER_COMPANY = 5


class Forbidden(OSError):
    """Stop the supervisor as soon as the program reports an unexpected action."""


class RestrictedPage(Forbidden):
    """The program tried to open a site allowed only in search excerpts."""


class CodexWarning(Forbidden):
    """Stop a structured run without treating a warning as an answer."""


def codex_event(line, *, web=False):
    """Stop on warnings, including a managed policy replacing the permission profile."""
    try:
        event = json.loads(line, object_pairs_hook=unique_keys)
        item = event.get("item", {})
        if event.get("severity") == "warning" or item.get("severity") == "warning":
            if web:
                raise Forbidden
            # Codex 0.180.0 appends the connection error to this transport switch.
            if (
                event.get("severity") != "warning"
                and event.get("type") == "item.completed"
                and item.get("type") == "error"
                and isinstance(item.get("message"), str)
                and item["message"].startswith("Falling back from WebSockets to HTTPS transport. ")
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


class WebEvents:
    """Count reported actions and collect URLs only from structured results."""

    def __init__(self, program, companies=1, searches=None):
        """Start with no evidence, even if the answer contains links."""
        self.program = program
        self.budget = searches or SEARCHES_PER_COMPANY * companies
        self.ceiling = searches or 2 * self.budget
        self.web_search_calls = 0
        self.calls = set()
        self.urls = set()
        self.searches = self.pages = 0
        self.completed = 0

    def observe(self, line):
        """Read one complete JSON event, failing closed on an unreadable stream."""
        try:
            if self.program == "codex":
                self._codex(codex_event(line, web=True))
            else:
                self._claude(json.loads(line, object_pairs_hook=unique_keys))
        except ValueError, KeyError, TypeError, AttributeError, RecursionError:
            raise Forbidden from None
        # Profile batches leave room for a last group. Claude caps calls, each
        # of which may report up to eight backend searches.
        ceiling = self.ceiling
        if max(self.pages, self.web_search_calls) > ceiling or self.searches > (
            8 * ceiling if self.program == "claude" else ceiling
        ):
            raise Forbidden

    def _results(self, hits):
        """Only an explicit empty list or a reported source proves a search ran."""
        if not isinstance(hits, list):
            return False
        confirmed = not hits
        for hit in hits:
            if isinstance(hit, dict) and source_url(hit.get("url")):
                self.urls.add(hit["url"])
                confirmed = True
        return confirmed

    def _codex(self, event):
        """Even a failed request reports its action and the address it tried."""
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
            self.calls.add(item["id"])
            return
        if event["type"] != "item.completed":
            return
        self.calls.discard(item.get("id"))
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
                        self.pages += 1
                        self._check_page(hit.get("url"))
            queries = action.get("queries") or [action.get("query") or item.get("query")]
            if not isinstance(queries, list):
                self.searches += 1
                return
            self.searches += len(queries)
            if not all(isinstance(query, str) and query.strip() for query in queries):
                return
            if success and self._results(hits):
                self.completed += len(queries)
            return

        # Codex can collapse several opens or a mixed request into one action.
        # Count result pages conservatively. Unreported queries cannot be counted.
        pages = hits if isinstance(hits, list) else []
        self.pages += max(1, len(pages))
        self._check_page(action.get("url"))
        for hit in pages:
            if isinstance(hit, dict):
                self._check_page(hit.get("url"))
        if success:
            self._results(pages)

    @staticmethod
    def _check_page(url):
        """Review sites may supply search excerpts only, including after a redirect."""
        # A trailing DNS dot rules out a citation but still identifies the site.
        if not isinstance(url, str):
            return
        try:
            host = urlsplit(url).hostname or ""
        except ValueError:
            return
        if {"kununu", "glassdoor", "linkedin"}.intersection(host.split(".")):
            raise RestrictedPage

    def _claude(self, event):
        """Bind WebSearch results to their call. Ignore all text, including summaries."""
        if event["type"] in {"warning", "control_request"} or event.get("subtype") == "warning":
            raise Forbidden
        if event["type"] not in {"assistant", "user"}:
            return
        blocks = event["message"]["content"]
        if not isinstance(blocks, list):
            return
        for block in blocks:
            kind = block["type"]
            if kind == "tool_use" and block["name"] == "WebSearch":
                self.web_search_calls += 1
                self.calls.add(block["id"])
                self.searches += 1
            elif kind == "tool_result" and block["tool_use_id"] in self.calls:
                self.calls.remove(block["tool_use_id"])
                result = event.get("tool_use_result") or {}
                if not isinstance(result, dict):
                    continue
                count = result.get("searchCount", 1)
                results = result.get("results")
                if type(count) is not int or count < 0:
                    continue
                groups = (
                    sum(isinstance(entry, dict) for entry in results)
                    if isinstance(results, list)
                    else 0
                )
                self.searches += max(1, count, groups) - 1  # Charged one at tool_use.
                if (
                    not count
                    or block.get("is_error")
                    or event["type"] != "user"
                    or not isinstance(results, list)
                ):
                    continue
                if not results:
                    self.completed += count
                for group in results:
                    if isinstance(group, dict) and self._results(group.get("content")):
                        self.completed += 1
            elif kind.endswith("tool_use") and (
                kind != "tool_use" or block["name"] != "StructuredOutput"
            ):
                raise Forbidden


async def search(helper, grant, sent, schema, check, *, companies=1):
    """Release one public question after checking permission, count it and stop on withdrawal."""
    with (chai_home() / "web.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DomainError(409, "web_busy", "Another web search is running.") from None
        data = grant | {"sent": sent, "schema": schema, "companies": companies}
        run = AiRun(
            purpose="web_search",
            program=grant["provider"],
            model=grant["model"],
            effort=grant["effort"],
        )
        async with (
            asyncio.timeout(TIMEOUT),
            run_child(run.program, encode(data).encode(), "web") as child,
        ):
            return await exchange(child, check, helper, run)
