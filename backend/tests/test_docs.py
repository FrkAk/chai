"""The guides stay short, their links work and their commands and names are real.

Every relative link and image resolves, and every image in docs/images is used. The start
page and the README install chai with the same command. The MCP endpoint is spelled `/mcp/`,
and no earlier vocabulary appears outside the changelog: not in the docs, nor in the skills and
the agent workspace's instructions, where only a quoted phrase of the owner may use an earlier
word. Every route the pages name is served, and every operation they name exists: an MCP tool
where agents read it.
"""

import re
from pathlib import Path
from string import Template

from chai.cli.match import only_runner
from chai.web.build import NODE
from chai.web.interfaces import OPERATIONS, TRANSPORT_ONLY

ROOT = Path(__file__).resolve().parents[2]
GUIDES = sorted((ROOT / "docs").glob("*.md"))
PAGES = [
    ROOT / "README.md",
    ROOT / "AGENTS.md",
    ROOT / "CONTRIBUTING.md",
    ROOT / "SECURITY.md",
    *sorted((ROOT / ".claude" / "rules").glob("*.md")),
    *GUIDES,
    ROOT / "examples" / "README.md",
    ROOT / "examples" / "operator-workspace" / "README.md",
]
# What agents read: the served skills and the agent workspace's instructions.
AGENT_PAGES = [
    *sorted((ROOT / "skills").rglob("*.md")),
    ROOT / "examples" / "operator-workspace" / "AGENTS.md",
]
QUOTED = re.compile(r'"[^"\n]*"')
# A Markdown link or image, or the src of an HTML image.
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)|\bsrc=\"([^\"\s]+)\"")
# Names from inside the code that mean nothing to a reader of the guides.
RETIRED = ("inbox", "cover_letter", "default_in_cv", "knowledge_", "claims_", "responses_")


def slugs(path):
    """The anchors of a page's headings."""
    headings = re.findall(r"^#+ (.+)$", path.read_text(), re.MULTILINE)
    return {
        re.sub(r"\s+", "-", re.sub(r"[^\w\s-]", "", heading.lower()).strip())
        for heading in headings
    }


def words(path):
    """How many words a page shows: neither its HTML tags nor its comments."""
    return len(re.sub(r"<[^>]*>", "", path.read_text()).split())


def test_the_guides_stay_short():
    assert sum(words(path) for path in GUIDES) <= 5_800
    assert words(ROOT / "README.md") <= 600


QUICK_START = re.compile(r"<!-- quick-start\b.*?-->(.*?)<!-- /quick-start -->", re.DOTALL)
FENCE = re.compile(r"^```\w*\n(.*?)^```$", re.MULTILINE | re.DOTALL)


def quick_start(page):
    """The commands of a page's quick start: its fenced blocks between the markers."""
    found = QUICK_START.search(page.read_text())
    return found and FENCE.findall(found.group(1))


def test_every_quick_start_is_the_same_one_command():
    [command] = quick_start(ROOT / "docs/start.md")
    assert (
        command
        == "git clone --branch stable https://github.com/FrkAk/chai.git && cd chai && uv run chai\n"
    )
    assert quick_start(ROOT / "README.md") == [command]


def test_the_guides_name_the_node_that_a_start_asks_for():
    for page in ("README.md", "docs/start.md"):
        assert f"[Node {NODE}](https://nodejs.org/) or newer" in (ROOT / page).read_text(), page


def links(page):
    return [markdown or html for markdown, html in LINK.findall(page.read_text())]


def test_every_relative_link_and_image_resolves_and_every_image_is_used():
    missing = []
    for page in [*PAGES, ROOT / "CHANGELOG.md"]:
        for target in links(page):
            if re.match(r"[a-z]+:|#", target):
                continue
            path = (page.parent / target.split("#")[0]).resolve()
            if not path.exists():
                missing.append(f"{page.relative_to(ROOT)} -> {target}")
    assert not missing, missing
    # The social preview is uploaded in the settings of the repository.
    embedded = {ROOT / "docs/images/social-preview.png"} | {
        (page.parent / target).resolve()
        for page in PAGES
        for target in links(page)
        if not re.match(r"[a-z]+:|#", target)
    }
    unused = [
        path.name
        for path in sorted((ROOT / "docs" / "images").iterdir())
        if path.resolve() not in embedded
    ]
    assert not unused, unused


def test_every_guide_the_dashboard_links_to_exists():
    linked = {
        link
        for path in (ROOT / "frontend" / "src").rglob("*.ts*")
        for link in re.findall(r"/chai/blob/main/([^\"#]+)#([^\"]+)", path.read_text())
    }
    assert linked
    assert not [(page, anchor) for page, anchor in linked if anchor not in slugs(ROOT / page)]


