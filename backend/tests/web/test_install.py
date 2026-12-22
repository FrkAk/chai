"""What a browser reads to install chai as an app."""

import json
import re
import shutil
import struct
from pathlib import Path

from fastapi.testclient import TestClient

from chai.web.app import create_app
from conftest import BASE_URL

FRONTEND = Path(__file__).parents[3] / "frontend"


def test_a_browser_gets_the_manifest_and_its_icons_without_signing_in(
    tmp_path, monkeypatch, owned_database
):
    """The page names the manifest, its policy allows it, and each icon has its size."""
    workspace = shutil.copy(owned_database, tmp_path / "served.sqlite")
    shutil.copy(FRONTEND / "index.html", tmp_path)
    shutil.copytree(FRONTEND / "public/assets", tmp_path / "assets")
    monkeypatch.setenv("CHAI_FRONTEND", str(tmp_path))
    browser = TestClient(create_app(workspace, start_worker=False), base_url=BASE_URL)
    page = browser.get("/")
    # Without a manifest-src the browser takes default-src for the manifest.
    policy = page.headers["content-security-policy"]
    assert policy.startswith("default-src 'self';") and "manifest-src" not in policy
    [link] = re.findall(r'<link rel="manifest" href="([^"]+)"', page.text)
    served = browser.get(link)
    assert served.headers["content-type"] == "application/manifest+json"
    manifest = json.loads(served.text)
    assert (manifest["name"], manifest["display"]) == ("Chai", "minimal-ui")
    assert {manifest[key] for key in ("id", "start_url", "scope")} == {"/"}
    assert f'<meta name="theme-color" content="{manifest["theme_color"]}"' in page.text
    assert [icon["sizes"] for icon in manifest["icons"]] == ["192x192", "512x512"]
    for icon in manifest["icons"]:
        image = browser.get(icon["src"])
        assert image.headers["content-type"] == icon["type"] == "image/png"
        assert "{}x{}".format(*struct.unpack(">II", image.content[16:24])) == icon["sizes"]
