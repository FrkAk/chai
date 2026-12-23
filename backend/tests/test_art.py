"""The dashboard's pixel art keeps its rules and is exactly what its kit draws."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_pictures_keep_the_rules_and_are_what_the_kit_draws():
    """Run the check a contributor runs after changing the art."""
    checked = subprocess.run(
        [sys.executable, ROOT / "scripts/art/check_art.py"],
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr
