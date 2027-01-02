"""Hand-written routes: bytes, streams, browser sessions and protocol plumbing.

Each is listed in ``TRANSPORT_ONLY`` with the reason it is not an operation
(``test_parity.py`` checks the list against the served routes).
"""

import asyncio
import os
import platform

from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.background import BackgroundTask

from ... import __version__
from ...actors import current_actor, require_owner
from ...assistant.skills import SKILL_FILE, read_skill
from ...common import examples_dir
from ...desk.documents.cv import CVText
from ...errors import DomainError
from ...home import home_missing
from ...store import backups
from ...store.db import SCHEMA_VERSION
from ...store.operations import backup_file_for, restore_upload
from ...store.snapshots import RecordsResponse, export_records
from ..auth import DEVICE_DAYS, MAX_AGE
from ..installation import in_container
from .operation import API_PREFIX, capability_entries
from .scopes import SCOPES
from .system import DeviceInput, PasswordInput, SetupInput

TRANSPORT_ONLY = (
    ("GET", "/auth/session", "Browser session state before sign-in; MCP uses a bearer token."),
    ("POST", "/auth/setup", "Sets the first owner password and signs the browser in."),
    ("POST", "/auth/login", "Signs the browser in with a session cookie."),
    ("POST", "/auth/device", "Signs a device in with a code and sets its cookie."),
    ("POST", "/auth/logout", "Ends every browser session; tokens are refused and stay valid."),
    ("GET", "/auth/demo", "Demo only: the printed one-time link sets the session cookie."),
    ("GET", "/capabilities", "A small REST summary of the operations; tools/list serves MCP."),
    ("GET", "/backup", "Owner only: streams a SQLite backup to a session, owner token or grant."),
    ("POST", "/career/import/file", "Owner only: reads raw CV bytes without storing them."),
    ("POST", "/backup/restore", "Owner only: receives a raw SQLite upload that replaces data."),
    ("GET", "/backups/{name}", "Owner only: streams a kept backup file."),
    ("GET", "/export", "Owner only: streams the JSON records to a session, owner token or grant."),
    ("GET", "/examples/{name}", "Downloads a shipped example file."),
    ("PUT", "/transfers", "Receives raw file bytes under an upload grant (files_upload)."),
    ("GET", "/transfers", "Streams raw file bytes under a download grant."),
    ("GET", "/files/{file_id}/content", "Streams a file's bytes for the dashboard preview."),
    ("GET", "/skills/{name}/files/{path}", "A skill file by path, so relative links resolve."),
    ("GET", "/health", "Workspace health, outside the API and without authentication."),
    ("POST", "/mcp/", "The MCP streamable HTTP endpoint (tools/list, tools/call)."),
)
EXAMPLES = ("career.json", "preferences.json", "cv.tex", "letter.tex")
# Documented with the Error model by openapi.py.
NOT_FOUND = {404: {"description": "not_found"}}


