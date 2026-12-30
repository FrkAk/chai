"""Guard ordinary updates against harmful releases with a seven-day wait that assumes trusted pull requests."""

import argparse
import json
import re
import subprocess
import sys
import tomllib
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from functools import cache
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
LOCKFILES = ("uv.lock", "frontend/package-lock.json")
WAIT = timedelta(days=7)
NPM = "registry.npmjs.org"
# For an urgent security fix, add (ecosystem, name, version) here and explain it in the PR.
SECURITY_EXCEPTIONS: set[tuple[str, str, str]] = set()


def lockfile(revision, path):
    """Read a lockfile from Git, or return None if the tree has no entry."""
    entry = subprocess.check_output(
        ["git", "ls-tree", "--format=%(objectname)", "--end-of-options", revision, "--", path],
        cwd=ROOT,
        timeout=10,
    ).strip()
    if entry:
        return subprocess.check_output(["git", "cat-file", "blob", entry], cwd=ROOT, timeout=10)
    return None


def packages(path, content):
    """Yield package keys and artifact identities with their recorded upload dates."""
    if content is None:
        return
    if path == "uv.lock":
        for package in tomllib.loads(content.decode())["package"]:
            source = package["source"]
            if package["name"] == "chai" and source == {"editable": "."}:
                continue
            files = list(package.get("wheels", []))
            if "sdist" in package:
                files.append(package["sdist"])
            key = package["name"], package["version"], json.dumps(source, sort_keys=True)
            yield (
                key,
                {(file.get("url"), file.get("hash")): file.get("upload-time") for file in files},
            )
    else:
        for location, package in json.loads(content)["packages"].items():
            if location:
                name = package.get("name", location.rsplit("node_modules/", 1)[-1])
                key = name, package.get("version", "?"), package.get("resolved", "")
                yield key, {package.get("integrity"): None}


@cache
def npm_dates(name):
    """Get publication dates from npm without following redirects."""
    connection = HTTPSConnection(NPM, timeout=5)
    try:
        connection.request("GET", "/" + quote(name, safe=""))
        with connection.getresponse() as response:
            if response.status == 200:
                dates = json.load(response)["time"]
                if isinstance(dates, dict):
                    return dates
    except OSError, HTTPException, ValueError, KeyError, TypeError:
        pass
    finally:
        connection.close()
    return {}


def published(ecosystem, name, version, source, dates):
    """Return the latest artifact upload or npm version date from a known registry."""
    if ecosystem == "uv":
        if json.loads(source) != {"registry": "https://pypi.org/simple"}:
            return None
    else:
        tarball = f"{name}/-/{name.rsplit('/', 1)[-1]}-{version}.tgz"
        if source != f"https://{NPM}/{tarball}" or not re.fullmatch(
            r"(?:@[\w.-]+/)?[\w-][\w.-]*", name
        ):
            return None
        dates = [npm_dates(name).get(version)]
    try:
        parsed = [datetime.fromisoformat(date) for date in dates]
        if parsed and all(date.utcoffset() is not None for date in parsed):
            return max(parsed).astimezone(UTC)
    except TypeError, ValueError:
        pass
    return None


def check(base, head, now):
    """Report versions with new artifacts that are too young or have an unknown date."""
    blocked = set()
    for path in LOCKFILES:
        previous, current = lockfile(base, path), lockfile(head, path)
        if current is None or previous == current:
            continue
        ecosystem = "uv" if path == "uv.lock" else "npm"
        existing = defaultdict(set)
        for key, artifacts in packages(path, previous):
            existing[key].update(artifacts)
        for key, artifacts in packages(path, current):
            new_artifacts = artifacts.keys() - existing.get(key, set())
            if key in existing and not new_artifacts:
                continue
            name, version, source = key
            # npm's version date cannot date a replacement tarball at the same URL.
            release = None
            if ecosystem == "uv" or key not in existing:
                release = published(
                    ecosystem, name, version, source, [artifacts[a] for a in new_artifacts]
                )
            if release is None:
                blocked.add(f"{name!r} {version!r} has unknown age and no known date it can go in.")
            elif now - release < WAIT and (ecosystem, name, version) not in SECURITY_EXCEPTIONS:
                ready = (release + WAIT).isoformat()
                age = (now - release).total_seconds() / 3600
                blocked.add(
                    f"{name!r} {version!r} is {age:.1f} hours old and can go in at {ready}."
                )
    for line in sorted(blocked):
        print(line, file=sys.stderr)
    return int(bool(blocked))


def main():
    """Compare the two requested Git revisions."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("head", nargs="?", default="HEAD")
    args = parser.parse_args()
    return check(args.base, args.head, datetime.now(UTC))


if __name__ == "__main__":
    sys.exit(main())
