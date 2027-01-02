"""Only the owner can release a company name. Reading uses jobs_employer."""

import asyncio
from typing import Literal

from fastapi import Request
from pydantic import BaseModel, Field, model_validator

from ...assistant.cv_run import require_local
from ...models import Harness, Identifier, Input
from ...street import lookups
from .operation import OWNER, WS, operation


class LookupPreview(BaseModel):
    """The switch. For a job whose company chai can look up, also the exact question."""

    on: bool = Field(description="Whether opening a job marked Fits can start a search.")
    remaining: int = Field(description="Searches left in these 24 hours that start that way.")
    sent: str | None = None
    digest: str | None = None
    due: bool = Field(
        default=False,
        description="Opening this job starts a search, if its harness is allowed and has plan left.",
    )
    running: Literal["company", "another", "waiting", "another_waiting", "busy"] | None = Field(
        default=None,
        description="company or waiting: this employer. busy: a chat searches the web.",
    )
    code: str | None = Field(
        default=None, description="Why the last search for this employer found nothing."
    )


class LookupChange(Input):
    """Turn the switch without a job. The rest is for one company, with the preview of its job."""

    action: Literal["on", "off", "open", "check", "delete"]
    job_id: Identifier | None = None
    digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    expected_version: int | None = Field(default=None, ge=0)
    provider: Harness | None = Field(default=None, description="Required for open and check.")
    account: str | None = Field(default=None, max_length=500, pattern=r"\S")
    login_version: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def check_target(self):
        """Require what each action needs. An account left out is a mistake, null is not."""
        if (self.action not in ("on", "off")) != bool(self.job_id and self.digest):
            raise ValueError("Send a job and its digest, except to turn the searches on or off.")
        if self.action in ("open", "check") and not (
            self.provider and {"account", "login_version"} <= self.model_fields_set
        ):
            raise ValueError("Send the harness, its account and its login_version.")
        return self


@operation("GET /profiles", access=OWNER, tags=["owner"])
def profiles_get(ws: WS, request: Request, job_id: Identifier | None = None) -> LookupPreview:
    """Preview company searches.

    Name a job for the question about its company. The harness uses its search service and may
    pass search words to other sites.
    """
    return lookups.preview(ws, request, job_id)


@operation("POST /profiles", access=OWNER, tags=["owner"])
async def profiles_change(ws: WS, request: Request, body: LookupChange) -> LookupPreview:
    """Look up a company, forget it, or turn these searches on or off.

    Open, for a job the owner opened, starts only what the preview calls due: ten companies in 24
    hours. Check asks outside that limit. Both need the yes for the harness. Off also ends a
    search. After delete none for this name starts by itself.
    """
    if body.action in ("open", "check"):
        require_local(request)
    await asyncio.to_thread(lookups.change, ws, request, body)
    ws.lookup_wake.set()
    return await asyncio.to_thread(lookups.preview, ws, request, body.job_id)