def register_transport(app, router, public_url):
    """Add the hand-written routes to ``router`` under ``API_PREFIX`` and ``/health``."""
    workspace, auth = app.state.workspace, app.state.auth

    def with_cookie(request, response, token, max_age=MAX_AGE):
        secure = request.url.scheme == "https" or public_url.startswith("https://")
        response.set_cookie(
            auth.cookie, token, max_age=max_age, httponly=True, secure=secure, samesite="strict"
        )
        return response

    def with_device(request, response, value):
        """Keep the device's cookie as long as the server keeps the device."""
        return with_cookie(request, response, value, DEVICE_DAYS * 24 * 3600)

    def signed_in(request, password, setup=False, code=None):
        if setup:
            with workspace.db.lock:
                auth.check_setup_code(code)
                auth.setup(password)
        token, session = auth.login(password)
        response = JSONResponse(
            {
                "configured": True,
                "authenticated": True,
                "csrf_token": session["csrf"],
                "workspace": auth.workspace_id,
            }
        )
        return with_cookie(request, response, token)

    @router.get(
        API_PREFIX + "/auth/session",
        tags=["workspace"],
        operation_id="auth_session",
        openapi_extra={"security": []},
    )
    def session(request: Request):
        """Read the browser session state and its CSRF token.

        workspace tells the signed-in workspace apart from others at the same address.
        demo is true in a disposable demo workspace (python -m chai demo). computer is the
        name of the computer chai runs on, for the sign-in of a device. device is true for a
        browser signed in with a code, which may do less. code_only is true where chai takes
        no password.
        """
        state = auth.session(request)
        configured = auth.configured()
        body = {
            "configured": configured,
            "setup_code": not configured and auth.setup_code is not None,
            "authenticated": bool(state),
            "csrf_token": state["csrf"] if state else None,
            "workspace": auth.workspace_id if state else None,
            "demo": workspace.demo,
            "device": bool(state and state.get("device")),
            "code_only": bool(request.scope.get("phone")),
            # In a container the name is a random number.
            "computer": None if in_container() else platform.node().split(".")[0],
        }
        if body["device"]:
            return with_device(request, JSONResponse(body), request.cookies[auth.cookie])
        return body

    @router.get(
        API_PREFIX + "/auth/demo",
        tags=["workspace"],
        operation_id="auth_demo",
        response_class=RedirectResponse,
        responses=NOT_FOUND,
        openapi_extra={"security": []},
    )
    def demo_link(request: Request, ticket: str = ""):
        """Sign the browser in with the link the demo prints; it works once."""
        if not workspace.demo:
            raise DomainError(404, "not_found", "This endpoint does not exist.")
        token, _ = auth.redeem_link(ticket)
        return with_cookie(request, RedirectResponse("/", status_code=303), token)

    @router.post(
        API_PREFIX + "/auth/setup",
        tags=["workspace"],
        operation_id="auth_setup",
        openapi_extra={"security": []},
    )
    def setup(request: Request, value: SetupInput):
        """Set the owner password once, with the setup code from the log, and sign in."""
        return signed_in(request, value.password, True, value.setup_code)

    @router.post(
        API_PREFIX + "/auth/login",
        tags=["workspace"],
        operation_id="auth_login",
        openapi_extra={"security": []},
    )
    def login(request: Request, value: PasswordInput):
        """Sign the browser in with the owner password."""
        return signed_in(request, value.password)

    @router.post(
        API_PREFIX + "/auth/device",
        tags=["workspace"],
        operation_id="auth_device",
        openapi_extra={"security": []},
    )
    def sign_in_device(request: Request, value: DeviceInput):
        """Sign a device in with a code from Settings. It gets fewer rights than the password."""
        secret = auth.sign_in_device(value.code, request.headers.get("user-agent", ""))
        return with_device(request, JSONResponse({"authenticated": True}), secret)

    @router.post(API_PREFIX + "/auth/logout", tags=["workspace"], operation_id="auth_logout")
    def logout():
        """Sign out every browser session, or only the device that asks; tokens stay valid."""
        response = JSONResponse(auth.logout())
        response.delete_cookie(auth.cookie, path="/")
        return response

    @router.get(API_PREFIX + "/capabilities", tags=["workspace"], operation_id="capabilities_get")
    def capabilities():
        """Read the version, schema and each operation's route and access.

        token_kind, scope and expires_at describe the credential of the request; a scoped
        token sees only the operations its scope lists.
        """
        actor = current_actor()
        token = workspace.db.one("SELECT expires_at FROM api_tokens WHERE id=?", (actor.id,))
        return {
            "version": __version__,
            "schema": SCHEMA_VERSION,
            "token_kind": actor.token_kind or ("session" if actor.kind == "owner" else None),
            "scope": actor.scope,
            "expires_at": token and token["expires_at"],
            "api_base": API_PREFIX,
            "operations": capability_entries(
                SCOPES.get(actor.scope, frozenset()) if actor.is_agent else None
            ),
        }

    def download_backup(path=None):
        """Remove the temporary backup after sending it."""
        name = backup_file_for(workspace, path)
        return FileResponse(
            name,
            media_type="application/vnd.sqlite3",
            filename=path.name if path else "chai-backup.sqlite",
            background=BackgroundTask(workspace.db.remove_temp, name),
        )

    @router.get(
        API_PREFIX + "/backup",
        tags=["owner"],
        operation_id="backup_download",
        response_class=FileResponse,
        openapi_extra={"x-chai-access": "owner"},
    )
    def backup():
        """Download a consistent SQLite backup with file bytes (owner only)."""
        require_owner("download a backup")
        return download_backup()

    @router.post(
        API_PREFIX + "/career/import/file",
        tags=["owner"],
        operation_id="career_import_file",
        responses={413: {"description": "file_size"}, 422: {"description": "Unreadable CV"}},
        openapi_extra={
            "x-chai-access": "owner",
            "requestBody": {
                "required": True,
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                },
            },
        },
    )
    async def import_file(request: Request) -> CVText:
        """Read a CV as plain text for review without saving it (owner only).

        Send one raw PDF or .docx up to 20 MiB. Reads up to 50 PDF pages and returns
        up to 100,000 characters. Scanned images have no text.
        """
        require_owner("read a CV file")
        return await app.state.documents.read_cv(request)

    @router.post(
        API_PREFIX + "/backup/restore",
        tags=["owner"],
        operation_id="backup_restore",
        openapi_extra={"x-chai-access": "owner"},
    )
    async def restore(request: Request):
        """Replace the workspace data with a SQLite backup (owner only).

        Send the raw file as application/vnd.sqlite3. The owner password stays; every
        sign-in, API token and pending link ends, and the workspace starts in recovery.
        """
        require_owner("restore a backup")
        result = await restore_upload(workspace, request)
        if workspace.phone:
            await workspace.phone.look()
        if workspace.awake:
            await asyncio.to_thread(workspace.awake.look)
        return result

    @router.get(
        API_PREFIX + "/backups/{name}",
        tags=["owner"],
        operation_id="backups_download",
        response_class=FileResponse,
        openapi_extra={"x-chai-access": "owner"},
    )
    def backup_file(name: str):
        """Download a kept backup or pre-upgrade copy (owner only)."""
        require_owner("download a kept backup")
        _, path = backups.find(workspace.db, name)
        return download_backup(path)

    @router.get(
        API_PREFIX + "/export",
        tags=["owner"],
        operation_id="export_download",
        openapi_extra={"x-chai-access": "owner"},
    )
    def export():
        """Download the records as JSON, without file bytes or credentials (owner only)."""
        require_owner("download an export")
        return RecordsResponse(export_records(workspace.db))

    @router.get(
        API_PREFIX + "/examples/{name}",
        tags=["workspace"],
        operation_id="examples_get",
        response_class=FileResponse,
        responses=NOT_FOUND,
    )
    def example_file(name: str):
        """Download a shipped example file."""
        path = examples_dir() / name
        if name not in EXAMPLES or not path.is_file():
            raise DomainError(404, "not_found", "Example not found.")
        return FileResponse(path, filename=name)

    @router.put(
        API_PREFIX + "/transfers",
        tags=["files"],
        operation_id="transfers_upload",
        openapi_extra={"security": []},
    )
    async def upload(request: Request):
        """Upload raw file bytes with a grant.

        The second step of files_upload or of a revision's uploads: PUT the exact bytes to
        the grant's url with its headers (X-Transfer-Token). Returns the file.
        """
        return await app.state.documents.upload(request)

    @router.get(
        API_PREFIX + "/transfers",
        tags=["files"],
        operation_id="transfers_download",
        openapi_extra={"security": []},
    )
    def download(request: Request):
        """Download raw file bytes with a grant (X-Transfer-Token)."""
        return app.state.documents.download(request)

    @router.get(
        API_PREFIX + "/files/{file_id}/content",
        tags=["files"],
        operation_id="files_content",
        responses=NOT_FOUND,
    )
    def file_content(file_id: str, inline: bool = True):
        """Read a file's bytes; inline=false downloads it."""
        return app.state.documents.file_response(file_id, inline)

    @router.get(
        API_PREFIX + "/skills/{name}/files/{path:path}",
        tags=["workspace"],
        operation_id="skills_file",
        responses=NOT_FOUND,
    )
    def skill_file(name: str, path: str):
        """Read a skill's reference file by path, as skills_get with path."""
        return read_skill(app.state.skills, name, path)

    @app.get("/health", tags=["workspace"], operation_id="health", openapi_extra={"security": []})
    def health(request: Request):
        """Report liveness, the last backup and the worker heartbeat."""
        if home_missing():
            body = {
                "status": "home_missing",
                "version": __version__,
                "demo": workspace.demo,
                "worker": None,
                "backup": None,
            }
            # A local proxy can make a remote request look like a loopback connection.
            if (
                request.client
                and request.client.host in ("127.0.0.1", "::1")
                and not public_url
                and not os.getenv("CHAI_TRUSTED_PROXIES")
                and not any(
                    key in {"forwarded", "via", "x-real-ip"} or key.startswith("x-forwarded-")
                    for key in request.headers
                )
            ):
                body["pid"] = os.getpid()
            return JSONResponse(body, status_code=503, headers={"Cache-Control": "no-store"})
        workspace.db.one("SELECT 1")
        backup = backups.status(workspace.db)
        worker = workspace.worker
        age = worker.heartbeat_age() if worker else None
        body = {
            "status": "ok",
            "version": __version__,
            "demo": workspace.demo,
            "backup": {key: backup[key] for key in ("last_at", "age_hours", "ok")},
            "worker": {"heartbeat_age_seconds": None if age is None else round(age, 1)},
        }
        # A stalled scheduler makes the workspace unhealthy. A restore restarts it.
        if worker and not workspace.maintenance and worker.stalled():
            return JSONResponse({**body, "status": "worker_stalled"}, status_code=503)
        return body


