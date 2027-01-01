"""Operations of the Profile, career entries, highlights, templates and the career import.

An agent reads the profile, a career summary and the templates in workspace_context,
whole entries with career_get, and writes in batches (career_save, highlights_save).
The one-record routes stay on REST for the dashboard and scripts; the career import
is the owner's (an agent reads a CV itself and saves what it finds). Only the owner
verifies facts and sets their visibility.
"""

from fastapi import Request

from ...assistant import cv_contacts, cv_run
from ...career import (
    CareerImport,
    EntryCreate,
    EntryUpdate,
    HighlightCreate,
    HighlightUpdate,
    ImportPreview,
    ProfileUpdate,
    TemplateCreate,
    TemplateUpdate,
    models,
    profile_organization,
)
from ...career.background import view
from ...career.cv_read import Preview
from ...career.entries import waiting
from ...career.models import (
    CareerRead,
    CareerReview,
    CareerSave,
    EntryQuery,
    HighlightQuery,
    HighlightsSave,
    TemplateQuery,
    TemplateSave,
)
from ...jobs.judging.person import person
from ..responses import (
    Background,
    BatchResult,
    CareerBatch,
    CareerEntry,
    CareerPage,
    Deleted,
    Highlight,
    HighlightPage,
    ImportPreviewResult,
    ImportResult,
    Profile,
    ProfilePhoto,
    ReviewResult,
    Template,
    TemplatePage,
)
from .core import Version
from .operation import DESTRUCTIVE, OWNER, WRITE, WS, Q, operation


@operation("GET /career/profile", tags=["career"], mcp="workspace_context")
def profile_get(ws: WS) -> Profile:
    """Read the profile and its version."""
    return ws.career.get_profile()


@operation("PATCH /career/profile", access=WRITE, tags=["career"])
def profile_update(ws: WS, body: ProfileUpdate) -> Profile:
    """Edit the profile, with its version.

    Headline, summary, links and metadata; omitted fields stay. Name, email, phone and
    location are owner only: the owner changes them in the dashboard.
    """
    return ws.career.update_profile(body)


@operation("GET /career/photo", access=OWNER, tags=["career"])
def photo_get(ws: WS) -> ProfilePhoto:
    """Read the current CV photo and its version."""
    return ws.career.get_photo()


@operation("PUT /career/photo", access=OWNER, tags=["career"])
def photo_save(ws: WS, body: models.PhotoUpdate) -> ProfilePhoto:
    """Save a cropped 512 by 512 PNG as base64 for local CV printing."""
    return ws.career.change_photo(body.expected_version, body.png)


@operation("DELETE /career/photo", access=DESTRUCTIVE, tags=["career"])
def photo_delete(ws: WS, expected_version: Version) -> ProfilePhoto:
    """Remove the Profile photo. Existing CVs and backups keep their copies."""
    return ws.career.change_photo(expected_version, None)


@operation("GET /career/batch", tags=["career"])
def career_get(ws: WS, query: Q[CareerRead]) -> CareerBatch:
    """Read up to 50 career entries in full, with highlights and files.

    By ids, or the entries matching q and kind. Entries and highlights the owner hid are
    left out for an agent token.
    """
    return ws.career.read_career(query)


@operation("POST /career/batch", access=WRITE, tags=["career"])
def career_save(ws: WS, body: CareerSave) -> BatchResult:
    """Add or update up to 50 career entries.

    An item with career_id and expected_version updates; without, adds. Facts come from the
    owner, never from a job posting. Owner only: the title, organization, dates, skills or
    narrative of a verified entry.
    """
    return ws.career.save_career(body)


@operation("GET /career/entries", tags=["career"], mcp="career_get")
def career_list(ws: WS, query: Q[EntryQuery]) -> CareerPage:
    """Search career entries by q and kind; summary=false returns full records."""
    return ws.career.list_entries(**query.model_dump())


@operation("GET /career/background", access=OWNER, tags=["owner"], mcp=False)
def career_background(ws: WS) -> Background:
    """Read Profile as a job is compared with it: years counted, without your name, contacts, employers and schools.

    ``beside`` has what else job checks send of you.
    """
    with ws.db.connect() as conn:
        conn.execute("BEGIN")
        beside = person(conn, preview=True)
        return view(conn) | {
            "person_version": beside.pop("person_version"),
            "facts": beside.pop("facts"),
            "beside": beside,
            "waiting": waiting(conn),
        }


@operation("POST /career/entries", access=WRITE, status=201, tags=["career"], mcp="career_save")
def career_create(ws: WS, body: EntryCreate) -> CareerEntry:
    """Add a career entry."""
    return ws.career.create_entry(body)


@operation("PATCH /career/entries/{career_id}", access=WRITE, tags=["career"], mcp="career_save")
def career_update(ws: WS, career_id: str, body: EntryUpdate) -> CareerEntry:
    """Edit a career entry, with its version; dates=null clears the dates."""
    return ws.career.update_entry(career_id, body)


@operation("DELETE /career/entries/{career_id}", access=DESTRUCTIVE, tags=["career"])
def career_delete(ws: WS, career_id: str, expected_version: Version) -> Deleted:
    """Delete a career entry permanently, with its highlights and files.

    Only on the owner's explicit request; document revisions are unchanged.
    """
    return ws.career.delete_entry(career_id, expected_version)


@operation("POST /career/entries/join", access=OWNER, status=201, tags=["career"])
def career_join(ws: WS, body: models.JobProjects) -> CareerEntry:
    """Make one job of several entries.

    Each entry becomes a project under the new job, with its new title, and keeps its lines,
    skills and files.
    """
    return profile_organization.join(ws, body)


