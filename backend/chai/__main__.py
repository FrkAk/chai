import argparse
import contextlib
import logging
import os
import secrets
import sys
import tempfile
from pathlib import Path

import uvicorn

from .demo import seed_demo
from .errors import DomainError
from .local_address import PORT, browser_host
from .store.operations import locked_workspace
from .web.app import create_app
from .web.build import prepare, serving, starting
from .web.server import Server, proxy_options


def demo_app(directory, port, host="127.0.0.1"):
    """A demo workspace in ``directory``, never in $CHAI_DATABASE: the app and its notice.

    A browser opens it at ``host``, programs use the number. The workspace gets an owner
    password nobody knows: the printed link signs in once.
    """
    app = create_app(Path(directory) / "demo.sqlite", start_worker=False, demo=True)
    auth = app.state.auth
    if not auth.configured():
        auth.setup(secrets.token_urlsafe(32))
    token = seed_demo(app)["token"]
    public = os.environ.get("CHAI_PUBLIC_URL", "").rstrip("/")
    origin = public or f"http://127.0.0.1:{port}"
    lines = (
        "",
        "chai demo: a fictional workspace in a temporary file, deleted when this stops.",
        "No job site is contacted.",
        "",
        "Sign in (the link works once):",
        f"  {public or f'http://{host}:{port}'}/api/v1/auth/demo?ticket={auth.sign_in_link()}",
        "",
        'Connect an agent with the token "Claude Code":',
        f"  export CHAI_TOKEN={token}",
        (
            f"  claude mcp add --transport http chai-mcp {origin}/mcp/ "
            "--header 'Authorization: Bearer ${CHAI_TOKEN}'"
        ),
        f"  codex mcp add chai-mcp --url {origin}/mcp/ --bearer-token-env-var CHAI_TOKEN",
        "",
    )
    return app, "\n".join(lines)


@starting()
def main(argv=None):
    """Run the workspace in the foreground with the options in ``argv`` (default: sys.argv)."""
    parser = argparse.ArgumentParser(description="Run the chai workspace.")
    parser.add_argument(
        "command",
        nargs="?",
        choices=["demo"],
        help="demo: a disposable workspace of fictional data that contacts no job site",
    )
    parser.add_argument("--host", default=os.environ.get("CHAI_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("CHAI_PORT", PORT)))
    parser.add_argument("--database", default=os.environ.get("CHAI_DATABASE", "data/chai.sqlite"))
    parser.add_argument(
        "--trusted-proxies",
        default=os.environ.get("CHAI_TRUSTED_PROXIES", ""),
        help="Comma-separated reverse-proxy IPs/CIDRs whose X-Forwarded-For/-Proto are trusted.",
    )
    args = parser.parse_args(argv)
    # Leave time after draining requests for the worker and the continuity seal.
    options = {**proxy_options(args.trusted_proxies), "timeout_graceful_shutdown": 3}
    # chai's own messages (pre-upgrade copies, backups, compaction) beside uvicorn's.
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
    logger = logging.getLogger("chai")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if args.command == "demo":
        prepare()
        # A temporary directory ($TMPDIR), removed when the server stops.
        with serving(), tempfile.TemporaryDirectory(prefix="chai-demo-") as directory:
            # Use a loopback link even when listening on other interfaces.
            host = browser_host(args.port) if args.host == "127.0.0.1" else "127.0.0.1"
            app, notice = demo_app(directory, args.port, host)
            print(notice, flush=True)
            uvicorn.run(app, host=args.host, port=args.port, log_level="info", **options)
        return
    try:
        # Opening the database can upgrade it, so no other server may be using it.
        database = Path(args.database).resolve()
        with serving(), locked_workspace(database) as lock:
            app = create_app(database, startup_lock=lock)
            server = Server(
                uvicorn.Config(app, host=args.host, port=args.port, log_level="info", **options)
            )
            with contextlib.suppress(KeyboardInterrupt):
                server.run()
    except DomainError as error:
        raise SystemExit(f"Chai did not start: {error.message}") from None
    if not server.started:
        sys.exit(3)  # as uvicorn.run does


if __name__ == "__main__":
    main()
