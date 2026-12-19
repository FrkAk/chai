"""The text of an ad keeps its headings, paragraphs and lists, the same from each source."""

import json
from html import escape

import httpx
import pytest

from chai.actors import OWNER, acting_as
from chai.jobs.discovery import feeds
from chai.jobs.discovery.visible import html_text, plain_text
from chai.jobs.fetching import ats_posting, structured_posting
from discovery_fixtures import patch_discovery

from .test_verdicts import item, judge, ws  # noqa: F401

HTML = (
    "<div><p>At <strong>Isarwerk Data</strong> we help engineers look at their machines.</p></div>\n"
    "<h3><strong>What you do:</strong></h3>\n"
    "<ul>\n  <li><strong>Delivery:</strong> Lead <a href='https://example.org'>projects</a> with\n"
    "    customers.</li>\n  <li><p>Write Python and Go.</p></li>\n</ul>\n"
    "<p><strong>Dein Profil</strong></p>"
    "<ul><li>3 bis 5 Jahre Erfahrung</li><li>Sehr gutes Deutsch</li></ul>"
    "<p>Pay: EUR 75,000 to 90,000.<br>Place: Munich</p>"
)
TEXT = """At Isarwerk Data we help engineers look at their machines.

What you do:

- Delivery: Lead projects with customers.
- Write Python and Go.

Dein Profil

- 3 bis 5 Jahre Erfahrung
- Sehr gutes Deutsch

Pay: EUR 75,000 to 90,000.
Place: Munich"""
# How chai stored the same ad before it kept lists and empty lines.
STORED = "\n".join(line.removeprefix("- ") for line in TEXT.splitlines() if line)


def test_an_ad_keeps_its_headings_paragraphs_and_lists():
    assert html_text(HTML) == TEXT
    assert html_text(TEXT) == plain_text(TEXT) == TEXT


def test_an_ad_reads_the_same_from_a_board_and_from_its_address(monkeypatch):
    """A site may send the plain text itself, with its own list marks."""
    row = {"id": "1", "title": "Engineer", "jobUrl": "https://jobs.ashbyhq.com/example/1"}
    plain = TEXT.replace("\n- ", "\n\n • ") + "\r\n"
    patch_discovery(
        monkeypatch,
        "fetch_bytes",
        lambda *args, **kwargs: (
            httpx.Response(200, json={"jobs": [row | {"descriptionPlain": plain}]}).content
        ),
    )
    (posting,) = feeds.fetch_postings(
        {"kind": "ashby", "name": "Isarwerk Data", "config": {"board": "example"}}
    )
    assert posting["posting"] == TEXT

    ashby = httpx.Response(200, json={"jobs": [row | {"descriptionHtml": HTML}]}).content
    assert ats_posting("ashby", ashby, "1")["posting"] == TEXT
    node = httpx.Response(200, json={"@type": "JobPosting", "description": HTML}).text
    page = f'<script type="application/ld+json">{node}</script>'
    assert structured_posting(page.encode())["posting"] == TEXT


@pytest.mark.parametrize(
    ("markup", "text"),
    [
        (
            "<div>Role</div>\n<div>&nbsp;</div><div>Build</div><div>APIs<br></div>",
            "Role\n\nBuild\nAPIs",
        ),
        ("Role<br><br>Build<br>APIs", "Role\n\nBuild\nAPIs"),
        ("<li>One</li>\n<li>Two</li>", "- One\n- Two"),
        ("<ul><li>Tools<ul><li>Git</li></ul></li><li></li></ul>End", "- Tools\n- Git\n\nEnd"),
        ("<ul><li>Own<br>Lead</li><li>• Test</li></ul>", "- Own\nLead\n- Test"),
        ("<p>• One</p><p>• Two</p><p>End</p>", "- One\n- Two\n\nEnd"),
        ("<p>Tasks:\n- One\n- Two</p><p>We\nbuild</p>", "Tasks:\n- One\n- Two\n\nWe build"),
        # Somebody wrote plain text and marked one word in it, or put one element around it.
        ("Role\n<b>Build</b> APIs\n\n\nEnd", "Role\nBuild APIs\n\nEnd"),
        ("<div>Role\nBuild</div>", "Role\nBuild"),
        ("<b>Role</b>\n<b>Build</b>", "Role\nBuild"),
        ("Role\n\nWe build<br>APIs", "Role\n\nWe build\nAPIs"),
    ],
)
def test_lines_stand_as_on_the_page(markup, text):
    assert html_text(markup) == text