@operation("POST /career/entries/{career_id}/join/undo", access=OWNER, tags=["career"])
def career_join_undo(ws: WS, career_id: str) -> dict[str, bool]:
    """Turn the projects of the job made last back into jobs if nothing changed since."""
    return profile_organization.undo_join(ws, career_id)


@operation("POST /career/highlights/batch", access=WRITE, tags=["highlights"])
def highlights_save(ws: WS, body: HighlightsSave) -> BatchResult:
    """Add or update up to 100 highlights.

    Reusable wording on a career entry (career_id). highlight_id with expected_version
    updates. Owner only: approved or always_include true, and withdrawing an approved
    one or changing its text or entry.
    """
    return ws.career.save_highlights(body)


@operation("GET /career/highlights", tags=["highlights"], mcp="career_get")
def highlights_list(ws: WS, query: Q[HighlightQuery]) -> HighlightPage:
    """Search highlights by entry (career_id), approval or text (q)."""
    return ws.career.list_highlights(**query.model_dump())


@operation(
    "POST /career/highlights", access=WRITE, status=201, tags=["highlights"], mcp="highlights_save"
)
def highlights_create(ws: WS, body: HighlightCreate) -> Highlight:
    """Add a highlight; not approved by default."""
    return ws.career.create_highlight(body)


@operation(
    "PATCH /career/highlights/{highlight_id}",
    access=WRITE,
    tags=["highlights"],
    mcp="highlights_save",
)
def highlights_update(ws: WS, highlight_id: str, body: HighlightUpdate) -> Highlight:
    """Edit or approve a highlight, with its version."""
    return ws.career.update_highlight(highlight_id, body)


class DeletedHighlight(Deleted):
    """The owner can restore the open questions with the line."""

    cv_questions: list[models.SavedQuestion]


@operation("DELETE /career/highlights/{highlight_id}", access=DESTRUCTIVE, tags=["highlights"])
def highlights_delete(ws: WS, highlight_id: str, expected_version: Version) -> DeletedHighlight:
    """Delete a highlight permanently.

    With its version; document revisions keep the ids they cite.
    """
    return ws.career.delete_highlight(highlight_id, expected_version)


@operation("GET /templates", tags=["templates"], mcp="workspace_context")
def templates_list(ws: WS, query: Q[TemplateQuery]) -> TemplatePage:
    """List templates by kind or q; summary=false adds TeX, guidance and rules."""
    return ws.career.list_templates(**query.model_dump())


@operation("POST /templates/save", access=WRITE, tags=["templates"])
def templates_save(ws: WS, body: TemplateSave) -> Template:
    """Add a template, or update one (template_id, expected_version).

    TeX source, guidance, limits (rules) and is_default; the first of a kind is the default.
    """
    return ws.career.save_template(body)


@operation("POST /templates", access=WRITE, status=201, tags=["templates"], mcp="templates_save")
def templates_create(ws: WS, body: TemplateCreate) -> Template:
    """Add a template."""
    return ws.career.create_template(body)


@operation("GET /templates/{template_id}", tags=["templates"])
def templates_get(ws: WS, template_id: str) -> Template:
    """Read a template: TeX source, guidance, limits and its files.

    Compile CV and letter from it on your machine.
    """
    template = ws.career.get_template(template_id)
    files = ws.documents.list_files(owner_type="template", owner_id=template_id, limit=200)
    return template | {"files": files["items"]}


@operation("PATCH /templates/{template_id}", access=WRITE, tags=["templates"], mcp="templates_save")
def templates_update(ws: WS, template_id: str, body: TemplateUpdate) -> Template:
    """Edit a template, with its version."""
    return ws.career.update_template(template_id, body)


@operation("DELETE /templates/{template_id}", access=DESTRUCTIVE, tags=["templates"])
def templates_delete(ws: WS, template_id: str, expected_version: Version) -> Deleted:
    """Delete a template permanently, with its files.

    Only on the owner's explicit request; document revisions are unchanged.
    """
    return ws.career.delete_template(template_id, expected_version)


@operation("POST /career/import/prepare", access=OWNER, tags=["owner"], mcp=False)
def career_prepare_import(ws: WS, body: cv_contacts.CVSource) -> cv_contacts.CVShare:
    """Find contact details locally and show the lines an agent may read."""
    return cv_contacts.prepare(ws, body)[0]


@operation("POST /career/import/read", access=OWNER, tags=["owner"], mcp=False)
async def career_read_import(ws: WS, request: Request, body: cv_run.CVRead) -> Preview:
    """Send this CV once with the login shown by GET /ai and preview it without saving."""
    return await cv_run.read(ws, request, body)


@operation("POST /career/import/preview", access=OWNER, tags=["owner"])
def career_preview_import(ws: WS, body: ImportPreview) -> ImportPreviewResult:
    """Preview a career import (owner only).

    Parses JSON or plain text into entries and profile fields without storing anything.
    """
    return ws.career.preview_import(body)


@operation("PATCH /career/review", access=OWNER, tags=["owner"])
def career_review(ws: WS, body: CareerReview) -> ReviewResult:
    """Verify career entries and highlights, set their visibility (owner only).

    Up to 200 items in one transaction: a refused item changes nothing. Verifying a highlight approves it.
    """
    return ws.career.review_facts(body)


@operation("POST /career/import", access=OWNER, status=201, tags=["owner"])
def career_import(ws: WS, body: CareerImport) -> ImportResult:
    """Import previewed career entries (owner only).

    Save unverified entries and their selected highlights together with any versioned
    profile changes. An entry's idempotency key covers its highlights too.
    """
    return ws.career.import_entries(body)
