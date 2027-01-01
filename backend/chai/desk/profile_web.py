"""Public pages the person named and a separate, optional search for Profile chat."""

import re
from pathlib import Path

from pydantic import BaseModel, Field

from ..assistant import answer
from ..career.outgoing import chat_line, message_links
from ..errors import DomainError
from ..jobs.collectors.policy import refuse_blocked_site
from ..jobs.discovery.resolution import _CareersPage
from ..jobs.discovery.visible import html_text
from ..web_lines import source_url
from . import chat_web

QUESTION = (Path(__file__).parent.parent / "cli" / "profile_search.prompt.txt").read_text()


class Findings(BaseModel, extra="forbid"):
    """Only public facts with a reported source can reach the answer."""

    lines: list[chat_web.Found] = Field(description="Up to six facts relevant to the message.")


def pages(ws, request, check, message, private):
    """Read each distinct address in the person's message, never in outside material."""

    def active():
        """Stop between requests as soon as the owner withdraws the turn."""
        answer._allowed(ws, request, check)
        return True

    results = {}
    remaining = 24000
    for _, _, url in message_links(message):
        if not url or url in results:
            continue
        results[url] = "could not be read"
        if not source_url(url):
            continue
        try:
            answer._allowed(ws, request, check, True)
            refuse_blocked_site(url)
            budget = ws.discovery.http_budget(ws.discovery.provider_for_url(url), active=active)
            body = ws.discovery.fetch_bytes(url, budget=budget, maximum=2_000_000)
            markup = body.decode()
            guard = _CareersPage()
            guard.feed(markup)
            if guard.login_title or guard.access_check or "\x00" in markup:
                continue
            if remaining and (text := chat_line(html_text(markup)[:12000], private)):
                results[url] = text[: min(6000, remaining)]
                remaining -= len(results[url])
        except DomainError, ValueError, RecursionError:
            continue
    return [f"{url}\n{text}" for url, text in results.items()]


async def search(ws, request, run, shown, check, private):
    """Use only the person's recent messages and wishes, never words from a page or reply."""
    safe = re.sub(r"@[^\s,;!?()[\]<>]*|\$", " ", shown["search_text"])
    status, lines = await chat_web.search(
        ws, request, run, shown | {"search_text": safe}, check, private, form=Findings
    )
    if status == "found":
        return [f"{line['url']}\n{line['text']}" for line in lines]
    return ["No results." if status == "empty" else "The search did not finish."]