def test_markup_in_an_ad_never_reaches_the_text():
    hostile = '<img src=x onerror="alert(1)"><ul><li><script>alert(2)</script>Go</li></ul>'
    assert html_text(hostile) == "- Go"


@pytest.mark.parametrize("escapes", [1, 2])
def test_a_site_adds_a_link_after_an_escaped_ad(escapes):
    """The ad keeps its paragraphs and lists. Its hidden text stays out."""
    ad = (
        "<div><p>We build <strong>tools</strong>.</p></div>"
        '<p style="font-family:&quot;Open Sans&quot;; display:none">Private</p>'
        "<ul><li>Design</li><li>Test<span hidden>Private</span></li></ul>"
        "<p>The &lt;script&gt; tag, List&lt;String&gt; and &lt;your name&gt;.</p>"
    )
    for _ in range(escapes):
        ad = escape(ad)
    text = "We build tools.\n\n- Design\n- Test\n\nThe <script> tag, List<String> and <your name>."
    page = f'  {ad}\n<p><a href="https://example.org">More jobs</a></p>'
    assert html_text(page) == text + "\n\nMore jobs"


@pytest.mark.parametrize(
    ("wrapper", "example"),
    [
        ("<p>{}</p>", "Know <div>, <p>, <br> and the <script> tag. German required."),
        ("<pre><code>{}</code></pre>", "<div>List<String> by <your name></div>"),
        ("<code>{}</code>", "<p>List<String> by <your name></p>"),
        ("<pre>{}</pre>", "<div>List<String> by <your name></div>"),
        ("<p>{}</p>", "<div> and </section> are tags. German required."),
    ],
)
def test_examples_in_real_elements_stay_literal(wrapper, example):
    """A tag in a code sample or sentence must not hide a requirement."""
    page = wrapper.format(escape(example))
    assert html_text(page) == example


@pytest.mark.parametrize(
    "sentence",
    [
        "<div> and </div> surround the <script> tag. German required.",
        "Know the <script> tag. German required.",
        "Use List<String> by <your name>.",
    ],
)
def test_a_tag_named_in_prose_keeps_the_rest_of_the_ad(sentence):
    """Neither a pair in a sentence nor a pair across a real tag makes an escaped ad."""
    words = escape(sentence)
    footer = "<p>Pay weekly.</p>"
    assert html_text(words + footer) == sentence + "\n\nPay weekly."
    paragraph = f"<p>{words}</p>"
    assert html_text(paragraph + footer) == sentence + "\n\nPay weekly."
    page = escape("<div>") + paragraph + escape("</div>") + footer
    assert html_text(page) == f"<div>\n\n{sentence}\n\n</div>\n\nPay weekly."


def test_an_unclosed_script_name_does_not_hide_a_requirement():
    """A closing paragraph alone does not make this a complete ad."""
    ad = "<p>Know the <script> tag. German required.</p>"
    assert html_text(escape(ad) + "<p>More</p>") == ad + "\n\nMore"


def test_only_the_escaped_ad_before_the_first_real_tag_is_read_as_markup():
    """The footer keeps its own quoting and any examples that follow it."""
    note = (
        "<p>The &lt;script&gt; tag. German required.</p>"
        '<span style="font-family:&quot;Open Sans&quot;; display:none">Private</span>'
    )
    page = escape("<p>Build</p>") + note + escape("<p>Test</p>")
    assert html_text(page) == "Build\n\nThe <script> tag. German required.\n\n<p>Test</p>"


def test_a_site_paragraph_keeps_its_example_after_an_escaped_ad():
    """A complete ad cannot turn a tag in the footer into a hidden element."""
    example = "<template>Vue skills</template> required."
    page = escape("<p>Build</p>") + f"<p>{escape(example)}</p>"
    assert html_text(page) == "Build\n\n" + example


