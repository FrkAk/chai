"""One detached server. Only its private local socket accepts a stop request."""

import asyncio
import logging
import os
import secrets
import socket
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

    async def command(reader, writer):
        """Keep the one-time code in memory and leave shutdown to uvicorn."""
        try:
            async with asyncio.timeout(2):
                request = await reader.readline()
            reply = since
            if request == b"stop\n":
                server.should_exit = True
                workspace = app.state.workspace
                helper = workspace.helper
                if workspace.maintenance:
                    reply = "restore"
                elif helper and (helper.reading or helper.writing):
                    reply = "cv"
                elif helper and helper.proposing:
                    reply = "searches"
                elif server.server_state.tasks:
                    reply = "request"
                await stopped.wait()
                if not workspace.db.closed:
                    return  # the lock stays until this process ends
            elif not server.started or server.should_exit:
                return
            elif request == b"start\n":
                reply = f"/start/{link.issue()}" if app.state.auth.setup_code else ""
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
