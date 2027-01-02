"""The maintainer scripts: one project description and one version everywhere."""

import importlib.util
import re
import shutil
import tomllib
from pathlib import Path

import pytest

from chai.local_address import PORT

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_package = load("check_package")
bump_version = load("bump_version")


def copy_descriptions(tmp_path):
    for path in ["pyproject.toml", *(path for path, _ in check_package.DESCRIPTIONS)]:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / path, tmp_path / path)
    return tmp_path


def test_the_description_is_the_same_everywhere():
    assert "from the job sites you choose" in check_package.check_descriptions()


@pytest.mark.parametrize("path", [path for path, _ in check_package.DESCRIPTIONS])
def test_a_differing_description_fails(tmp_path, path):
    root = copy_descriptions(tmp_path)
    target = root / path
    target.write_text(target.read_text().replace("job sites you choose", "job boards you choose"))
    with pytest.raises(SystemExit, match="differs"):
        check_package.check_descriptions(root)


def test_a_missing_description_fails(tmp_path):
    root = copy_descriptions(tmp_path)
    target = root / "frontend/index.html"
    target.write_text(target.read_text().replace('name="description"', 'name="summary"'))
    with pytest.raises(SystemExit, match="expected one description"):
        check_package.check_descriptions(root)


def copy_versions(tmp_path, monkeypatch):
    for path in {path for path, _ in bump_version.LOCATIONS}:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / path, tmp_path / path)
    monkeypatch.setattr(bump_version, "ROOT", tmp_path)
    return tmp_path


def test_uv_builds_chai_again_for_every_packaged_file_but_not_for_compiled_python():
    """A file that no pattern covers would leave an old package in place."""
    keys = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["uv"]["cache-keys"]
    files = {file.relative_to(ROOT) for file in (ROOT / "backend/chai").rglob("*.*")}
    files.add(Path("backend/chai/_vendor/sites/LICENSE"))
    files.update({Path("LICENSE"), Path("UPSTREAMS.md")})
    compiled = Path("backend/chai/desk/__pycache__/cv.cpython-314.pyc")
    covered = {f for f in files | {compiled} if any(f.full_match(key["file"]) for key in keys)}
    assert covered == {file for file in files if "__pycache__" not in file.parts}


def test_every_file_names_the_port_chai_starts_with():
    """A file that cannot read ``PORT`` still sends nobody to another one."""
    examples = (ROOT / "examples/operator-workspace").rglob("*")
    named = {path for path in examples if path.is_file() and "127.0.0.1:" in path.read_text()}
    for name in (
        "CONTRIBUTING.md",
        "docs/start.md",
        "docs/your-harness.md",
        "frontend/src/screens/settings/shared.ts",
        "frontend/vite.config.ts",
    ):
        named.add(ROOT / name)
    for path in named:
        assert set(re.findall(rf"\b(?:8080|{PORT})\b", path.read_text())) == {str(PORT)}, path


def test_bump_updates_the_package_version_and_detects_drift(tmp_path, monkeypatch):
    """The dashboard version must follow the Python package, including patch releases."""
    assert bump_version.check() == 0
    root = copy_versions(tmp_path, monkeypatch)
    assert bump_version.bump("4.5.6") == 0
    frontend = root / "frontend/package.json"
    assert '"version": "4.5.6"' in frontend.read_text()
    frontend.write_text(frontend.read_text().replace('"version": "4.5.6"', '"version": "4.5.5"'))
    assert bump_version.check() == 1
