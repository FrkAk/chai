"""HTTP host for shared workspace REST, MCP and the compiled dashboard."""

import asyncio
import base64
import hashlib
import os
import re
import sqlite3
from contextlib import asynccontextmanager, closing, nullcontext, suppress
from datetime import UTC
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from mcp.server.transport_security import TransportSecuritySettings

from .. import __version__
from ..access import HELPER
from ..actors import SYSTEM, acting_as, batch
from ..assistant.detection import Detection
from ..assistant.skills import SkillLibrary
from ..assistant.web_run import search
from ..career import CareerService
from ..career.preferences import PreferencesService
from ..common import frontend_dir
from ..dates import day_zone
from ..desk.documents import DocumentService
from ..errors import DomainError
from ..jobs.discovery import DiscoveryService
from ..jobs.judging.settings import helper_stopped
from ..local_address import NAME
from ..store.db import STOP_CHAT, opening
from ..store.events import EventLog
from ..store.operations import (
    locked_workspace,
    open_continuity,
    recover_interrupted_restore,
    seal_continuity,
)
from ..street import lookups
from ..street.stats import StatsService
from ..worker import Worker
from ..workspace import Workspace
from .auth import Auth, LoginGuard
from .context import ContextService
from .interfaces import bind_mcp, bind_rest, register_prompts, register_transport
from .interfaces.operation import request_origin
from .interfaces.reference import API_REFERENCE_STYLE, api_reference
from .interfaces.scopes import route_scope
from .limits import REQUEST_LIMIT, BodyLimit
from .mcp_server import INSTRUCTIONS, ChaiMCP
from .openapi import build as build_openapi, errors

# The dashboard runs only its own scripts, styles, fonts and frames; the inline
# style elements of index.html are allowed by their hashes (``dashboard_policy``).
DASHBOARD_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'{styles}; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; frame-src 'self'; object-src 'self'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'self'"
)
# API answers are data: nothing in them may run or be framed. A file's content sets
# its own sandboxed policy, which the dashboard's preview may frame.
API_POLICY = "default-src 'none'; frame-ancestors 'none'"
STYLE = re.compile(r"<style>(.*?)</style>", re.DOTALL)


def dashboard_policy(index):
    """The dashboard's Content-Security-Policy, with the hash of each inline style."""
    text = index.read_text(encoding="utf-8") if index.is_file() else ""
    hashes = "".join(
        " 'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'"
        for body in STYLE.findall(text)
    )
    return DASHBOARD_POLICY.format(styles=hashes)


def protect(response, path, dashboard):
    """The security headers of every answer, an early refusal included."""
    api = path.startswith(("/api", "/mcp"))
    response.headers["X-Content-Type-Options"] = "nosniff"
    setup = path.startswith("/start/") and response.status_code == 303
    response.headers["Referrer-Policy"] = "no-referrer" if setup else "same-origin"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cache-Control"] = (
        "no-store" if api or setup else response.headers.get("Cache-Control", "no-cache")
    )
    if path.startswith(("/api/v1", "/mcp")):
        response.headers.setdefault("Content-Security-Policy", API_POLICY)
    elif not api or path in ("/api/docs", "/api/docs.css"):
        response.headers.setdefault("Content-Security-Policy", dashboard)
        # A PDF viewer can open a dialog even in a hidden, inert preview.
        # Let the person enter a frame, but never let it take the keyboard.
        response.headers["Permissions-Policy"] = "focus-without-user-activation=()"
    return response


def error_response(error):
    retry = error.details.get("retry_after_seconds") if isinstance(error.details, dict) else None
    body = {
        "code": error.code,
        "status": error.status,
        "message": error.message,
        "details": error.details,
    }
    return JSONResponse(
        {"error": body},
        status_code=error.status,
        headers={"Retry-After": str(retry)} if retry else None,
    )


def host_allowed(host, allowed):
    """Whether chai answers at ``host``, as the MCP transport's own check reads ``allowed``."""
    return any(
        host == pattern
        or (pattern.endswith(":*") and (host == pattern[:-2] or host.startswith(pattern[:-1])))
        for pattern in allowed
    )


