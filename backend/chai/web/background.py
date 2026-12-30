"""One detached server. Only its private local socket accepts a stop request."""

import asyncio
import json
import logging
import os
import secrets
import socket
import sqlite3
import sys
import time
from contextlib import ExitStack, chdir
from logging.handlers import RotatingFileHandler
from pathlib import Path


class SetupLink:
    """One outstanding first-owner link, issued and redeemed on the server's event loop."""

    def __init__(self):
        """Start with no valid link."""
        self.key = None
        self.expires = self.wall_expires = 0.0

    def issue(self):
        """Replace any previous link for this start."""
        key = secrets.token_urlsafe(24)
        self.key = key.encode()
        self.expires = time.monotonic() + 120
        self.wall_expires = time.time() + 120
        return key

    def consume(self, key):
        """Accept only the latest unexpired key, once."""
        if self.key is None or not secrets.compare_digest(self.key, key.encode()):
            return False
        self.key = None
        return time.monotonic() < self.expires and time.time() < self.wall_expires


def log_crash(kind, error, traceback):
    """Keep the cause of an early exit in the log tail, even before uvicorn starts."""
    logging.getLogger("chai").error("Could not start chai or open its workspace: %s", error)


async def serve(listener, control, database):
    """Lock the folder before opening the database and free it before confirming a stop."""
    from ..store.operations import locked_workspace
    from .build import serving

    with ExitStack() as held:
        held.enter_context(serving())
        lock = held.enter_context(locked_workspace(database))
        await _serve(listener, control, database, lock, held.close)


def busy(workspace):
    """Include a job already handed out and a CV between writing and printing."""
    from ..assistant.helper import owned_runs
    from ..common import now
    from ..jobs.judging.settings import running, runtime

    helper = workspace.helper
    if workspace.maintenance or owned_runs(helper):
        return True
    if helper and (helper.reading or helper.running or helper.answers):
        return True
    with workspace.db.connect() as conn:
        stamp = now()
        history = runtime(conn, stamp)
        return history is None or bool(running(history, stamp))


def update_backup(db):
    """Keep a verified copy outside scheduled rotation, listed with pre-upgrade copies."""
    from ..store.db import utc_stamp, write_verified_copy

    key = secrets.token_hex(10)
    target = db.path.with_name(f"{db.path.stem}.pre-update-{key}-{utc_stamp()}.sqlite")
    with db.connect() as conn:
        write_verified_copy(conn, db.path.with_name(f".chai-temp-backup-{key}.sqlite"), target)
    return str(target)


async def _serve(listener, control, database, lock, unlock):
    """Own the control socket for the life of this HTTP listener."""
    import uvicorn

    from ..common import now
    from .app import create_app
    from .server import Server, proxy_options

    # Opening the database can migrate it or set an initial owner password.
    link = SetupLink()
    app = create_app(database, startup_lock=lock, setup_link=link)
    config = uvicorn.Config(
        app,
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=3,
        **proxy_options(os.environ.get("CHAI_TRUSTED_PROXIES")),
    )
    server = Server(config)
    since = now()
    stopped = asyncio.Event()
    workspace = app.state.workspace
    workspace.update_control = control

    async def for_update(request):
        """Check again on the event loop just before closing the workspace to new work."""
        if not server.started or server.should_exit or "CHAI_FRONTEND" in os.environ:
            return None
        if busy(workspace):
            return "busy"
        if request == b"update-check\n":
            # The first start has already set the password. Neither credential runs the service.
            settings = {
                key: value
                for key, value in os.environ.items()
                if key.startswith("CHAI_") and key not in {"CHAI_PASSWORD", "CHAI_TOKEN"}
            }
            root = Path(__file__).resolve().parents[3]
            return json.dumps([since, str(root), str(database), os.getcwd(), settings])
        if request == f"update-backup {since}\n".encode():
            try:
                return json.dumps(await asyncio.to_thread(update_backup, workspace.db))
            except OSError, sqlite3.Error:
                return "failed"
        if request == f"update-stop {since}\n".encode():
            if server.server_state.tasks:
                return "busy"
            workspace.maintenance = "update"
            return "stopped"
        return None

    async def command(reader, writer):
        """Keep the one-time code in memory and leave shutdown to uvicorn."""
        try:
            async with asyncio.timeout(2):
                request = await reader.readline()
            reply = since
            if request.startswith(b"update-"):
                reply = await for_update(request)
                if reply is None:
                    return
            elif request == b"stop\n":
                helper = workspace.helper
                if workspace.maintenance and workspace.maintenance != "update":
                    reply = "restore"
                elif helper and (helper.reading or helper.writing):
                    reply = "cv"
                elif helper and helper.proposing:
                    reply = "searches"
                elif server.server_state.tasks:
                    reply = "request"
            elif not server.started or server.should_exit:
                return
            elif request == b"start\n":
                reply = f"/start/{link.issue()}" if app.state.auth.setup_code else ""
            if request == b"stop\n" or reply == "stopped":
                server.should_exit = True
                await stopped.wait()
                if not workspace.db.closed:
                    return  # the lock stays until this process ends
            writer.write(f"{reply}\n".encode())
            await writer.drain()
        finally:
            writer.close()

    # Relative socket names also fit when CHAI_HOME exceeds sun_path.
    with chdir(control.parent):
        local = await asyncio.start_unix_server(command, control.name, cleanup_socket=False)
    inode = control.stat().st_ino
    async with local:
        try:
            await server.serve(sockets=[listener])
        finally:
            unlock()  # a new start may follow the reply at once
            stopped.set()
            # The HTTP port is free again. A new start may already own the name.
            if control.is_socket() and control.stat().st_ino == inode:
                control.unlink(missing_ok=True)


if __name__ == "__main__":
    from .. import home

    control = Path(sys.argv[1])
    home.background_home = control.parent, control.parent.stat()
    log = RotatingFileHandler(control.with_suffix(".log"), maxBytes=1_000_000, backupCount=1)
    # The open log follows a moved folder, even into the trash.
    log.addFilter(lambda record: not home.home_missing())
    logging.basicConfig(
        handlers=[log],
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("uvicorn.error").setLevel(logging.INFO)
    logging.getLogger("chai").setLevel(logging.INFO)
    # The foreground server logs the setup code for its operator.
    logging.getLogger("chai.web.auth").disabled = True
    sys.excepthook = log_crash
    with socket.socket(fileno=int(sys.argv[2])) as listener:
        try:
            asyncio.run(serve(listener, control, Path(sys.argv[3]).resolve()))
        except SystemExit as error:
            if isinstance(error.code, str):
                logging.getLogger("chai").error("%s", error)
            raise