def register_prompts(mcp, library):
    """Each shipped skill as an MCP prompt (its instructions) and as resources.

    The resources are ``chai://skills/<name>`` for ``SKILL.md`` and
    ``chai://skills/<name>/<path>`` for a reference file, for clients that load
    resources instead of calling skills_get.
    """
    for item in library.list():
        name = item["name"]
        mcp.prompt(name=name, description=item["description"][:1024])(_prompt(library, name))
        for path in item["files"]:
            uri = f"chai://skills/{name}" + ("" if path == SKILL_FILE else f"/{path}")
            mcp.resource(
                uri,
                name=name if path == SKILL_FILE else f"{name}/{path}",
                description=item["description"] if path == SKILL_FILE else None,
                mime_type="text/markdown",
            )(_resource(library, name, path))


def _resource(library, name, path):
    """A skill file, read when a client asks, so it always matches the shipped text."""

    def content() -> str:
        return read_skill(library, name, path)["content"]

    return content


def _prompt(library, name):
    """The prompt of one skill: a function without parameters, so it declares no arguments."""

    def instructions() -> str:
        skill = read_skill(library, name)["content"]
        return (
            f"Follow the chai `{name}` skill below. Read referenced files with "
            f"skills_get(name, path), a `../<skill>/...` path included.\n\n{skill}"
        )

    instructions.__name__ = instructions.__qualname__ = name.replace("-", "_")
    return instructions
