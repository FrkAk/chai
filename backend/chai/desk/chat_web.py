"""One public question between two tool-free answers. No model text chooses the search words."""

import asyncio
import re
from pathlib import Path

from pydantic import BaseModel, Field

from ..assistant import answer, web_run
from ..common import encode, new_id, visible_text
from ..errors import DomainError
from ..jobs.judging import account_digest, login_id
from ..web_lines import WebLine, checked_line
from . import chat

QUESTION = (Path(__file__).parent.parent / "cli" / "chat_search.prompt.txt").read_text("utf-8")


class Found(WebLine):
    """A line in the language of the talk."""

    text: str = Field(
        description="One plain fact with the year it is from, if given. No link, site name or "
        "person's name. In the language of the question."
    )


class Findings(BaseModel, extra="forbid"):
    """Only these lines can pass from the web tool to the conversation."""

    lines: list[Found] = Field(
        description="Up to six. None if you are not sure it is this company."
    )


def question(talk):
    """Use only the cleaned public clues and the current question, including its form label."""
    last = talk.messages[-1]
    fields = {
        "company": talk.job["company"],
        "title": talk.job["title"],
        "question": next((q.label for q in talk.questions if q.id == last.question_id), ""),
        "message": last.text,
    }
    # Remove whole handles before encoding. A dollar sign can invoke a linked skill.
    for key, value in fields.items():
        fields[key] = re.sub(r"@[^\s,;!?()[\]<>]*|\$", " ", visible_text(value))
    return QUESTION.format(data=encode(fields))


def lines(reply, private):
    """Take a bounded set of plain lines with addresses in the program's report."""
    urls = set(reply["urls"])
    kept = []
    for line in Findings.model_validate(reply["proposal"]).lines[:6]:
        if (item := checked_line(line, urls)) and (text := chat.as_sent(item["text"], private)):
            kept.append(item | {"text": text})
    return kept


async def search(ws, request, run, shown, check, private):
    """Count and supervise the same web child used for company profiles. Only one retry."""

    async def allowed(ready):
        """Check the active turn on each poll and the Codex workspace before disclosure."""
        if (
            ready
            and run.program == "codex"
            and await answer.codex_account(ws, request) != shown["account"]
        ):
            raise DomainError(409, "account_changed", "Check the account and try again.")
        await asyncio.to_thread(answer._allowed, ws, request, check, ready)

    try:
        async with asyncio.timeout(120):
            await allowed(False)
            account = shown["account"]
            if run.program == "codex":
                account = login_id(account["email"], account["workspace_digest"])
            permission = new_id()
            grant = {
                "provider": run.program,
                "model": shown["search_model"],
                "effort": shown["search_effort"],
                "account": account_digest(permission, account),
                "permission": permission,
                "exact_login": True,
                "notice": shown["notice"],
                "searches": 3,
            }
            for _ in range(2):
                reply = await web_run.search(
                    ws.helper, grant, shown["search_text"], Findings.model_json_schema(), allowed
                )
                if reply.get("code") != "restricted_page":
                    break
            await allowed(False)
            if not reply.get("code"):
                found = lines(reply, private)
                if found:
                    return "found", found
                if reply["searches_complete"] and not reply["proposal"]["lines"]:
                    return "empty", []
    except InterruptedError:
        return "off", []
    except DomainError as error:
        if error.code == "web_busy":
            return "busy", []
    except OSError, ValueError, TypeError, KeyError, RecursionError:
        pass
    return "failed", []
