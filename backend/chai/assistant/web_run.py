"""One isolated web question, with sources from the program's own events."""

import asyncio
import fcntl

from ..ai_runs import AiRun
from ..common import encode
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


class WebEvents:
    """Count reported actions and collect URLs only from structured results."""

    def __init__(self, runner, companies=1, searches=None):
        """Start with no evidence, even if the answer contains links."""
        self.runner = runner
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
            self.runner.observe_web(self, line)
        except ValueError, KeyError, TypeError, AttributeError, RecursionError:
            raise Forbidden from None
        # Profile batches leave room for a last group. Claude caps calls, each
        # of which may report up to eight backend searches.
        ceiling = self.ceiling
        if max(self.pages, self.web_search_calls) > ceiling or self.searches > (
            self.runner.SEARCHES_PER_CALL * ceiling
        ):
            raise Forbidden

    def results(self, hits):
        """Only an explicit empty list or a reported source proves a search ran."""
        if not isinstance(hits, list):
            return False
        confirmed = not hits
        for hit in hits:
            if isinstance(hit, dict) and source_url(hit.get("url")):
                self.urls.add(hit["url"])
                confirmed = True
        return confirmed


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
