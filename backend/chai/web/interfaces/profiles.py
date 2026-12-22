"""Only the owner can release a company name. Reading uses jobs_employer."""

import asyncio
from typing import Literal

from fastapi import Request
from pydantic import BaseModel, Field, model_validator

from ...ai_runs import Effort
from ...assistant.cv_run import require_local
from ...errors import DomainError
from ...models import Harness, Identifier, Input
from ...street import lookups
from .operation import OWNER, WS, operation


class LookupPreview(BaseModel):
    """The next question. An empty company list means nothing is due."""

    sent: str
    notice: str | None = Field(
        description="Show beside the question and again when asking permission."
    )
    digest: str
    provider: Harness | None
    model: str | None
    effort: Effort | None
    allowed: Harness | None
    allowed_account: str | None = Field(
        description="Only in Settings, when the last sign-in check matches the permission."
    )
    remaining: int
    available: bool
    companies: int
    running: Literal["company", "another", "waiting", "another_waiting", "busy"] | None = Field(
        description="company or waiting: this employer, or any in Settings. "
        "busy: a chat searches the web."
    )
    code: str | None


class LookupChange(Input):
    """Only allow needs a harness and the account seen at sign-in."""

    action: Literal["allow", "stop", "check", "delete"]
    digest: str = Field(pattern=r"^[a-f0-9]{64}\.[a-f0-9]{64}$")
    provider: Harness | None = None
    notice: str | None = Field(
        default=None,
        max_length=200,
        description="For allow, return the notice shown with this preview.",
    )
    account: str | None = Field(
        default=None,
        max_length=500,
        pattern=r"\S",
        description="Required for allow. Explicit null means the harness showed no account.",
    )
    login_version: str | None = Field(
        default=None,
        pattern="^[0-9a-f]{64}$",
        description="Required for allow. Send the login_version shown with the account, or null.",
    )
    job_id: Identifier | None = None
    expected_version: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check_target(self):
        """Require one job for a check or deletion and an explicit account decision for a grant."""
        if (self.action in ("check", "delete")) != bool(self.job_id):
            raise ValueError("Choose a job for a check or deletion.")
        if self.action == "allow" and not (self.provider and "account" in self.model_fields_set):
            raise ValueError("Choose a harness and give the account shown, or null if unnamed.")
        if self.action == "allow" and "login_version" not in self.model_fields_set:
            raise DomainError(422, "validation", "Reload the page and check the sign-in again.")
        return self


@operation("GET /profiles", access=OWNER, tags=["owner"])
def profiles_get(
    ws: WS, request: Request, provider: Harness | None = None, job_id: Identifier | None = None
) -> LookupPreview:
    """Preview company searches.

    Choose a provider before allowing automatic searches. Name a job for one company.
    The harness uses its search service and may pass search words to other sites.
    """
    return lookups.preview(ws, request, provider, job_id)


@operation("POST /profiles", access=OWNER, tags=["owner"])
async def profiles_change(ws: WS, request: Request, body: LookupChange) -> LookupPreview:
    """Allow, stop, check or delete.

    Allow covers future fits, ten companies per day. Stop withdraws permission.
    Check asks once outside that limit. Delete removes results for this name across
    all cities and boards and stops automatic searches for that name.
    """
    if body.action in ("allow", "check"):
        require_local(request)
    await asyncio.to_thread(lookups.change, ws, request, body)
    ws.lookup_wake.set()
    return await asyncio.to_thread(lookups.preview, ws, request, None, body.job_id)
