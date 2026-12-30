"""The project-local ``chai`` command: ``uv run chai <command>``.

Each command is a module with ``add_parser(subparsers)`` and ``run(args) -> int``,
listed in ``COMMANDS``. Workspace requests go through the REST API (``client.py``).
The local launcher manages its child through a private socket. ``match`` runs the local
AI CLI to check jobs. Output is English text on stdout or one JSON object with
``--json``, and errors go to stderr as ``chai: <message> [<code>]``.
"""

import argparse
import sys

from .. import __version__
from . import at_login, dashboard, match, search, start, status, update
from .client import DEFAULT_URL, Failure, MissingHome

COMMANDS = (start, at_login, dashboard, status, update, search, match)


def main(argv: list[str] | None = None) -> int:
    """Run the command in ``argv`` (default: the command line) and return its exit status."""
    parser = argparse.ArgumentParser(
        prog="chai",
        description="Reach your chai workspace from the terminal.",
        epilog=f"""\
environment:
  CHAI_URL    the chai to reach (default {DEFAULT_URL}; https:// for
              another machine)
  CHAI_TOKEN  a key from Settings › Connections
  CHAI_HOME   local workspace, logs, match lock and temporary runs (default ~/.chai)

exit status:
  0 done, 1 failed, 2 usage or configuration error, 3 chai not reachable,
  4 not authorized, 5 another chai match runs, 130 interrupted
""",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"chai {__version__}")
    commands = parser.add_subparsers(title="commands", metavar="COMMAND", required=True)
    for command in COMMANDS:
        command.add_parser(commands).set_defaults(run=command.run)
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0].partition("=")[0] == "--database":
        argv = ["start", *argv]
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except Failure as failure:
        print(f"chai: {failure}", file=sys.stderr)
        if isinstance(failure, MissingHome) and start.is_background_chai(
            failure.address, failure.pid
        ):
            print(f"If you cannot put it back, end chai with:\nkill {failure.pid}", file=sys.stderr)
        return failure.status
    except KeyboardInterrupt:
        # As a shell reports a command that Ctrl+C stopped.
        return 130
