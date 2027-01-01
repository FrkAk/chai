"""Operations of collection: sources, the switch, providers, runs and fetches (tasks).

An agent uses sources_list/get/save/delete/run and collection_get/update; the
one-record and operator routes stay on REST for the dashboard and scripts.
"""

from fastapi import Request
from pydantic import Field

from ...assistant import search_run
from ...assistant.cv_run import CVPermission
from ...career.preferences import Circle
from ...jobs.discovery import (
    CollectionWrite,
    SourceBulk,
    SourceCreate,
    SourcePatch,
    SourceRun,
    SourceTest,
    offers,
)
from ...jobs.discovery.directory import SourceDirectory
from ...jobs.discovery.managed import ConfirmedSelection
from ...jobs.discovery.models import (
    CollectionQuery,
    CollectionRunQuery,
    ProviderUpdate,
    SitemapTest,
    SourceQuery,
    SourceRunInput,
    SourcesSave,
)
from ...jobs.discovery.selection import (
    Geography,
    SelectionConfirm,
    SelectionReview,
    SelectionState,
    SelectionUpdate,
)
from ...models import Identifier, Input
from ..responses import (
    BatchResult,
    Collection,
    CollectionRun,
    CollectionRunPage,
    Deleted,
    Provider,
    ProviderList,
    SearchCity,
    SearchProposal,
    SearchProposalPreview,
    SitemapPreviewResult,
    Source,
    SourceDetail,
    SourcePage,
    SourcePreviewResult,
    SourceSchemas,
    Task,
)
from .core import Version
from .operation import DESTRUCTIVE, OWNER, WRITE, WS, Q, operation


class SearchProposalStart(CVPermission):
    digest: str = Field(pattern="^[0-9a-f]{64}$", description="From the preview they allowed.")


class SearchProposalEnd(Input):
    proposal_id: Identifier


@operation("GET /collection", tags=["collection"])
def collection_get(ws: WS, query: Q[CollectionQuery]) -> Collection:
    """Read the collection switch, its version, counts and failing sources.

    include: kinds (source kinds and config fields), providers (limits, cooldowns), fetches
    (running, queued, failed).
    """
    return ws.discovery.read_collection(query)


@operation("PATCH /collection", access=WRITE, open_world=True, tags=["collection"])
def collection_update(ws: WS, body: CollectionWrite) -> Collection:
    """Turn scheduled collection on or off, stop or retry fetches.

    With the collection's version; results has one result per cancel and retry.
    """
    return ws.discovery.update_collection(body)


@operation("GET /providers", tags=["collection"], mcp="collection_get")
def providers_list(ws: WS) -> ProviderList:
    """List providers with their HTTP limits and the shared window and cooldown."""
    return ws.discovery.list_providers()


@operation("PATCH /providers/{provider_id}", access=OWNER, tags=["collection"])
def providers_update(ws: WS, provider_id: str, body: ProviderUpdate) -> Provider:
    """Edit a provider's HTTP policy, with its version."""
    return ws.discovery.update_provider(provider_id, body.patch(), body.clear_cooldown)


@operation("GET /collection/runs", tags=["collection"], mcp="sources_get")
def collection_runs_list(ws: WS, query: Q[CollectionRunQuery]) -> CollectionRunPage:
    """List collection runs by source or state."""
    return ws.discovery.list_runs(**query.model_dump())


@operation(
    "POST /collection/runs/{run_id}/cancel",
    access=WRITE,
    tags=["collection"],
    mcp="collection_update",
)
def collection_runs_cancel(ws: WS, run_id: str) -> CollectionRun:
    """Stop a collection run; jobs already archived stay."""
    return ws.discovery.cancel_run(run_id)


@operation("GET /sources/schemas", tags=["sources"], mcp="collection_get")
def sources_schemas(ws: WS) -> SourceSchemas:
    """Describe the fields, schedules and run options of each source kind."""
    return ws.discovery.source_schemas()


@operation("GET /sources/directory", access=OWNER, tags=["sources"])
def sources_directory(ws: WS) -> SourceDirectory:
    """List reviewed source options and suggested schedules.

    Reading these options contacts no site and saves no sources.
    """
    return ws.discovery.source_directory()


class DirectoryDistances(Input):
    """Cities and distances to look up in the local directory."""

    circles: list[Circle] = Field(min_length=1, max_length=20)


