"""The owner's conversation beside one application."""

import asyncio

from fastapi import Request
from fastapi.responses import StreamingResponse
from pydantic import Field, StrictBool

from ...common import encode
from ...desk import chat_run, conversation
from ...errors import DomainError
from ...models import Harness, Identifier, Input, Versioned
from ..responses import (
    ApplicationChange,
    ChatMessage,
    ChatPreview,
    ChatStarted,
    Conversation,
    Deleted,
)
from .operation import OWNER, WS, operation

CHAT = "/applications/{application_id}/chat"


class ChatQuestion(Input):
    expected_version: int = Field(ge=0)
    provider: Harness
    text: str = Field(default="", max_length=2000)
    question_id: Identifier | None = None
    retry_id: Identifier | None = None
    message_id: Identifier | None = None
    part: int | None = Field(default=None, ge=0)


class ChatSend(ChatQuestion):
    digest: str = Field(pattern="^[0-9a-f]{64}$")
    account: str | dict[str, str | None]
    allow: StrictBool = False


class ChatSwitch(Input):
    expected_version: int = Field(ge=0)
    search: StrictBool


class ChatKeep(Versioned):
    message_id: Identifier
    part: int = Field(ge=0)
    question_id: Identifier | None = None
    label: str | None = Field(default=None, pattern=r"\S", max_length=2000)
    replace: StrictBool = False


@operation(f"GET {CHAT}", access=OWNER, tags=["applications"])
def chat_read(ws: WS, application_id: str, request: Request) -> Conversation:
    """Read the conversation and the marks on answers kept on the form."""
    return conversation.read(ws, application_id, request)


@operation(f"PATCH {CHAT}", access=OWNER, tags=["applications"])
def chat_search(ws: WS, application_id: str, body: ChatSwitch, request: Request) -> Conversation:
    """Let this talk ask for a web search or turn it off. This grants no permission."""
    return conversation.switch(ws, application_id, body, request)


@operation(f"POST {CHAT}/preview", access=OWNER, tags=["applications"])
async def chat_preview(
    ws: WS, application_id: str, body: ChatQuestion, request: Request
) -> ChatPreview:
    """See the account and the exact text that goes with this message."""
    return await chat_run.preview(ws, application_id, body, request)


@operation(f"POST {CHAT}", access=OWNER, status=202, tags=["applications"])
async def chat_send(ws: WS, application_id: str, body: ChatSend, request: Request) -> ChatStarted:
    """Send the previewed words. Set allow only for the talk and any search shown as on."""
    return await chat_run.send(ws, application_id, body, request)


@operation(f"POST {CHAT}/recheck", access=OWNER, status=202, tags=["applications"])
async def chat_recheck(
    ws: WS, application_id: str, body: ChatSend, request: Request
) -> ChatStarted:
    """Check the previewed draft again. Name its answer and zero-based part."""
    return await chat_run.send(ws, application_id, body, request, recheck=True)


@operation(f"GET {CHAT}/{{message_id}}", access=OWNER, tags=["applications"])
async def chat_answer(
    ws: WS, application_id: str, message_id: str, request: Request
) -> ChatMessage:
    """Read one answer. Accept application/x-ndjson for a stream of replacement snapshots."""
    return await follow(request, chat_run.snapshot, ws, application_id, message_id)


async def follow(request, snapshot, *args):
    """Both chats recheck the owner and the answer inside every read."""
    first = await asyncio.to_thread(snapshot, *args, request)
    if "application/x-ndjson" not in request.headers.get("accept", ""):
        return first

    async def stream():
        """Send only saved changes. End the stream if the talk or the sign-in goes away."""
        previous = first
        yield encode(first) + "\n"
        while previous["state"] == "writing" or any(
            p["checking"] for p in previous.get("parts", ())
        ):
            await asyncio.sleep(0.1)
            try:
                current = await asyncio.to_thread(snapshot, *args, request)
            except DomainError:
                return
            if current != previous:
                yield encode(current) + "\n"
                previous = current

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@operation(f"POST {CHAT}/{{message_id}}/stop", access=OWNER, tags=["applications"])
def chat_stop(
    ws: WS, application_id: str, message_id: str, expected_version: int, request: Request
) -> ChatMessage:
    """Stop the named answer and keep what arrived."""
    return chat_run.snapshot(ws, application_id, message_id, request, stop_version=expected_version)


@operation(f"POST {CHAT}/keep", access=OWNER, tags=["applications"])
def chat_keep(ws: WS, application_id: str, body: ChatKeep, request: Request) -> ApplicationChange:
    """Keep a finished draft on the form, using the application version and zero-based part."""
    return conversation.keep(ws, application_id, body, request)


@operation(f"DELETE {CHAT}", access=OWNER, tags=["applications"])
def chat_clear(ws: WS, application_id: str, expected_version: int, request: Request) -> Deleted:
    """Delete the talk and leave kept answers on the form."""
    return conversation.clear(ws, application_id, expected_version, request)