def test_every_anchor_names_a_heading():
    bad = []
    for page in PAGES:
        for target in links(page):
            if re.match(r"[a-z]+:", target) or "#" not in target:
                continue
            name, anchor = target.split("#", 1)
            path = page if not name else (page.parent / name).resolve()
            if path.suffix != ".md" or not path.exists():
                continue
            if anchor not in slugs(path):
                bad.append(f"{page.relative_to(ROOT)} -> {target}")
    assert not bad, bad


def vocabulary(pages, text_of=lambda page: page.read_text()):
    """Earlier names and words in `pages`, and an MCP endpoint without its slash."""
    found = []
    for page in pages:
        text = text_of(page)
        if re.search(r"/mcp(?![/\w]|\.json)", text):
            found.append(f"{page.relative_to(ROOT)}: /mcp without its slash")
        for word in RETIRED:
            if word in text.lower():
                found.append(f"{page.relative_to(ROOT)}: {word}")
    return found


def test_one_vocabulary_and_the_mcp_endpoint_with_its_slash():
    assert not vocabulary(PAGES), vocabulary(PAGES)


def test_agents_read_the_same_vocabulary():
    found = vocabulary(AGENT_PAGES, lambda page: QUOTED.sub("", page.read_text()))
    assert not found, found


def test_no_page_and_no_screen_says_your_ai():
    """The program has a name, and where none is known it is "AI"."""
    screens = (ROOT / "frontend" / "src").rglob("*.ts*")
    service = (ROOT / "backend" / "chai").rglob("*.py")
    found = [
        str(page.relative_to(ROOT))
        for page in [*PAGES, *AGENT_PAGES, *screens, *service]
        if re.search(r"\byour\s+(own\s+)?(AI|agent|assistant)\b", page.read_text(), re.IGNORECASE)
    ]
    assert not found, found


# A route as the pages write it: `PATCH /jobs/{job_id}`, or any `/api/v1/...` path.
ROUTE = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE) (/[\w/{}.-]*)|/api/v1(/[\w/{}.-]*)")
SERVED = [
    *((method, path) for op in OPERATIONS for method, path in op.routes),
    *((method, path) for method, path, _ in TRANSPORT_ONLY),
]
TOOLS = {op.name for op in OPERATIONS if op.on_mcp}
RESOURCES = {op.name.split("_")[0] for op in OPERATIONS}
VERBS = {op.name.rsplit("_", 1)[1] for op in OPERATIONS}


def served(method, path):
    """Whether a route is served; a `{...}` segment of the route matches any value."""
    want = path.removeprefix("/api/v1").rstrip("/").split("/")
    for verb, route in SERVED:
        have = route.rstrip("/").split("/")
        if (
            method in (None, verb)
            and len(have) == len(want)
            and all(h == w or h.startswith("{") for h, w in zip(have, want, strict=True))
        ):
            return True
    return False


def test_every_route_named_is_served():
    unknown = []
    for page in [*PAGES, *AGENT_PAGES]:
        for method, path, api_path in ROUTE.findall(page.read_text()):
            if not served(method or None, path or api_path):
                unknown.append(f"{page.relative_to(ROOT)}: {method} {path or api_path}")
    assert not unknown, unknown


def test_every_operation_named_exists_and_agents_read_only_tools():
    unknown = []
    for page in [*PAGES, *AGENT_PAGES]:
        names = set(re.findall(r"`([a-z]+(?:_[a-z]+)+)`", page.read_text()))
        known = TOOLS if page in AGENT_PAGES else {op.name for op in OPERATIONS}
        for name in names - known:
            if name.split("_")[0] in RESOURCES and name.rsplit("_", 1)[1] in VERBS:
                unknown.append(f"{page.relative_to(ROOT)}: {name}")
    assert not unknown, unknown


def test_development_home_allows_job_checks(tmp_path, monkeypatch):
    """The documented development home must let the runner start outside Git."""
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    guide = (ROOT / "CONTRIBUTING.md").read_text()
    value = re.search(r'^export CHAI_HOME="([^"]+)"', guide, re.MULTILINE)[1]
    home = Path(Template(value).substitute(PWD=checkout, HOME=tmp_path)).resolve()
    assert home.is_relative_to(tmp_path) and home != tmp_path / ".chai"
    monkeypatch.setenv("CHAI_HOME", str(home))
    with only_runner():
        assert (home / "match.lock").exists()
