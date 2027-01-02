"""One press for one CV. The owner reviews the result."""

from typing import Annotated, Literal

from fastapi import Request
from pydantic import Field

from ...assistant.cv_run import RunLogin
from ...desk import writing
from ...desk.snapshot import Line, Look
from ...models import Identifier, Input, Language, Versioned
from ..responses import CVPreview, CVRun
from .operation import OWNER, WS, Q, operation

Answers = Annotated[
    dict[Annotated[str, Field(pattern="^[0-9a-f]{64}$")], bool],
    Field(
        default_factory=dict,
        max_length=2000,
        description="Yes or no to in_short texts by their digest. Without an answer, only a text "
        "goes that the owner agreed to before.",
    ),
]


class CVQuery(Input):
    look: Look | None = None
    with_photo: bool | None = None
    language: Language | None = Field(
        default=None,
        description="Left out: the ad's language if Profile has it, else that of the last CV, else "
        "the first one in Profile.",
    )
    ask: list[Identifier] = Field(default_factory=list)


class CVWish(CVQuery):
    wish: str = Field(max_length=500)
    in_short: Answers


class CVStart(RunLogin):
    look: Look = Look.CLASSIC
    with_photo: bool = False
    language: Language
    ask_ids: list[Identifier] = Field(default_factory=list)
    wish: str = Field(default="", max_length=500)
    in_short: Answers
    digest: str = Field(pattern="^[0-9a-f]{64}$")


class CVRunId(Input):
    run_id: Identifier


class CVReopen(Versioned):
    document_id: Identifier


class CVEdit(Versioned):
    action: Literal["edit", "add", "remove", "restore"] = "edit"
    run_id: Identifier
    line_id: Identifier = Field(description="For add, the entry number or competencies.")
    words: Line | None = Field(max_length=800, description="Null puts the original words back.")


@operation(
    "GET /applications/{application_id}/cv/preview", access=OWNER, tags=["preparation"], mcp=False
)
def cv_preview(ws: WS, application_id: str, query: Q[CVQuery], request: Request) -> CVPreview:
    """Preview exactly what a CV run shares, before adding your wish."""
    return writing.preview(ws, application_id, query, request)


@operation(
    "POST /applications/{application_id}/cv/preview", access=OWNER, tags=["preparation"], mcp=False
)
def cv_preview_wish(ws: WS, application_id: str, body: CVWish, request: Request) -> CVPreview:
    """Preview the complete request with the wish kept out of the URL."""
    return writing.preview(ws, application_id, body, request, body.wish, body.in_short)


@operation(
    "POST /applications/{application_id}/cv",
    access=OWNER,
    status=202,
    tags=["preparation"],
    mcp=False,
)
async def cv_start(ws: WS, application_id: str, body: CVStart, request: Request) -> CVRun:
    """Write the whole CV for this job with one request. Read the draft before using it."""
    return await writing.start(ws, application_id, body, request)


@operation("GET /applications/{application_id}/cv", access=OWNER, tags=["preparation"], mcp=False)
def cv_latest(ws: WS, application_id: str) -> CVRun | None:
    """Read the latest CV run for this application."""
    return writing.latest(ws, application_id)


@operation(
    "POST /applications/{application_id}/cv/reopen", access=OWNER, tags=["preparation"], mcp=False
)
def cv_reopen(ws: WS, application_id: str, body: CVReopen, request: Request) -> CVRun:
    """Open a copy of the current CV for local edits, or return the draft that waits."""
    return writing.reopen(ws, application_id, body, request)


@operation(
    "POST /applications/{application_id}/cv/line", access=OWNER, tags=["preparation"], mcp=False
)
async def cv_edit(ws: WS, application_id: str, body: CVEdit, request: Request) -> CVRun:
    """Change one line and print the revised draft locally."""
    return await writing.edit_line(ws, application_id, body, request)


@operation(
    "POST /applications/{application_id}/cv/stop", access=OWNER, tags=["preparation"], mcp=False
)
def cv_stop(ws: WS, application_id: str, body: CVRunId, request: Request) -> CVRun:
    """Stop the named CV run."""
    return writing.stop(ws, application_id, body, request)


@operation(
    "POST /applications/{application_id}/cv/change",
    access=OWNER,
    status=202,
    tags=["preparation"],
    mcp=False,
)
async def cv_change(ws: WS, application_id: str, body: CVRunId, request: Request) -> CVRun:
    """Make another PDF from the same checked facts without calling AI."""
    return await writing.start(ws, application_id, body, request)
