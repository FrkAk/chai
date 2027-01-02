"""The owner's Profile conversation and decisions, without access from agent keys."""

from typing import Literal

from fastapi import Request
from pydantic import BaseModel, Field, StrictBool

from ...ai_runs import Effort
from ...assistant.cv_contacts import CVSource
from ...career import profile_decisions, profile_organization
from ...career.models import CareerDates, EntryKind
from ...career.preferences import PreferenceItem
from ...career.profile_changes import Quote
from ...career.profile_decisions import Choice
from ...desk import profile_chat
from ...models import Harness, Input
from ..responses import ChatStarted, Deleted
from .chat import follow
from .operation import OWNER, WS, operation

CHAT = "/career/chat"
ANSWER = CHAT + "/{message_id}"


class ComparisonCV(CVSource):
    """The same numbered copy approved for one CV reading."""

    sent: str = Field(min_length=1, max_length=800000)


class ProfileQuestion(Input):
    cv: ComparisonCV | None = None
    group_skills: StrictBool = Field(default_factory=bool)
    expected_version: int = Field(ge=0)
    provider: Harness
    text: str = Field(min_length=1, max_length=20_000)


class ProfileSend(ProfileQuestion):
    digest: str = Field(pattern="^[0-9a-f]{64}$")
    account: str | dict[str, str | None]


class ProfilePreview(BaseModel):
    account: str | dict[str, str | None] | None
    maker: str | None
    model: str
    effort: Effort | None
    unchecked: int
    sent: str
    continues: bool = Field(
        description="The harness has the earlier part of this talk, so only what is new goes."
    )
    digest: str
    allowed: bool = Field(description="The owner allowed this harness with this account.")
    code: str | None
    message: str | None = Field(description="What helps if code says that nothing can go now.")


class ProfileProposal(BaseModel):
    status: Literal["pending", "skipped", "saved", "undone", "expired"]
    quotes: list[Quote]


class OrganizationSummary(ProfileProposal):
    entries: int
    facts: int
    skills: int
    hide: int


class ProfileMessage(BaseModel):
    organization: OrganizationSummary | None = None
    id: str
    number: int
    by: Literal["person", "chai"]
    created_at: str
    provider: Harness
    model: str
    text: str
    changes: list[ProfileProposal]
    state: Literal["writing", "complete", "stopped", "failed"]
    delivered: bool | None
    code: str | None
    message: str | None = None


class ProfileConversation(BaseModel):
    version: int
    messages: list[ProfileMessage]
    new_talk: int | None = Field(
        description="The number of the message that began the harness's talk, if others stand above."
    )


class ProposalIndex(Input):
    index: int = Field(ge=0, strict=True, description="Zero-based change in the answer.")


class ProfileEdits(ProposalIndex):
    edits: list[Choice] | None = None


class ProfileSave(ProfileEdits):
    digest: str = Field(pattern="^[0-9a-f]{64}$")


class ProfileTarget(BaseModel):
    kind: Literal["entry", "fact", "skill", "language", "wish"]
    id: str
    index: int | None
    parent_id: str | None


class ProfileFact(BaseModel):
    text: str
    visibility: str
    approved: bool
    always_include: bool


class ProfileParent(BaseModel):
    kind: EntryKind
    title: str
    organization: str
    narrative: str
    place: str | None
    dates: CareerDates | None
    skills: list[str]
    facts: dict[str, ProfileFact]
    files: dict[str, str]


class ProfileWishes(BaseModel):
    items: list[PreferenceItem]


class ProfileBefore(BaseModel):
    entries: dict[str, ProfileParent]
    sections: dict[str, ProfileWishes]


class ProfileReplacement(Choice):
    options: list[str] | None = None
    always_include: bool | None = None


class ProfileSkillGroup(BaseModel):
    heading: str
    destination: str | None
    skills: list[str]


class ProfileComparison(BaseModel):
    message_id: str
    index: int
    before: ProfileBefore
    labels: list[str] = Field(alias="from")
    targets: dict[str, ProfileTarget]
    into: list[ProfileReplacement]
    skill_groups: list[ProfileSkillGroup]
    digest: str


@operation(f"GET {CHAT}", access=OWNER, tags=["career"])
def profile_chat_read(ws: WS, request: Request) -> ProfileConversation:
    """Read the conversation on Profile and the status of each proposal."""
    return profile_chat.read(ws, request)


@operation(f"POST {CHAT}/preview", access=OWNER, tags=["career"])
async def profile_chat_preview(ws: WS, body: ProfileQuestion, request: Request) -> ProfilePreview:
    """See the text chai sends with a Profile message, and the account."""
    return await profile_chat.preview(ws, body, request)


