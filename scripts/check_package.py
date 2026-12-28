"""Check that the project description is the same everywhere, then smoke an
installed wheel outside the checkout, using the current dev dependencies.

    python3 scripts/check_package.py              # the description only
    python3 scripts/check_package.py dist/*.whl   # and the wheel
"""

import argparse
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Each copy of the description: the file and a pattern whose group holds it.
DESCRIPTIONS = [
    ("frontend/index.html", r'<meta\s+name="description"\s+content="([^"]*)"'),
]


def check_descriptions(root=ROOT):
    """Fail unless every copy equals the description in pyproject.toml."""
    with open(root / "pyproject.toml", "rb") as file:
        expected = tomllib.load(file)["project"]["description"]
    for path, pattern in DESCRIPTIONS:
        found = re.findall(pattern, (root / path).read_text(encoding="utf-8"))
        if len(found) != 1:
            raise SystemExit(f"{path}: expected one description, found {len(found)}")
        if html.unescape(found[0]) != expected:
            raise SystemExit(
                f"{path}: the description differs from pyproject.toml's:\n"
                f"  {found[0]}\n  {expected}"
            )
    return expected


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("wheel", type=Path, nargs="?")
    parser.add_argument("--uv", default="uv")
    args = parser.parse_args()
    check_descriptions()
    if args.wheel is None:
        print("The description matches in every file.")
        return
    wheel = args.wheel.resolve()
    repository = ROOT
    tracked = subprocess.check_output(
        ["git", "ls-files", "-z", "backend/chai"], cwd=repository, text=True
    ).split("\0")
    with zipfile.ZipFile(wheel) as package:
        distribution, version, _ = wheel.stem.split("-", 2)
        licenses = f"{distribution}-{version}.dist-info/licenses"
        members = {name: Path(name).relative_to("backend").as_posix() for name in tracked if name}
        for name in ("LICENSE", "UPSTREAMS.md"):
            members[name] = f"{licenses}/{name}"
        for name, member in members.items():
            assert package.read(member) == (repository / name).read_bytes(), (
                f"Stale package: {name}"
            )
        for name in (
            "chai/store/schema.sql",
            "chai/_vendor/sites/LICENSE",
            "chai/LICENSE-unicode.txt",
            # The demo workspace's CV and letter (chai.demo).
            "chai/demo/demo-cv.pdf",
            "chai/demo/demo-letter.pdf",
            "chai/demo/demo-letter-meridian.pdf",
            "chai/demo/demo-letter-fernhill.pdf",
        ):
            assert name in package.namelist(), f"Missing package resource: {name}"
    with tempfile.TemporaryDirectory(prefix="chai-installed-") as directory:
        target = Path(directory) / "site-packages"
        subprocess.run(
            [
                args.uv,
                "pip",
                "install",
                "--python",
                sys.executable,
                "--no-deps",
                "--target",
                str(target),
                str(wheel),
            ],
            check=True,
        )
        # Changing cwd and replacing PYTHONPATH prevents a source checkout from
        # masking missing wheel resources or an incorrectly packaged import.
        probe = """
import json
from importlib.metadata import version
from pathlib import Path
from fastapi.testclient import TestClient
import chai
from chai.web.app import create_app
assert Path(chai.__file__).resolve().is_relative_to(Path.cwd().resolve())
app = create_app(Path.cwd() / 'installed.sqlite', start_worker=False)
app.state.auth.setup('synthetic-package-password')
token = app.state.auth.create_token('synthetic-package-probe')['token']
with TestClient(app, base_url='http://127.0.0.1') as client:
    response = client.get('/api/v1/capabilities', headers={'Authorization': 'Bearer ' + token})
    response.raise_for_status()
    capabilities = response.json()
    assert capabilities['version'] == version('chai') == chai.__version__
    assert capabilities['operations']
    assert client.get('/health').json()['status'] == 'ok'
# The demo workspace seeds from the installed package data.
from chai.demo import seed_demo
demo = create_app(Path.cwd() / 'demo.sqlite', start_worker=False)
demo.state.auth.setup('synthetic-package-password')
seed_demo(demo)
files = demo.state.workspace.db.one("SELECT count(*) AS n FROM files")['n']
assert files
print(json.dumps({'installed_version': version('chai'),
                  'operation_count': len(capabilities['operations']),
                  'capabilities_status': response.status_code,
                  'demo_files': files,
                  'package_origin': str(Path(chai.__file__).resolve().relative_to(Path.cwd().resolve()))}))
"""
        completed = subprocess.run(
            [sys.executable, "-c", probe],
            check=False,
            cwd=directory,
            env={
                **os.environ,
                "PYTHONPATH": str(target),
                "CHAI_EXAMPLES": str(repository / "examples"),
            },
            text=True,
            capture_output=True,
        )
        if completed.returncode:
            raise RuntimeError(completed.stderr)
        result = json.loads(completed.stdout)
        result["source_files_verified"] = len(list(filter(None, tracked)))
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
