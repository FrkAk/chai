"""Join the art of the street and the desk to the moving pictures of the README.

    uv run python scripts/art/banner.py

The pictures are those of the dashboard. Three screen pixels show one art pixel at every width:
a narrow page shows less of the street and never a smaller one. An SVG moves on GitHub
without a script, and stands still for a person who asked for less motion.
"""

from base64 import b64encode
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / "frontend/public/assets/art"
OUT = ROOT / "docs/images"
SCALE, HEIGHT, END = 3, 104, 402  # 104 rows of art; the last lot ends in column 402
STYLE = f"""
image{{image-rendering:pixelated;transform-box:fill-box}}
.right,.left{{transform:translateX(-60px)}}
@media(prefers-reduced-motion:no-preference){{
.film{{animation:film 2s steps(4) infinite}}
.cat{{animation:cat 12s step-end infinite}}
.snow{{animation:snow 42s steps({HEIGHT}) infinite}}
.right{{animation:right 48s 2s infinite}}
.left{{animation:left 48s 26s infinite}}
}}
@keyframes film{{to{{transform:translateX(-100%)}}}}
@keyframes cat{{80%{{transform:translateX(-18px)}}83%{{transform:none}}
86%{{transform:translateX(-36px)}}88%{{transform:none}}
91%{{transform:translateX(-54px)}}96%{{transform:none}}}}
@keyframes snow{{from{{transform:translateY(-{HEIGHT}px)}}}}
@keyframes right{{0%{{animation-timing-function:steps({END + 60})}}
35%,to{{transform:translateX({END}px)}}}}
@keyframes left{{0%{{transform:translateX({END}px);animation-timing-function:steps({END + 60})}}
35%,to{{transform:translateX(-60px)}}}}
"""


def picture(name, x, y, width, height, more=""):
    """One picture of the dashboard, with its corner at `x`, `y`."""
    data = b64encode((ART / f"{name}.png").read_bytes()).decode()
    return (
        f'<image x="{x}" y="{y}" width="{width}" height="{height}"{more} '
        f'href="data:image/png;base64,{data}"/>'
    )


def film(name, x, y, width, height, kind="film", rows=1):
    """A window onto a strip of four frames, the first of `rows`."""
    strip = picture(f"motion/{name}", 0, 0, 4 * width, rows * height, f' class="{kind}"')
    return f'<svg x="{x}" y="{y}" width="{width}" height="{height}">{strip}</svg>'


def svg(size, parts):
    """The parts in one style, three times as large as they are drawn."""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" {size}><style>{STYLE}</style>'
        f'<g transform="scale({SCALE})">{"".join(parts)}</g></svg>\n'
    )


def tiles(name, width, rows=1):
    """A picture again and again over the street. Safari draws no picture in a pattern."""
    key = Path(name).name
    first = picture(name, 0, 0, width, HEIGHT, f' id="{key}"')
    more = (
        f'<use href="#{key}" x="{x}" y="{y * HEIGHT}"/>'
        for y in range(rows)
        for x in range(0, END, width)
        if x or y
    )
    return first + "".join(more)


def street():
    """The tea house, whose sign says chai, then the buildings of some applications.

    GitHub shows 279 columns, 337 on the README's own page and 108 on a phone 390 pixels
    wide. No building is cut at any of these.
    """
    parts = [
        tiles("scene/background-dawn", 360),
        picture("scene/sun-moon-dawn", 73, 8, 16, 16),
        f'<g class="snow">{tiles("motion/snow-dawn", 120, 2)}</g>',
        film("teahouse-open-dawn", 0, 0, 60, HEIGHT),
        film("windworks-applied-dawn", 102, 0, 60, HEIGHT),
        film("bakery-offer-dawn", 162, 0, 60, HEIGHT),
        film("lighthouse-applied-dawn", 222, 0, 60, HEIGHT),
        film("kiln-applied-dawn", 282, 0, 60, HEIGHT),
        picture("buildings/twintowers-interview-dawn", 342, 0, 60, HEIGHT),
        picture("scene/person-dawn", 60, 68, 16, 24),
        film("cat-orange-dawn", 83, 74, 18, 14, "cat", 4),
        f'<g class="right">{film("tram-munich-dawn", 0, 76, 56, 24)}</g>',
        f'<g class="left">{film("tram-istanbul-dawn", 0, 76, 56, 24)}</g>',
    ]
    return svg(f'height="{SCALE * HEIGHT}"', parts)


def desk():
    """The things on the desk: a glass of tea, books and the cat."""
    parts = [
        film("tea-dawn", 0, 0, 12, 17),
        picture("scene/books-dawn", 16, 2, 22, 15),
        film("cat-orange-dawn", 46, 3, 18, 14, "cat", 4),
    ]
    return svg(f'width="{SCALE * 64}" height="{SCALE * 17}"', parts)


def pictures():
    """The text of each file, by its name."""
    return {"street.svg": street(), "desk.svg": desk()}


if __name__ == "__main__":
    for name, text in pictures().items():
        (OUT / name).write_text(text)