def refused_host(request, code, public_url):
    """Why a request to a host chai does not answer at is refused, in words.

    Without a public URL only loopback names are answered, on the port served. The
    hint takes a proxy's forwarded http or https, trusted or not: it is the browser's,
    and the address named must pass the Origin check. It decides nothing.
    """
    host = request.headers.get("host", "")
    reached = public_url or f"http://127.0.0.1:{request.scope['server'][1]}"
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    scheme = forwarded if forwarded in ("http", "https") else request.url.scheme
    return DomainError(
        421,
        code,
        f"Chai answers at {reached}, not at {host}. To use this address, set "
        f"CHAI_PUBLIC_URL={scheme}://{host} and restart chai.",
        {"host": host, "public_url": public_url or None, "variable": "CHAI_PUBLIC_URL"},
    )


def create_app(database=None, start_worker=True, demo=False, *, startup_lock=None, setup_link=None):
    """The application of one workspace. The caller keeps any supplied lock through shutdown.

    ``demo`` (``python -m chai demo``) serves a disposable demo workspace: its provider gate
    is closed, its printed link signs in once, and the session, ``/health``,
    ``workspace_context`` and the workspace info say ``demo``.
    """
    workspace = Workspace(database or os.environ.get("CHAI_DATABASE", "data/chai.sqlite"))
    workspace.maintenance = False
    workspace.demo = demo
    workspace.helper = None  # only the server of a native start sets it (__main__.py)
    with opening(workspace.db.path):
        auth = Auth(workspace)
        career = CareerService(workspace)
        documents = DocumentService(workspace)
        discovery = DiscoveryService(workspace)
    discovery.providers.closed = demo
    events = EventLog(workspace)
    preferences = PreferencesService(workspace)
    stats = StatsService(workspace)
    workspace.discovery = discovery
    workspace.worker = Worker(workspace, discovery) if start_worker else None
    allowed_hosts = [f"{NAME}:*", "localhost:*", "127.0.0.1:*", "[::1]:*"]
    origins = [f"http://{NAME}:*", "http://localhost:*", "http://127.0.0.1:*", "http://[::1]:*"]
    public_url = os.environ.get("CHAI_PUBLIC_URL", "").rstrip("/")
    if public_url:
        allowed_hosts.append(urlsplit(public_url).netloc)
        origins.append(public_url)
    # Tools, prompts and resources never change at runtime, so no notification
    # stream is offered: every exchange stays one request and one JSON response.
    mcp = ChaiMCP("chai", version=__version__, instructions=INSTRUCTIONS, subscriptions=False)
    skills = SkillLibrary()
    # Operations receive the workspace with its services (web/interfaces/operation.py).
    workspace.auth, workspace.career, workspace.documents = auth, career, documents
    workspace.events, workspace.preferences, workspace.stats = events, preferences, stats
    workspace.skills = skills
    workspace.ai = Detection(workspace)
    workspace.context = ContextService(workspace)
    bind_mcp(mcp, workspace)
    register_prompts(mcp, skills)

    @asynccontextmanager
    async def lifespan(app):
        """Serve the workspace alone: lock it, check how the last run ended (an
        interrupted restore, then the continuity marker) and seal a clean stop."""
        lock = nullcontext(startup_lock)
        if startup_lock is None:
            lock = locked_workspace(workspace.db.path)
        with lock as serving, closing(workspace.db):
            workspace.db.closed = False
            serving.append(workspace.db)
            recover_interrupted_restore(workspace.db)
            open_continuity(workspace.db)
            workspace.db.execute(STOP_CHAT)
            if workspace.db.one("SELECT 1 FROM api_tokens WHERE id=?", (HELPER,)):
                helper_stopped(workspace)
            # The exclusive workspace lock proves no previous collector still owns a lease.
            workspace.db.execute(
                "UPDATE tasks SET state='queued',lease_owner=NULL,lease_until=NULL "
                "WHERE kind='collect' AND state='running'"
            )
            async with mcp.session_manager.run():
                if workspace.worker:
                    workspace.worker.start()
                    # After the health check has had time to pass.
                    workspace.warm_duplicates(delay=5)
                workspace.lookup_wake = asyncio.Event()
                searches = asyncio.create_task(lookups.watch(workspace, search))
                try:
                    yield
                finally:
                    searches.cancel()
                    await asyncio.gather(searches, return_exceptions=True)
                    # Both end within 5 s, side by side.
                    if workspace.helper:
                        workspace.helper.stop()
                    if workspace.worker:
                        workspace.worker.stop(timeout=1)
                    if workspace.helper:
                        workspace.helper.join()
            seal_continuity(workspace.db)

    app = FastAPI(
        title="Chai",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        # On the application, so the hand-written routes are checked too.
        dependencies=[Depends(route_scope)],
    )
    app.state.workspace, app.state.auth, app.state.mcp = workspace, auth, mcp
    app.state.career, app.state.documents, app.state.discovery = career, documents, discovery
    app.state.events, app.state.preferences, app.state.stats = events, preferences, stats
    app.state.skills = skills
    app.openapi = lambda: build_openapi(app)
    app.add_middleware(BodyLimit)
    # The client address is the real one only when uvicorn trusts the proxy
    # (CHAI_TRUSTED_PROXIES); otherwise every proxied client shares one bucket.
    login_guard = app.state.login_guard = LoginGuard()
    semaphore = asyncio.Semaphore(24)
    static = frontend_dir()
    dashboard_csp = dashboard_policy(static / "index.html")

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        # The path the router reads: the URL is also built from the Host header.
        path = request.scope["path"].rstrip("/")
        try:
            # Every route, setup and sign-in included: a site whose name an attacker
            # points at this machine (DNS rebinding) reaches none of them.
            host = request.headers.get("host", "")
            if not host_allowed(host, allowed_hosts):
                code = "mcp_host" if path.startswith("/mcp") else "host"
                raise refused_host(request, code, public_url)
            if workspace.maintenance and path.startswith(("/api/v1", "/mcp")):
                if workspace.maintenance == "update":
                    raise DomainError(503, "updating", "Chai is updating. Try again in a moment.")
                raise DomainError(
                    503, "restoring", "A workspace restore is in progress. Retry shortly."
                )
            public = {
                "/api/v1/auth/session",
                "/api/v1/auth/setup",
                "/api/v1/auth/login",
                "/api/v1/auth/demo",
                "/api/v1/transfers",
            }
            actor = SYSTEM
            if path.startswith("/api/v1/") and path not in public:
                if path in {"/api/v1/backup", "/api/v1/export"} and request.headers.get(
                    "x-operational-token"
                ):
                    # A grant of workspace_backup, for one GET.
                    operation = path.removeprefix("/api/v1/") if request.method == "GET" else ""
                    actor = auth.authorize_operation(
                        request.headers["x-operational-token"], operation
                    )
                else:
                    actor = auth.authorize(request)
            if path.startswith("/mcp"):
                actor = auth.authorize(request, mcp=True)
            # A setup code is limited like a password: both are guessed by the same means.
            sign_in = path in {"/api/v1/auth/login", "/api/v1/auth/setup"} and (
                request.method == "POST"
            )
            # SameSite sends the cookie from any port of this host, so a sign-in or a
            # session write is refused from a page of another origin. A browser never
            # adds a token by itself, so token requests are not checked.
            sender = request.headers.get("origin")
            write = actor.kind == "owner" and request.method not in {"GET", "HEAD", "OPTIONS"}
            if (
                (sign_in or write)
                and sender
                and sender not in (f"{request.url.scheme}://{host}", public_url)
            ):
                raise DomainError(403, "csrf", "This request came from another site.")
            if path.startswith("/api/v1/auth/") and request.method == "POST" and path in public:
                if not request.headers.get("content-type", "").startswith("application/json"):
                    raise DomainError(415, "content_type", "Send JSON request data.")
                ip = request.client.host if request.client else "unknown"
                wait = login_guard.admit(ip, login=sign_in)
                if wait:
                    await asyncio.sleep(wait)
            if int(
                request.headers.get("content-length", 0) or 0
            ) > REQUEST_LIMIT and not path.endswith("/restore"):
                raise DomainError(413, "request_size", "This request exceeds the upload limit.")
            # Route the advertised URL directly to the mounted transport without a redirect.
            if request.scope["path"] == "/mcp":
                request.scope["path"] = "/mcp/"
                request.scope["raw_path"] = request.scope.get("raw_path", b"/mcp") + b"/"
            # JSON-RPC is the only body MCP takes: a hand-typed `curl -d` (sent as a
            # form) is read as the JSON it is instead of being refused with a 400.
            if path == "/mcp" and request.method == "POST":
                kept = [
                    (key, value)
                    for key, value in request.scope["headers"]
                    if key != b"content-type"
                ]
                request.scope["headers"] = [*kept, (b"content-type", b"application/json")]
            zone = UTC
            name = request.headers.get("x-chai-time-zone", "")
            if actor != SYSTEM and 0 < len(name) <= 100 and name.isascii():
                # The browser may know a name missing from both the host and tzdata.
                with suppress(ValueError, ZoneInfoNotFoundError, OSError):
                    zone = ZoneInfo(name)
            # Handlers, offloaded threads and MCP tools inherit this request's context.
            # Programs read this address, and only browsers know the name.
            address = request.base_url
            if address.hostname == NAME:
                address = address.replace(hostname="127.0.0.1")
            origin = request_origin.set(str(address).rstrip("/"))
            try:
                with acting_as(actor), batch(), day_zone.set(zone):
                    async with semaphore:
                        response = await call_next(request)
            finally:
                request_origin.reset(origin)
            if sign_in:
                if response.status_code in (401, 403):
                    login_guard.failed()
                elif response.status_code == 200:
                    login_guard.succeeded()
            return protect(response, path, dashboard_csp)
        except DomainError as error:
            return protect(error_response(error), path, dashboard_csp)

    @app.exception_handler(DomainError)
    async def domain_error(request, error):
        return error_response(error)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        operation = request.scope["route"].operation_id
        if operation in {
            "career_read_import",
            "search_proposal_start",
            "cv_start",
        } and any(
            e["loc"] == ("body", "login_version") and e["type"] == "missing" for e in error.errors()
        ):
            message = (
                "Reload the Desk and check what goes with your CV."
                if operation == "cv_start"
                else "Reload the page and check the sign-in again."
            )
            # The Profile import page shows the reload instruction for a changed choice.
            code = "choice_changed" if operation == "career_read_import" else "validation"
            return error_response(DomainError(422, code, message))
        if operation in {"career_read_import", "cv_start", "cv_change"}:
            # Even a field name in malformed input could contain part of the CV.
            return error_response(DomainError(422, "validation", "Check the CV request."))
        details = [
            {"field": list(e["loc"]), "message": e["msg"], "type": e["type"]}
            for e in error.errors()
        ]
        return error_response(
            DomainError(422, "validation", "Some fields need attention.", details)
        )

    @app.exception_handler(sqlite3.IntegrityError)
    async def integrity_error(request, error):
        return error_response(
            DomainError(409, "constraint", "This change conflicts with existing workspace data.")
        )

    # Routes go on the application's own router: an included router would build
    # every route a second time on the first request.
    register_transport(app, app.router, public_url)
    bind_rest(app.router, errors)

    @app.get("/api/docs", include_in_schema=False)
    def api_docs():
        """Read the local API reference."""
        return HTMLResponse(api_reference(app.openapi()))

    @app.get("/api/docs.css", include_in_schema=False)
    def api_docs_style():
        """Serve the reference stylesheet even without a dashboard build."""
        return Response(API_REFERENCE_STYLE, media_type="text/css")

    # Building the transport also creates the session manager the lifespan runs.
    app.mount(
        "/mcp",
        mcp.streamable_http_app(
            streamable_http_path="/",
            json_response=True,
            stateless_http=True,
            transport_security=TransportSecuritySettings(
                allowed_hosts=allowed_hosts, allowed_origins=origins
            ),
        ),
    )

    if (static / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

    if setup_link is not None:

        @app.api_route("/start/{key}", methods=["GET", "HEAD"], include_in_schema=False)
        async def open_setup(key: str, request: Request):
            """Only a real navigation can exchange the local link for this start's code."""
            prefetch = any(
                "prefetch" in request.headers.get(name, "").lower()
                for name in ("sec-purpose", "purpose", "x-moz", "x-purpose")
            )
            code = auth.setup_code
            if request.method == "GET" and not prefetch and code and setup_link.consume(key):
                return RedirectResponse(f"/#setup?code={code}", status_code=303)
            return RedirectResponse("/", status_code=303)

    @app.get("/{path:path}", include_in_schema=False)
    def dashboard(path: str):
        if path.rstrip("/") == "redoc" or path.startswith(("api/", "mcp", "health")):
            raise DomainError(404, "not_found", "This endpoint does not exist.")
        if (static / "index.html").is_file():
            return FileResponse(static / "index.html")
        return JSONResponse(
            {
                "name": "Chai",
                "version": __version__,
                "message": "The API is running. Build the frontend or use the development server.",
                "docs": "/api/docs",
            }
        )

    return app
