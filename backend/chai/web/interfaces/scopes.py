"""What an agent token's scope reaches: operation names and transport operation ids.

Anything a scope does not list is refused with 403 scope: REST and transport routes by
``route_scope``, an application dependency, and MCP tool calls by ``require_scope``.
Destructive and owner-only operations are in no scope.
Matching tokens work over REST only.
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


async def route_scope(request: Request):
    """``require_scope`` for the API route of the request.

    A route alias (``skills_get_1``) is its operation. Owner-only routes keep their own
    refusal (403 forbidden), and logout, which belongs to the browser session, decides
    for itself.
    """
    route = request.scope["route"]
    access = (route.openapi_extra or {}).get("x-chai-access")
    name = route.operation_id
    if route.path.startswith(API_PREFIX) and access != OWNER and name != "auth_logout":
        require_scope(re.sub(r"_\d+$", "", name))
