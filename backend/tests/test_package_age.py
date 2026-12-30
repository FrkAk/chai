"""The pull request check waits for every newly locked package version."""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from test_release_scripts import load

age = load("check_package_age")
NOW = datetime(2026, 12, 30, tzinfo=UTC)
LOCATION = "node_modules/parent/node_modules/leaf"
SOURCE = "https://registry.npmjs.org/leaf/-/leaf-1.0.0.tgz"


@pytest.fixture
def locks(monkeypatch):
    """Provide identical lockfiles until a test changes one snapshot."""
    base = {path: b'{"packages": {}}' for path in age.LOCKFILES}
    base["uv.lock"] = b"package = []"
    snapshots = {"base": base, "head": base.copy()}
    monkeypatch.setattr(age, "lockfile", lambda revision, path: snapshots[revision][path])
    return snapshots


def npm_lock(source, integrity="sha512-old"):
    """Return a lockfile with one indirect package."""
    package = {"version": "1.0.0", "resolved": source, "integrity": integrity}
    return json.dumps({"packages": {LOCATION: package}})


@pytest.mark.parametrize("missing_base", [False, True])
@pytest.mark.parametrize(("hours", "result"), [(24, 1), (168, 0), (192, 0), (None, 1)])
def test_new_indirect_npm_version_waits(locks, monkeypatch, capsys, missing_base, hours, result):
    """Check the exact boundary in both existing and newly added lockfiles."""
    path = "frontend/package-lock.json"
    if missing_base:
        locks["base"][path] = None
    locks["head"][path] = npm_lock(SOURCE)
    dates = {} if hours is None else {"1.0.0": (NOW - timedelta(hours=hours)).isoformat()}
    registry = Mock(return_value=dates)
    monkeypatch.setattr(age, "npm_dates", registry)
    assert age.check("base", "head", NOW) == result
    registry.assert_called_once_with("leaf")
    error = capsys.readouterr().err
    if hours == 24:
        assert "'leaf' '1.0.0' is 24.0 hours old and can go in at 2027-01-05" in error
    elif hours is None:
        assert "unknown age" in error
    else:
        assert not error


def test_no_registry_call_for_unchanged_or_removed_versions(locks, monkeypatch):
    """Unchanged lockfiles and removals require no registry data."""
    registry = Mock()
    monkeypatch.setattr(age, "npm_dates", registry)
    locks["base"][age.LOCKFILES[1]] = npm_lock(SOURCE)
    locks["head"][age.LOCKFILES[1]] = npm_lock(SOURCE)
    assert age.check("base", "head", NOW) == 0
    locks["head"][age.LOCKFILES[1]] = None
    assert age.check("base", "head", NOW) == 0
    registry.assert_not_called()


def test_a_source_change_fails_with_no_registry_call(locks, monkeypatch, capsys):
    """An old version from a different source has no verified date."""
    registry = Mock()
    monkeypatch.setattr(age, "npm_dates", registry)
    locks["base"][age.LOCKFILES[1]] = npm_lock(SOURCE)
    locks["head"][age.LOCKFILES[1]] = npm_lock("https://example.test/leaf-1.0.0.tgz")
    assert age.check("base", "head", NOW) == 1
    assert "unknown age" in capsys.readouterr().err
    registry.assert_not_called()


def test_changed_npm_integrity_has_unknown_age(locks, monkeypatch, capsys):
    """A version's original publication date cannot date a replacement tarball."""
    registry = Mock()
    monkeypatch.setattr(age, "npm_dates", registry)
    path = "frontend/package-lock.json"
    locks["base"][path] = npm_lock(SOURCE)
    locks["head"][path] = npm_lock(SOURCE, integrity="sha512-new")
    assert age.check("base", "head", NOW) == 1
    assert "'leaf' '1.0.0' has unknown age" in capsys.readouterr().err
    registry.assert_not_called()


def test_unavailable_registry_blocks_a_new_version(locks, monkeypatch, capsys):
    """A network failure is reported as an unknown date."""
    locks["head"][age.LOCKFILES[1]] = npm_lock(SOURCE)
    connection = Mock()
    connection.request.side_effect = TimeoutError
    monkeypatch.setattr(age, "HTTPSConnection", Mock(return_value=connection))
    age.npm_dates.cache_clear()
    try:
        assert age.check("base", "head", NOW) == 1
        assert "unknown age" in capsys.readouterr().err
        connection.request.assert_called_once_with("GET", "/leaf")
    finally:
        age.npm_dates.cache_clear()


def test_uv_waits_for_the_latest_artifact_and_allows_an_exact_exception(locks, monkeypatch):
    """An exception applies only to its named version with a known upload date."""
    locks["head"]["uv.lock"] = b"""
[[package]]
name = "leaf"
version = "1.0.0"
source = { registry = "https://pypi.org/simple" }
sdist = { url = "https://example.test/leaf.tar.gz", upload-time = "2026-12-10T00:00:00Z" }
wheels = [{ url = "https://example.test/leaf.whl", upload-time = "2026-12-29T00:00:00Z" }]
"""
    registry = Mock()
    monkeypatch.setattr(age, "npm_dates", registry)
    assert age.check("base", "head", NOW) == 1
    monkeypatch.setattr(age, "SECURITY_EXCEPTIONS", {("uv", "leaf", "1.0.0")})
    assert age.check("base", "head", NOW) == 0
    locks["head"]["uv.lock"] = locks["head"]["uv.lock"].replace(
        b', upload-time = "2026-12-29T00:00:00Z"', b""
    )
    assert age.check("base", "head", NOW) == 1
    registry.assert_not_called()


@pytest.mark.parametrize(
    ("wheel", "retain_existing", "result"),
    [
        (
            b'url = "https://example.test/leaf-other.whl", upload-time = "2026-12-29T00:00:00Z"',
            True,
            1,
        ),
        (
            b'url = "https://example.test/leaf-other.whl", upload-time = "2026-12-22T00:00:00Z"',
            True,
            0,
        ),
        (
            (
                b'url = "https://example.test/leaf.whl", hash = "sha256:new", '
                b'upload-time = "2026-12-29T00:00:00Z"'
            ),
            False,
            1,
        ),
        (None, False, 0),
    ],
)
def test_uv_checks_only_new_artifacts_of_an_existing_version(locks, wheel, retain_existing, result):
    """Check added wheels and replacements, and ignore retained or removed wheels."""
    package = b"""
[[package]]
name = "leaf"
version = "1.0.0"
source = { registry = "https://pypi.org/simple" }
"""
    existing = (
        b'url = "https://example.test/leaf.whl", hash = "sha256:old", '
        b'upload-time = "2026-12-29T00:00:00Z"'
    )
    locks["base"]["uv.lock"] = package + b"wheels = [{" + existing + b"}]"
    locks["head"]["uv.lock"] = package
    if wheel is not None:
        files = [existing, wheel] if retain_existing else [wheel]
        locks["head"]["uv.lock"] += b"wheels = [{" + b"}, {".join(files) + b"}]"
    assert age.check("base", "head", NOW) == result