@pytest.mark.parametrize(
    ("markup", "text"),
    [
        (
            "<p>Teach how the &amp;lt;script&amp;gt; element works.</p><p>German required.</p>",
            "Teach how the <script> element works.\n\nGerman required.",
        ),
        ("<p>The &lt;style&gt; tag</p><p>R&amp;amp;D</p>", "The <style> tag\n\nR&D"),
        (
            "<p>The &amp;lt;script&amp;gt; tag</p><p>&amp;lt;div&amp;gt;, &amp;lt;/div&amp;gt;</p>Go",
            "The <script> tag\n\n<div>, </div>\n\nGo",
        ),
        (
            "<p>Explain &#x003C;style&#x003E; to us.</p><p>German</p>",
            "Explain <style> to us.\n\nGerman",
        ),
        ("Know the &lt;script&gt; element.\n\nGerman", "Know the <script> element.\n\nGerman"),
        ("<p>Use &lt;div&gt; and &lt;/div&gt; here.</p>", "Use <div> and </div> here."),
        # The whole ad is escaped, once or twice, and it names a tag.
        (escape("<p>&lt;template&gt;Words&lt;/template&gt;</p>"), "<template>Words</template>"),
        ("&lt;p&gt;The &amp;lt;script&amp;gt; tag&lt;/p&gt;&lt;p&gt;Go", "The <script> tag\n\nGo"),
        ("&amp;lt;p&amp;gt;R&amp;amp;amp;D&amp;lt;/p&amp;gt;Go", "R&D\n\nGo"),
        ("&lt;p&gt;Go&lt;/p&gt;&lt;script&gt;bad()&lt;/script&gt;", "Go"),
    ],
)
def test_a_tag_that_an_ad_only_names_takes_no_text_with_it(markup, text):
    """A tag named in the text stays a word, even if the whole ad is escaped."""
    page = json.dumps({"@type": "JobPosting", "description": markup}).replace("</", "<\\/")
    page = f'<script type="application/ld+json">{page}</script>'
    assert structured_posting(page.encode())["posting"] == html_text(markup) == text


def read_again(workspace, posting, **fields):
    """The job after its source sent this text."""
    job = {"title": "Engineer", "company": "Isarwerk Data", "url": "https://example.org/jobs/1"}
    return workspace.ingest_job({**job, "posting": posting, **fields}, metadata_origin="provider")


def test_a_new_layout_of_an_ad_keeps_the_answers_about_it(ws):  # noqa: F811
    """Only the layout changed, so nothing is checked again and nobody is told of a change."""
    job = read_again(ws, STORED)
    quote = "Write Python and Go. Dein Profil 3 bis 5 Jahre Erfahrung"
    assert judge(ws, item(job, "fits", (quote, "yes")))["succeeded"] == 1

    again = read_again(ws, TEXT)
    assert again["id"] == job["id"] and again["posting"] == TEXT
    assert again["content_version"] == job["content_version"]
    assert not again["verdict"]["outdated"] and again["verdict"]["quotes"] == [quote]
    assert not ws.db.all("SELECT 1 FROM events WHERE kind='job_refreshed'")
    copied = "- Write Python and Go.\n\nDein Profil\n\n- 3 bis 5 Jahre"
    assert judge(ws, item(again, "fits", (copied, "yes")))["succeeded"] == 1
    assert ws.get_job(job["id"])["verdict"]["rows"][0]["found"]

    changed = read_again(ws, TEXT.replace("Go", "Rust"))
    assert changed["content_version"] == job["content_version"] + 1
    assert changed["verdict"]["outdated"]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("1 - 2 years of Python", "12 years of Python"),
        ("1 - 2 years of Python", "1 2 years of Python"),
        ("3.5 days in Munich", "35 days in Munich"),
        ("3 5 days in Munich", "35 days in Munich"),
        ("Work at -5 °C", "Work at 5 °C"),
        ("German is\nnot needed", "German is\nneeded"),
        ("Talks at C - level", "Talks at C level"),
        ("Python * optional", "Python optional"),
    ],
)
def test_other_words_numbers_or_signs_are_no_new_layout(ws, before, after):  # noqa: F811
    """Only a list mark at the start of a line may come or go."""
    job = read_again(ws, f"Your profile\n{before}")
    assert judge(ws, item(job, "fits", (before, "yes")))["succeeded"] == 1
    changed = read_again(ws, f"Your profile\n\n- {after}")
    assert changed["content_version"] == job["content_version"] + 1
    assert changed["verdict"]["outdated"]


def test_an_ad_that_becomes_whole_is_checked_again(ws):  # noqa: F811
    """The person confirms the stored part as the whole ad, which can change the answer."""
    job = read_again(ws, STORED, metadata={"description_complete": False})
    with acting_as(OWNER):
        fixed = ws.update_job(job["id"], {"expected_version": job["version"], "posting": TEXT})
    assert fixed["content_version"] == job["content_version"] + 1


def test_an_ad_stored_without_lists_is_still_found_twice(workspace):
    """The words are the same, so the two texts count as one."""
    first = read_again(workspace, "\n".join([STORED] * 3))
    texts = [("9", "\n".join([STORED] * 3)), ("10", "\n\n".join([TEXT] * 3))]
    same, listed = (
        read_again(workspace, text, url=f"https://example.net/ads/{number}")["signals"]["duplicate"]
        for number, text in texts
    )
    assert listed == same and listed["job_id"] == first["id"]
