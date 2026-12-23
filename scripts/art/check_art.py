"""Check the dashboard's pixel art: every building keeps the art rules
(scripts/art/check_buildings.py), every picture is exactly what the kit draws, and the
moving pictures of the README show the same art (scripts/art/banner.py).

    uv run python scripts/art/check_art.py

Draws all art into a temporary folder and compares pixels, not files: the same picture
compresses to other bytes with another version of Pillow or zlib.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / "frontend/public/assets/art"
TOOLS = Path(__file__).resolve().parent


def names(folder):
    """Every file below a folder, by its path from there."""
    return {str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file()}


def same(first, second):
    """Whether two files hold the same picture or the same JSON."""
    if first.suffix == ".json":
        return json.loads(first.read_text()) == json.loads(second.read_text())
    with Image.open(first) as one, Image.open(second) as other:
        return one.size == other.size and (
            one.convert("RGBA").tobytes() == other.convert("RGBA").tobytes()
        )


def differences(art, drawn):
    """One line for each file that the kit does not draw like this."""
    ours, theirs = names(art), names(drawn)
    return [
        *(f"{name}: not drawn by the kit" for name in sorted(ours - theirs)),
        *(f"{name}: missing" for name in sorted(theirs - ours)),
        *(
            f"{name}: differs from what the kit draws"
            for name in sorted(ours & theirs)
            if not same(art / name, drawn / name)
        ),
    ]


def main():
    """Check the rules, then compare every picture."""
    rules = subprocess.run([sys.executable, TOOLS / "check_buildings.py"], check=False, timeout=120)
    if rules.returncode:
        raise SystemExit(rules.returncode)
    import banner
    import pixelkit

    for name, svg in banner.pictures().items():
        if (banner.OUT / name).read_text() != svg:
            raise SystemExit(f"Join {name} again: uv run python scripts/art/banner.py")
    with tempfile.TemporaryDirectory() as folder:
        pixelkit.OUT = folder
        pixelkit.main()
        found = differences(ART, Path(folder))
    if found:
        print("\n".join(found))
        raise SystemExit("Draw the art again: uv run python scripts/art/pixelkit.py")
    print(f"Every picture is what the kit draws: {len(names(ART))} files.")


if __name__ == "__main__":
    main()