@operation(f"POST {CHAT}", access=OWNER, status=202, tags=["career"])
async def profile_chat_send(ws: WS, body: ProfileSend, request: Request) -> ChatStarted:
    """Send the previewed text with the harness the owner allowed."""
    return await profile_chat.send(ws, body, request)


@operation(f"GET {ANSWER}", access=OWNER, tags=["career"])
async def profile_chat_answer(ws: WS, message_id: str, request: Request) -> ProfileMessage:
    """Read one Profile answer. Accept application/x-ndjson to follow it."""
    return await follow(request, profile_chat.snapshot, ws, message_id)


@operation(f"POST {ANSWER}/stop", access=OWNER, tags=["career"])
def profile_chat_stop(
    ws: WS, message_id: str, expected_version: int, request: Request
) -> ProfileMessage:
    """Stop only the named Profile answer."""
    return profile_chat.stop(ws, message_id, expected_version, request)


@operation(f"DELETE {CHAT}", access=OWNER, tags=["career"])
def profile_chat_clear(ws: WS, expected_version: int, request: Request) -> Deleted:
    """Delete the Profile conversation, keeping saved facts."""
    return profile_chat.clear(ws, expected_version, request)


@operation(f"POST {ANSWER}/compare", access=OWNER, tags=["career"])
def profile_chat_compare(
    ws: WS, message_id: str, body: ProfileEdits, request: Request
) -> ProfileComparison:
    """Compare one proposed or edited change with the current profile."""
    return profile_decisions.compare(ws, request, message_id, body.index, body.edits)


@operation(f"POST {ANSWER}/save", access=OWNER, tags=["career"])
def profile_chat_save(
    ws: WS, message_id: str, body: ProfileSave, request: Request
) -> dict[str, bool]:
    """Save exactly the change just compared, including the same edits."""
    return profile_decisions.save(ws, request, message_id, body.index, body.digest, body.edits)


@operation(f"POST {ANSWER}/skip", access=OWNER, tags=["career"])
def profile_chat_skip(
    ws: WS, message_id: str, body: ProposalIndex, request: Request
) -> dict[str, bool]:
    """Leave out one proposal without changing the profile."""
    return profile_decisions.skip(ws, request, message_id, body.index)


@operation(f"POST {ANSWER}/undo", access=OWNER, tags=["career"])
def profile_chat_undo(
    ws: WS, message_id: str, body: ProposalIndex, request: Request
) -> dict[str, bool]:
    """Undo one saved change if its records are still as saved."""
    return profile_decisions.undo(ws, request, message_id, body.index)


class OrganizationSave(Input):
    digest: str = Field(pattern="^[0-9a-f]{64}$")
    omit: list[str] = Field(default_factory=list, max_length=650)


class ComparedJob(BaseModel):
    detail: str | None = None
    id: str
    title: str
    organization: str
    dates: CareerDates | None


class ComparedFact(ProfileFact):
    position: int
    proof: Quote | None = None
    warning: str | None = None
    web: bool = False


class ComparedEntry(ProfileParent):
    detail: str | None = None
    separate: bool
    job: ComparedJob | None
    work: dict[str, str]
    visibility: str
    verified: bool
    facts: dict[str, ComparedFact]


class ComparedRow(BaseModel):
    group: str | None = None
    key: str
    linked: bool
    before: ComparedEntry | None
    after: ComparedEntry


class OrganizationPlan(BaseModel):
    digest: str
    rows: list[ComparedRow]
    cv: bool
    pages: list[str]


ORGANIZATION = ANSWER + "/organization"


@operation(f"POST {ORGANIZATION}", access=OWNER, tags=["career"])
def profile_organization_compare(ws: WS, message_id: str, request: Request) -> OrganizationPlan:
    """Compare proposed entries with Profile without saving them."""
    return profile_organization.decide(ws, request, message_id)


@operation(f"POST {ORGANIZATION}/save", access=OWNER, tags=["career"])
def profile_organization_save(
    ws: WS, message_id: str, body: OrganizationSave, request: Request
) -> dict[str, bool]:
    """Save the compared entries together, except those left out."""
    return profile_organization.decide(ws, request, message_id, body.digest, body.omit)


@operation(f"POST {ORGANIZATION}/skip", access=OWNER, tags=["career"])
def profile_organization_skip(ws: WS, message_id: str, request: Request) -> dict[str, bool]:
    """Leave out the proposed changes to these entries."""
    return profile_organization.skip(ws, request, message_id)


@operation(f"POST {ORGANIZATION}/undo", access=OWNER, tags=["career"])
def profile_organization_undo(ws: WS, message_id: str, request: Request) -> dict[str, bool]:
    """Put back the entries saved together if they have not changed again."""
    return profile_organization.undo(ws, request, message_id)
