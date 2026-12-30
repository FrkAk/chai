"""``chai status``: the workspace, its automatic checks, its jobs and its AI CLI on one screen."""

import json
import os

from ..assistant import detection, harness
from ..assistant.detection import INSTALL, NAMES
from ..web.responses import Collection, JobPage, Matching, Preparation, WorkspaceInfo
from . import at_login, start
from .client import FAILED, UNAUTHORIZED, UNREACHABLE, Client, Failure, local_time


def add_parser(subparsers):
    """Add ``chai status`` and its options."""
    parser = subparsers.add_parser(
        "status",
        help="show local service status and, with a token, workspace details",
        description="Show the version and schema of the chai at CHAI_URL, its automatic "
        "checks, how many jobs are new and shortlisted, and whether the AI CLI chosen for "
        "job checks or document preparation is signed in on this machine (an owner token reads the "
        "choice; with an agent token, name the CLI with --harness).",
    )
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    parser.add_argument(
        "--harness",
        choices=tuple(NAMES),
        metavar="CLI",
        help="check the sign-in of claude, codex or antigravity instead of the chosen CLI",
    )
    return parser


def run(args) -> int:
    """Print the status of the chai at ``CHAI_URL``."""
    with Client() as client:
        if not args.json and (path := start.control_path(client.address)):
            try:
                private = path.parent.is_dir() and not path.parent.stat().st_mode & 0o077
                since = start.command(path, "status") if private else None
                login = at_login.state()
            except OSError as error:
                raise Failure(f"Cannot read chai status: {error}") from None
            summary = not os.environ.get("CHAI_TOKEN") and not args.harness
            if since:
                print(f"Chai has been running since {local_time(since)} at {client.page()}.")
                print(f"Log: {path.with_suffix('.log')}")
            elif (other := start.elsewhere(path) if private else "") or summary:
                if not start.running(client):
                    raise Failure(
                        f"Chai is not running at {client.url}. Log: {path.with_suffix('.log')}"
                        f"\n{login}{other}",
                        UNREACHABLE,
                    )
                print(f"Chai is running at {client.page()} outside chai start.")
            if summary:
                print(login)
                return 0
        info = client.get("/workspace", WorkspaceInfo)
        collection = client.get("/collection", Collection)
        counts = client.get("/jobs", JobPage, {"limit": 1, "include_counts": True}).counts
        ai_cli, waiting = _checks(client, args.harness, info.actor == "owner")
        start_url = f"{client.page()}/#setup?step=done" if waiting else None
    if args.json:
        checks = {
            "enabled",
            "source_count",
            "enabled_sources",
            "sources_failing",
            "queued_tasks",
            "running_tasks",
            "next_run_at",
        }
        status = {
            "url": client.url,
            "version": info.version,
            "schema_version": info.schema_version,
            "demo": info.demo,
            "collection": collection.model_dump(include=checks),
            "jobs": {"new": counts.new, "shortlisted": counts.shortlisted},
            "ai_cli": ai_cli,
        }
        if start_url:
            status["collection"]["start_url"] = start_url
        print(json.dumps(status))
        return 0
    demo = " demo" if info.demo else ""
    print(f"Chai {info.version}{demo} at {client.url}, schema {info.schema_version}")
    failing = f", {collection.sources_failing} failing" if collection.sources_failing else ""
    automatic = "on" if collection.enabled else "paused"
    if start_url:
        automatic = f"waiting for Start at {start_url}"
    elif (
        collection.enabled_sources
        and collection.enabled
        and not collection.next_run_at
        and not collection.running_tasks
    ):
        automatic = "no visit planned"
    print(
        f"Automatic checks: {automatic}, "
        f"{collection.enabled_sources} of {collection.source_count} sources enabled{failing}"
    )
    upcoming = f", next run {local_time(collection.next_run_at)}" if collection.next_run_at else ""
    print(f"Tasks: {collection.queued_tasks} queued, {collection.running_tasks} running{upcoming}")
    print(f"Jobs: {counts.new} new, {counts.shortlisted} shortlisted")
    name = NAMES.get(ai_cli["harness"])
    match ai_cli["state"]:
        case "signed_in":
            line = f"{name}, signed in"
        case "pending_login" | "update_required":
            line = ai_cli["detail"]
        case "not_installed":
            line = f"{name} was not found. {detection.install_hint(ai_cli['harness'])}"
        case "not_chosen":
            line = (
                "none chosen for document preparation (use --harness claude, codex or antigravity)"
            )
        case "owner_token_required":
            line = (
                "unknown, an agent token cannot read the choice: add --harness claude, "
                "codex or antigravity, or use an owner token"
            )
        case _:
            line = f"{name or 'unknown'}, sign-in not checked: {ai_cli['detail']}"
    print(f"AI CLI: {line}")
    return 0


def _checks(client, chosen, owner):
    """Read the owner's wait and choice together. A scoped key can still name a CLI."""
    waiting = False
    if owner:
        try:
            checks = client.get("/matching", Matching)
            waiting = checks.before_start is not None
            chosen = chosen or checks.harness or client.get("/preparation", Preparation).harness
        except Failure as failure:
            if failure.status not in (UNAUTHORIZED, FAILED):
                raise
            if not chosen:
                return {"harness": None, "state": "failed", "detail": str(failure)}, waiting
    if chosen is None:
        state = "not_chosen" if owner else "owner_token_required"
        return {"harness": None, "state": state, "detail": ""}, waiting
    return _ai_cli(chosen), waiting


def _ai_cli(chosen):
    """Check the selected CLI's sign-in without a model call."""
    if detection.find_cli(chosen) is None:
        return {"harness": chosen, "state": "not_installed", "detail": INSTALL[chosen]}
    result = harness.preflight(chosen)
    state = "signed_in" if result.outcome == "success" else result.outcome
    return {"harness": chosen, "state": state, "detail": result.detail}
