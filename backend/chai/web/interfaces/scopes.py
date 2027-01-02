"""What an agent token's scope and a device reach: operation names and transport operation ids.

Anything a scope does not list is refused with 403 scope: REST and transport routes by
``route_scope``, an application dependency, and MCP tool calls by ``require_scope``.
Destructive and owner-only operations are in no scope.
Matching tokens work over REST only.

A device signed in with a code is the owner away from the computer. What ``DEVICE`` and
``DEVICE_ACTIONS`` do not list is refused to it with 403 at_computer, a new operation too.
"""

import re

from fastapi import Request

from ...actors import current_actor
from ...errors import DomainError
from .operation import API_PREFIX, OWNER

SCOPES = {
    "interactive": frozenset(
        {
            # Every read but backups and exports.
            "workspace_context",
            "workspace_info",
            "changes_list",
            "stats_get",
            "skills_get",
            "jobs_list",
            "jobs_get",
            "jobs_employer",
            "jobs_resolve",
            "jobs_duplicates",
            "jobs_read",
            "timeline_get",
            "applications_list",
            "applications_get",
            "applications_read",
            "profile_get",
            "career_get",
            "career_list",
            "highlights_list",
            "templates_list",
            "templates_get",
            "collection_get",
            "providers_list",
            "collection_runs_list",
            "sources_schemas",
            "sources_list",
            "sources_preview",
            "sources_get",
            "documents_list",
            "documents_get",
            "documents_compare",
            "files_list",
            "files_download",
            "preferences_get",
            # Every write.
            "jobs_triage",
            "jobs_judge",
            "jobs_create",
            "jobs_update",
            "jobs_link",
            "jobs_distinct",
            "notes_create",
            "notes_update",
            "applications_create",
            "applications_update",
            "applications_change",
            "profile_update",
            "career_save",
            "career_create",
            "career_update",
            "highlights_save",
            "highlights_create",
            "highlights_update",
            "templates_save",
            "templates_create",
            "templates_update",
            "collection_update",
            "collection_runs_cancel",
            "sources_save",
            "sources_run",
            "sources_create",
            "sources_update",
            "sources_run_one",
            "tasks_retry",
            "documents_create",
            "documents_change_look",
            "files_upload",
            "preferences_update",
            "settings_update",
            # Transport routes.
            "capabilities_get",
            "examples_get",
            "skills_file",
            "files_content",
        }
    ),
    "discovery": frozenset(
        {
            "jobs_list",
            "jobs_get",
            "jobs_read",
            "jobs_resolve",
            "jobs_duplicates",
            "sources_list",
            "sources_get",
            "sources_schemas",
            "collection_get",
            "providers_list",
            "collection_runs_list",
            "sources_preview",
            "preferences_get",
            "jobs_create",
            "sources_run",
            "sources_run_one",
            "capabilities_get",
        }
    ),
    "matching": frozenset({"jobs_judge", "matching_next", "matching_report"}),
}

