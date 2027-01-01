"""Read Antigravity's sign-in, model list and reported plan without a model turn."""

import hashlib
import json
import os
import re
import stat
import time
from datetime import datetime
from pathlib import Path

from ....common import new_id, unique_keys
from ....home import chai_home
from ....jobs.judging import settings

EXECUTABLE = "agy"
NAME = "Antigravity"
INSTALL = "https://antigravity.google/docs/cli/"
SIGN_IN = "agy login"
HOME_VARIABLE = None
PATHS = ()
AUTH_METHOD = "google_oauth"
EXACT_WORKSPACE = True
NOTICE_ERROR = None
MESSAGES = {
    "account_changed": "The Antigravity account or startup settings changed. Check both and allow the run again."
}
DEFAULT_MODEL = "gemini-helium-medium"
SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,59}")


def environment():
    """Use only the shared environment, including the person's normal home."""
    return {}


def forget(identifier):
    """Delete one conversation by its exact ID."""
    from ... import detection
    from . import conversations

    executable = detection.find_cli("antigravity")
    return bool(executable) and conversations.clean(
        identifier, executable, detection.environment("antigravity"), chai_home()
    )


def version(stdout):
    """Accept the single version number printed by agy."""
    value = stdout.strip()
    return value if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value) else None


def auth():
    """Ask the installed CLI, without opening any login file."""
    return ["login", "--status"], None


def login(stdout, stderr):
    """Only one unambiguous Google OAuth address establishes an account."""
    text = stdout.strip()
    match = re.fullmatch(r"Signed in as ([^@\s()]+@[^@\s()]+) \(Google OAuth\)\.", text)
    if match and match[1].isprintable() and not stderr.strip():
        return False, AUTH_METHOD, match[1], None
    return text in ("Not signed in.", "Signed out."), None, None, None


def models(stdout):
    """Keep the CLI's slugs and labels together or discard an ambiguous listing."""
    found = {}
    for line in stdout.splitlines():
        slug, _, label = line.partition("\t")
        if (
            not SLUG.fullmatch(slug)
            or not label.strip()
            or label != label.strip()
            or not label.isprintable()
            or len(label) > 120
            or slug in found
            or label in found.values()
        ):
            raise ValueError
        found[slug] = label
    found.setdefault(DEFAULT_MODEL, "Gemini Helium (Medium)")
    return found


def _query(executable, args, folder, deadline, approved=None):
    """Share the caller's remaining time across bounded CLI probes."""
    from ... import detection

    components, version = startup()
    if (not components or components["servers"] or components["plugins"]) and approved != version:
        return None
    left = deadline - time.monotonic()
    if left <= 0:
        return None
    return detection.execute(
        [executable, *args], detection.environment("antigravity"), folder, "", left, limit=65536
    )


def listed_models(executable, folder, seconds, approved=None):
    """Return None when the listing cannot establish which overrides are available."""
    try:
        result = _query(
            executable, ["models"], folder, time.monotonic() + min(seconds, 3), approved
        )
        if result and not result[0]:
            return models(result[1])
    except OSError, ValueError:
        pass
    return None


def load_models(login, executable, folder, seconds, approved=None):
    """Keep the default visible without treating an incomplete list as authoritative."""
    listing = listed_models(executable, folder, seconds, approved)
    if listing is None:
        login["listing_failed"] = True
    else:
        login["models"] = listing


def finish_login(login, status, executable, store, folder, seconds, details, account):
    """Only an owner asking for details needs the choices and startup disclosure."""
    if details or account is not None:
        components, version = startup()
        if login["state"] == "signed_in":
            # Use the same identity in every consent, including a remote job check.
            login["workspace"] = version
    if details:
        login["startup"] = components
        login["models"] = models("")
        # Unlike login status, even a model listing starts configured tool servers.
        if (
            login["state"] == "signed_in"
            and components
            and not (components["servers"] or components["plugins"])
        ):
            load_models(login, executable, folder, seconds)
    return login


