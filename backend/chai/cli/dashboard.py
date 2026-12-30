"""``chai dashboard``: where chai runs, or chai started here in the foreground."""

import os
import sys
from pathlib import Path

from ..home import chai_home
from ..web.build import prepare, starting
from .client import UNREACHABLE, USAGE, Client, Failure, loopback


def private_home(*, create=True):
    """Require private storage for the workspace and local control socket."""
    try:
        folder = chai_home(create=create)
        if folder.exists() and folder.stat().st_mode & 0o077:
            raise Failure(f"Make {folder} private (0700) or choose another CHAI_HOME.", USAGE)
        return folder
    except OSError as error:
        raise Failure(f"Cannot open the chai folder: {error}") from None


def database_path(option):
    """Keep the workspace in chai's folder unless the owner chose another file."""
    if file := option or os.environ.get("CHAI_DATABASE"):
        if Path(file).resolve().is_relative_to(chai_home(create=False)):
            private_home()
        return file
    return str(private_home() / "chai.sqlite")


def add_parser(subparsers):
    """Add ``chai dashboard`` and its option."""
    parser = subparsers.add_parser(
        "dashboard",
        help="show where chai runs, or start it",
        description="Print the address of the chai at CHAI_URL. When nothing answers "
        "there and the address is this machine's, start chai at its host and port in the "
        "foreground, as `python -m chai` does, until Ctrl+C.",
    )
    parser.add_argument(
        "--database",
        help="the workspace file to use when starting chai here "
        "(default: CHAI_DATABASE, else ~/.chai/chai.sqlite)",
    )
    return parser


@starting()
def run(args) -> int:
    """Print the address of a running chai, or serve one at ``CHAI_URL``."""
    with Client(timeout=2) as client:
        url, parts = client.url, client.address
        if client.health() is not None:
            if args.database:
                print(
                    "--database is ignored: the running chai keeps its workspace.", file=sys.stderr
                )
            print(f"Chai is running at {client.page()}")
            return 0
    if parts.scheme != "http" or not loopback(parts.host):
        raise Failure(f"Nothing answers at {url}. Start chai on that machine.", UNREACHABLE)
    prepare()
    database = database_path(args.database)
    # Imported only to start it: the service's modules take about a second to load.
    from ..__main__ import main as serve

    print(
        f"Nothing answers at {client.page()}, so chai starts there. Stop it with Ctrl+C.",
        flush=True,
    )
    options = ["--host", parts.host, "--port", str(parts.port or 80)]
    serve([*options, "--database", database])
    return 0