class NearbyOffices(Geography):
    """The centres and the offices that fall within their distances."""

    centres: list[SearchCity]


@operation("POST /sources/directory/places", access=OWNER, tags=["sources"])
def source_selection_places(ws: WS, body: DirectoryDistances) -> NearbyOffices:
    """Find reviewed offices and nationwide sources near the chosen cities."""
    return ws.discovery.directory_places(body.circles)


@operation("GET /sources/directory/selection", access=OWNER, tags=["sources"])
def source_selection_get(ws: WS) -> ConfirmedSelection:
    """Read the saved directory selection, the confirmed scope and current versions.

    Before the first save, selection is null and version is zero. confirmed is null
    before a choice takes effect and after a restore.
    """
    return ws.discovery.source_selection()


@operation("PUT /sources/directory/selection", access=OWNER, tags=["sources"])
def source_selection_update(ws: WS, body: SelectionUpdate) -> SelectionState:
    """Save directory choices without starting collection.

    Send the directory revision, generation and selection version you read. An
    empty kinds list selects none. A narrower choice stops the sources it leaves out and
    rechecks those whose jobs change. Start, updates or confirmation can add sources.
    """
    return ws.discovery.save_source_selection(body)


@operation("POST /sources/directory/review", access=OWNER, tags=["sources"])
def source_selection_review(ws: WS, body: SelectionUpdate) -> SelectionReview:
    """Look over a choice of Reviewed sources without saving or starting collection.

    Exclusions take precedence. Manual sources may overlap even if paused or filtered.
    Each item says what confirming would do to its watch. The review grants no permission
    to collect.
    """
    return ws.discovery.review_source_confirmation(body)


@operation("POST /sources/directory/confirm", access=OWNER, tags=["sources"])
def source_selection_confirm(ws: WS, body: SelectionConfirm) -> ConfirmedSelection:
    """Confirm and save Reviewed sources. First checks wait for Start in a new workspace.

    Send the reviewed choices with the review's expected_confirmation_version and
    review_digest. If anything changed, nothing is saved: review again. During a pause the
    checks wait. After a restore, recovery_complete comes first (recovery_required).
    """
    return ws.discovery.confirm_source_selection(
        body,
        expected_confirmation_version=body.expected_confirmation_version,
        review_digest=body.review_digest,
    )


@operation("GET /sources", tags=["sources"])
def sources_list(ws: WS, query: Q[SourceQuery]) -> SourcePage:
    """List sources with schedule, last outcome and job counts.

    Counts: found, shortlisted, applied, replied. sources_get has a source's recent checks.
    """
    return ws.discovery.list_sources(**query.model_dump())


@operation("POST /sources/batch", access=WRITE, open_world=True, tags=["sources"])
def sources_save(ws: WS, body: SourcesSave) -> BatchResult:
    """Save up to 50 sources (saved searches, company boards, feeds).

    source_id with expected_version updates. A new source is paused unless enabled true.
    An agent's feed or careers page waits, paused, until the owner starts it.
    """
    return ws.discovery.save_sources(body)


@operation("POST /sources/run", access=WRITE, open_world=True, tags=["sources"])
def sources_run(ws: WS, body: SourceRunInput) -> SourcePreviewResult | Task:
    """Fetch a saved source now, or preview (preview true) what a source would collect.

    Preview a saved source (source_id) or an unsaved one (url, kind, config); nothing is
    stored. An agent cannot preview a feed or careers page.
    """
    return ws.discovery.run_source(body)


@operation("POST /sources/sitemap/preview", access=OWNER, open_world=True, tags=["sources"])
def sources_sitemap_preview(ws: WS, body: SitemapTest) -> SitemapPreviewResult:
    """Preview a careers sitemap without saving jobs or a source.

    Check robots.txt and up to three same-site pages for structured job postings.
    """
    return ws.discovery.preview_sitemap(body)


@operation("POST /sources/preview", open_world=True, tags=["sources"], mcp="sources_run")
def sources_preview(ws: WS, body: SourceTest) -> SourcePreviewResult:
    """Preview a source without storing jobs, through the provider gate."""
    return ws.discovery.preview_source(body)


@operation(
    "POST /sources",
    access=WRITE,
    status=201,
    open_world=True,
    tags=["sources"],
    mcp="sources_save",
)
def sources_create(ws: WS, body: SourceCreate) -> Source:
    """Save a source; paused by default."""
    return ws.discovery.create_source(body)