# Left out: what erases and has no Undo in the dashboard, keys, backups, the password,
# updates, the start at login, the devices themselves and all that allows or chooses a
# harness. A device starts every run with a harness the owner allowed at the computer.
DEVICE = frozenset(
    {
        "workspace_context",
        "workspace_info",
        "stats_get",
        "jobs_list",
        "jobs_read",
        "jobs_employer",
        "jobs_resolve",
        "jobs_duplicates",
        "jobs_create",
        "jobs_update",
        "jobs_keep",
        "jobs_distinct",
        "timeline_get",
        "notes_create",
        "notes_update",
        "applications_list",
        "applications_read",
        "applications_change",
        "profile_get",
        "profile_update",
        "photo_get",
        "career_list",
        "career_background",
        "career_create",
        "career_update",
        "career_join",
        "career_join_undo",
        "career_review",
        "career_prepare_import",
        "career_import",
        "career_import_file",
        "career_read_import",
        "highlights_list",
        "highlights_save",
        "highlights_create",
        "highlights_update",
        "highlights_delete",
        "templates_list",
        "templates_get",
        "templates_create",
        "templates_update",
        "documents_list",
        "documents_get",
        "documents_compare",
        "documents_create",
        "documents_change_look",
        "documents_use",
        "files_list",
        "files_upload",
        "files_content",
        "cv_latest",
        "cv_preview",
        "cv_preview_wish",
        "cv_start",
        "cv_change",
        "cv_reopen",
        "cv_edit",
        "cv_stop",
        "chat_read",
        "chat_search",
        "chat_preview",
        "chat_send",
        "chat_recheck",
        "chat_answer",
        "chat_stop",
        "chat_keep",
        "profile_chat_read",
        "profile_chat_preview",
        "profile_chat_send",
        "profile_chat_answer",
        "profile_chat_stop",
        "profile_chat_compare",
        "profile_chat_save",
        "profile_chat_skip",
        "profile_chat_undo",
        "profile_organization_compare",
        "profile_organization_save",
        "profile_organization_skip",
        "profile_organization_undo",
        "preferences_get",
        "preferences_update",
        "preferences_decide",
        "settings_update",
        "collection_get",
        "collection_update",
        "collection_runs_list",
        "collection_runs_cancel",
        "providers_list",
        "providers_update",
        "sources_schemas",
        "sources_directory",
        "sources_list",
        "sources_get",
        "sources_save",
        "sources_create",
        "sources_update",
        "sources_preview",
        "sources_sitemap_preview",
        "sources_run_one",
        "tasks_retry",
        "source_selection_places",
        "source_selection_get",
        "source_selection_update",
        "source_selection_review",
        "source_selection_confirm",
        "search_proposal_preview",
        "search_proposal_start",
        "search_proposal_get",
        "search_proposal_stop",
        "search_proposal_close",
        "company_offer",
        "company_decide",
        "profiles_get",
        "matching_get",
        "matching_daily_more",
        "matching_retry",
        "preparation_get",
        "ai_get",
        "ai_plan_get",
        "ai_usage",
        "automation_get",
        "auth_logout",
    }
)
# One address for several actions: those a device may send. The job checks name no action, so
# there it is the exact fields: an answer about the plan, the first start, and off or on again.
DEVICE_ACTIONS = {
    "jobs_bulk": ("shortlisted", "dismissed", "new"),
    "applications_bulk": ("close", "reopen"),
    "sources_bulk": ("enable", "pause", "run", "configure"),
    "profiles_change": ("open", "check"),
    "matching_update": (
        {"limit"},
        {"expected_version", "start"},
        {"expected_version", "enabled"},
    ),
}


def require_scope(name):
    """Refuse operation ``name`` to an agent token whose scope does not list it.

    An agent token without a known scope reaches nothing.
    """
    actor = current_actor()
    if actor.is_agent and name not in SCOPES.get(actor.scope, ()):
        raise DomainError(
            403,
            "scope",
            f"{name} is outside this token's scope. The owner can make another key "
            "in Settings › Connections.",
            {"scope": actor.scope, "operation": name},
        )


async def require_device(name, request):
    """Refuse operation ``name`` to a device unless it is listed, by its action if it has several."""
    allowed = name in DEVICE
    if name in DEVICE_ACTIONS:
        # The body is kept by the request: the operation gets the same one.
        try:
            body = await request.json()
            action = set(body) if name == "matching_update" else body["action"]
            allowed = action in DEVICE_ACTIONS[name]
        except ValueError, TypeError, KeyError:
            allowed = False
    if not allowed:
        raise DomainError(
            403,
            "at_computer",
            "This works only on the computer chai runs on.",
            {"operation": name},
        )


async def route_scope(request: Request):
    """``require_scope``, or ``require_device``, for the API route of the request.

    A route alias (``skills_get_1``) is its operation. Owner-only routes keep their own
    refusal (403 forbidden), and logout, which belongs to the browser session, decides
    for itself.
    """
    route = request.scope["route"]
    access = (route.openapi_extra or {}).get("x-chai-access")
    if not route.path.startswith(API_PREFIX):
        return
    name = re.sub(r"_\d+$", "", route.operation_id)
    if current_actor().device:
        await require_device(name, request)
    if access != OWNER and name != "auth_logout":
        require_scope(name)