def ask_plan(executable, login, folder, deadline):
    """Match the selected label to exactly one reported group, without guessing from a slug."""
    from ... import detection

    listing = _query(executable, ["models"], folder, deadline, login.get("workspace"))
    if not listing or listing[0]:
        return None, False
    label = models(listing[1]).get(login["model"])
    if not label:
        return None, False
    family = re.sub(r" \([^()]+\)$", "", label)
    result = _query(executable, ["usage", "--json"], folder, deadline, login.get("workspace"))
    if not result or result[0]:
        return None, bool(result and detection.unknown_option(result[2]))
    report = json.loads(result[1], object_pairs_hook=unique_keys)
    if report["status"] != "SUCCESS" or report["command"]["name"] != "usage":
        return None, False
    matches = []
    for group in report["command"]["data"]["groups"]:
        names = group["description"].partition(":")[2].split(",")
        if family in (name.strip() for name in names):
            matches.append(group)
    if len(matches) != 1 or not isinstance(matches[0]["name"], str) or not matches[0]["name"]:
        return None, False
    return matches[0], False


def windows(answer):
    """Only the weekly window has a known wire name."""
    weekly = [item for item in answer["buckets"] if item["window"] == "weekly"]
    if len(weekly) == 1:
        yield 7 * settings.DAY, weekly[0]


def usage(item):
    """Convert remaining fraction to used percentage, keeping the reported reset."""
    left = item["remaining_fraction"]
    if type(left) not in (int, float) or not 0 <= left <= 1:
        raise ValueError
    return 100 - 100 * left, datetime.fromisoformat(item["reset_time"])


def web_notice():
    """Startup settings apply to all runs and have their own disclosure."""
    return


def read_file(name, parent=None):
    """Bound a regular file and refuse pipes and links before reading."""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError
        data = file.read(262145)
        if len(data) > 262144:
            raise ValueError
        return data


def startup():
    """List configured names only. A digest lets a grant detect changes even under one name."""
    root = Path.home() / ".gemini/config"
    digest = hashlib.sha256()
    known = True
    names = {"hooks": set(), "servers": set(), "plugins": set()}
    try:
        if any(path.is_symlink() for path in (root.parent, root, root / "plugins")):
            raise ValueError
        try:
            plugins = sorted((root / "plugins").iterdir())
        except FileNotFoundError:
            plugins = []
        if len(plugins) > 100:
            raise ValueError
        for directory in [root, *plugins]:
            if directory.is_symlink():
                raise ValueError
            if directory != root:
                if not directory.is_dir():
                    raise ValueError
                if (directory / "com.google.antigravity").exists():
                    raise ValueError
                names["plugins"].add(directory.name)
                digest.update(b"\0" + directory.name.encode() + b"\0")
            files = {"hooks.json": "hooks", "mcp_config.json": "servers"}
            if directory != root:
                files["mcp.json"] = None
            for filename, kind in files.items():
                try:
                    data = read_file(directory / filename)
                except FileNotFoundError:
                    continue
                # A fresh installation has an empty mcp_config.json.
                if kind == "servers" and not data.strip():
                    continue
                digest.update(filename.encode() + hashlib.sha256(data).digest())
                if kind is None:
                    known = False
                if not known:
                    continue
                try:
                    entries = json.loads(data, object_pairs_hook=unique_keys)
                    if kind == "servers":
                        entries = entries.get("mcpServers", {})
                    if not isinstance(entries, dict) or not all(
                        isinstance(v, dict) for v in entries.values()
                    ):
                        raise ValueError
                    if kind == "hooks" and any(
                        not isinstance(handlers, bool)
                        if event == "enabled"
                        else not isinstance(handlers, list)
                        or not all(isinstance(handler, dict) for handler in handlers)
                        for hook in entries.values()
                        for event, handlers in hook.items()
                    ):
                        raise ValueError
                    names[kind].update(entries)
                except ValueError, TypeError, AttributeError, RecursionError:
                    known = False
        if any(
            not re.fullmatch(r"[\w][\w.-]{0,63}", name)
            for group in names.values()
            for name in group
        ):
            known = False
    except OSError, ValueError:
        # Without the bytes, a previous approval cannot establish what would start.
        return None, new_id()
    shown = {kind: sorted(group) for kind, group in names.items()} if known else None
    return shown, digest.hexdigest()