@operation("POST /sources/bulk", access=DESTRUCTIVE, open_world=True, tags=["sources"])
def sources_bulk(ws: WS, body: SourceBulk) -> BatchResult:
    """Enable, pause, run, configure or delete selected sources, one result each."""
    return ws.discovery.bulk_sources(body)


@operation("GET /sources/proposal/preview", access=OWNER, tags=["sources"])
def search_proposal_preview(ws: WS, request: Request) -> SearchProposalPreview:
    """Read exactly what a request for searches would send to an agent.

    The lines of I look for and I rule out, languages, titles and skills, without the profile's
    name, email, phone and links. A title loses years and an employer named after "at",
    "bei" or a mark. Other names stay in.
    """
    return search_run.preview(ws, request)


@operation("POST /sources/proposal", access=OWNER, status=202, tags=["sources"])
async def search_proposal_start(
    ws: WS, body: SearchProposalStart, request: Request
) -> SearchProposal:
    """Let one signed-in harness propose three to five searches, once.

    The same digest never starts a second run. Nothing is searched: add the searches the
    person ticks with sources_save, then close the proposal.
    """
    return await search_run.start(ws, request, body)


@operation("GET /sources/proposal", access=OWNER, tags=["sources"])
def search_proposal_get(ws: WS) -> SearchProposal | None:
    """Read the last proposed searches, or null before the first."""
    return search_run.latest(ws)


@operation("POST /sources/proposal/stop", access=OWNER, tags=["sources"])
def search_proposal_stop(ws: WS, body: SearchProposalEnd, request: Request) -> SearchProposal:
    """Stop the named run."""
    return search_run.stop(ws, request, body)


@operation("POST /sources/proposal/close", access=OWNER, tags=["sources"])
def search_proposal_close(ws: WS, body: SearchProposalEnd, request: Request) -> SearchProposal:
    """Forget the proposed searches once the person decided. Saved sources stay."""
    return search_run.close(ws, request, body)


@operation("GET /sources/company-offer", access=OWNER, tags=["sources"])
def company_offer(ws: WS, query: Q[offers.CompanyQuery]) -> offers.CompanyOffer | None:
    """Suggest one company behind a recent job without visiting its site."""
    return offers.read(ws.discovery, query.job_id)


@operation("POST /sources/company-offer", access=OWNER, open_world=True, tags=["sources"])
def company_decide(ws: WS, body: offers.CompanyChoice, request: Request) -> Source | None:
    """Decline this company or check its list and follow it."""
    return offers.decide(ws.discovery, body, request)


@operation("GET /sources/{source_id}", tags=["sources"])
def sources_get(ws: WS, source_id: str) -> SourceDetail:
    """Read a source: its configuration, version and latest checks with their errors."""
    return ws.discovery.read_source(source_id)


@operation(
    "PATCH /sources/{source_id}",
    access=WRITE,
    open_world=True,
    tags=["sources"],
    mcp="sources_save",
)
def sources_update(ws: WS, source_id: str, body: SourcePatch) -> Source:
    """Edit or pause a source, with its version."""
    return ws.discovery.update_source(source_id, body)


@operation("DELETE /sources/{source_id}", access=DESTRUCTIVE, tags=["sources"])
def sources_delete(ws: WS, source_id: str, expected_version: Version) -> Deleted:
    """Delete a source permanently; archived jobs and their history stay."""
    return ws.discovery.delete_source(source_id, expected_version)


@operation(
    "POST /sources/{source_id}/run",
    access=WRITE,
    open_world=True,
    tags=["sources"],
    mcp="sources_run",
)
def sources_run_one(ws: WS, source_id: str, body: SourceRun) -> Task:
    """Run a source now, with its version and optional one-time overrides."""
    return ws.discovery.queue_collection(
        source_id, expected_version=body.expected_version, overrides=body.overrides
    )


@operation(
    "POST /tasks/{task_id}/retry",
    access=WRITE,
    open_world=True,
    tags=["collection"],
    mcp="collection_update",
)
def tasks_retry(ws: WS, task_id: str) -> Task:
    """Retry a failed or cancelled fetch with its frozen inputs."""
    return ws.discovery.retry_task(task_id)
