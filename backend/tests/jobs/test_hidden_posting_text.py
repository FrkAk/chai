"""Text a job page hides from its readers stays out of the posting text."""

import json
import time
from html import escape

import pytest

from chai.jobs.discovery.visible import html_text, visible_html
from chai.jobs.fetching import structured_posting


@pytest.mark.parametrize(
    "tag", ["h1", "h2", "h3", "h4", "h5", "h6", "caption", "article", "blockquote"]
)
def test_block_ends_before_the_first_requirement(tag):
    """Keep words on either side of a block separate."""
    assert html_text(f"About<{tag}>Requirements</{tag}>German required") == (
        "About{0}Requirements{0}German required".format("\n" if tag == "caption" else "\n\n")
    )


def test_plain_cells_in_a_row_stay_together():
    """Indentation between plain cells must not split a statement."""
    text = html_text(
        "<table><tr><th>Language</th><th>Status</th></tr>"
        "<tr><td>German</td>\n  <td>required</td></tr>"
        "<tr><td>English</td><td>optional</td></tr></table>"
        "<dl><dt>Hours</dt><dd>Full time</dd></dl>Benefits"
    )
    assert text == (
        "Language Status\nGerman required\nEnglish optional\n\nHours\nFull time\n\nBenefits"
    )


@pytest.mark.parametrize(
    ("cells", "expected"),
    [
        (
            (
                "<td><h2>Profile</h2><ul><li>Python</li><li>Fluent German</li>"
                "<li>English is a plus</li></ul></td>"
            ),
            "Profile\n\n- Python\n- Fluent German\n- English is a plus",
        ),
        (
            "<td><ul><li>Fluent German</li><li>Travel is optional</li></ul></td>",
            "- Fluent German\n- Travel is optional",
        ),
        (
            "<td><ul><li>Degree is a plus</li><li>Fluent German</li></ul></td>",
            "- Degree is a plus\n- Fluent German",
        ),
        (
            "<td>Tasks</td><td><ul><li>Write guides</li><li>Fluent German</li></ul></td>",
            "Tasks\n\n- Write guides\n- Fluent German",
        ),
        (
            "<td><p>Profile</p><p>Fluent\n German<br>Travel is optional</p></td>",
            "Profile\n\nFluent German\nTravel is optional",
        ),
    ],
)
def test_blocks_inside_cells_keep_requirements_separate(cells, expected):
    """A preference in another list item must not qualify a required language."""
    text = html_text(f"<table><tr>{cells}</tr></table>")
    assert text == expected


@pytest.mark.parametrize(
    "markup",
    [
        "<div hidden>SECRET</div>",
        '<div hidden="">SECRET</div>',
        '<div HIDDEN="hidden">SECRET</div>',
        '<div style="display:none">SECRET</div>',
        '<div style="color: red; DISPLAY : None !important;">SECRET</div>',
        '<span style="visibility:hidden">SECRET</span>',
        '<p style="Visibility: Hidden !IMPORTANT">SECRET</p>',
        "<template><p>SECRET</p></template>",
        "<noscript><p>SECRET</p></noscript>",
        '<div hidden style="font-size:0"><b style="font-size:1em">SECRET</b></div>',
        '<p style="font-size: 0">SECRET</p>',
        '<span style="font-size:0.0px !important">SECRET</span>',
        '<span class="note" style="font-size:.0em"><b>SECRET</b></span>',
        '<p style="font-size:0">SECRET<br class="x"><img class="x" style="font-size:9px"></p>',
        '<p style="font-size:0"><i class="x"></i>SECRET<i style="font-size:1em"></i></p>',
        '<div style="font-size:14px"><p style="font-size:0">SECRET &amp; <b>SECRET</b></p></div>',
        '<div style="font-size:0"><b class="x"><i style="font-size:0">SECRET</i></b></div>',
        '<div style="display:none !important; display:block">SECRET</div>',
        "<div hidden><div><p>SECRET</p></div><br><img src=a.png></div>",
        "<div hidden><div hidden>SECRET</div>SECRET</div>",
        "<div hidden><p>SECRET<p>SECRET</div>",
        "<ul><li hidden>SECRET</li></ul>",
        '<div\nstyle="display:none"\n>\nSECRET\n</div\n>',
        # A browser keeps the first of duplicate attributes.
        '<div style="display:none" style="display:block">SECRET</div>',
        '<p style="font-family:&quot;Open Sans&quot;; display:none">SECRET</p>',
    ],
)
def test_hidden_elements_are_dropped_with_their_content(markup):
    assert html_text(f"<p>Before</p>\n{markup}\n<p>After</p>") == "Before\n\nAfter"


@pytest.mark.parametrize(
    "markup",
    [
        # Readers see these.
        '<div aria-hidden="true">Kept</div>',
        '<div hidden="until-found">Kept</div>',
        "<details><summary>More</summary>Kept</details>",
        '<div hidden style="display:block">Kept</div>',
        '<div style="display:none; display:block">Kept</div>',
        '<div style="backface-visibility:hidden">Kept</div>',
        '<div style="visibility:hidden"><b style="visibility:visible">Kept</b></div>',
        '<div style="font-size:0"><span style="font-size:14px">Kept</span></div>',
        '<div style="font-size:0"><span style="font:14px Arial">Kept</span></div>',
        '<p style="font-size:0.8em; opacity:0.6">Kept</p>',
        # Columns without a gap: the size inside comes from a class or a font tag.
        '<div style="font-size:0"><div class="col">Kept</div></div>',
        '<div style="font-size:0"><font size="3">Kept</font></div>',
        '<div style="font-size:0"><div id="job">Kept</div></div>',
        # A page that fades its ad in sends all of it like this.
        '<div style="opacity:0; transform:translateY(20px)">Kept</div>',
        '<section style="opacity:0"><h2>Tasks</h2><p>Kept</p></section>',
        '<body style="display:none"><p>Kept</p></body>',
        # A void or self-closed element holds nothing.
        "<br hidden>Kept",
        '<img src=a.png style="display:none">Kept',
        "<input hidden>Kept",
        "<div hidden />Kept",
        # Without its own end tag an element takes nothing with it.
        "<div hidden>Kept",
        "<div><span hidden>Kept</div>",
        "<div hidden><div>Kept</div>",
        "<p hidden>x<div>Kept</div></p>",
        "<ul><li hidden>x<li>Kept</li></ul>",
        "<span hidden>x<span>y</span>Kept",
        "</div></p>Kept",
        '<p style="font-size:0">Kept',
        '<div><p style="font-size:0">x<div>Kept</div></p></div>',
        '<div style="font-size:0"><b class="x"></div>Kept',
        "<div hidden>Kept</div",
        # A block ends an open paragraph, whatever is open inside it.
        '<p>x <span style="display:none">S<div>Kept</div></span></p>',
        "<p hidden>x<center>Kept</center></p>",
        "<p hidden>x<div/>Kept</p>",
        '<div style="display:block" style="display:none">Kept</div>',
        '<div style="visibility:hidden"><b style="visibility:initial">Kept</b></div>',
        '<div style="visibility:hidden"><br style="visibility:inherit"/>Kept</div>',
        "<p>Know Vue: &lt;template&gt; Kept &lt;/template&gt; and more</p>",
        "Know Vue: &lt;template&gt; Kept &lt;/template&gt; and more",
        "<template>Kept",
        "<tr hidden>Kept</tr>",
        '<td style="display:none">Kept</td>',
    ],
)
def test_visible_or_doubtful_text_is_kept(markup):
    assert "Kept" in html_text(f"<p>Before</p>{markup}<p>After</p>")
    assert "After" in html_text(f"<p>Before</p>{markup}<p>After</p>")


def test_columns_stay_when_the_gap_between_them_is_removed():
    """Only the text that stands in the wrapper itself has no size."""
    columns = (
        '<div style="font-size:0">SECRET<div class="col">Full time <u>or part time</u></div>\n'
        'SECRET <span style="font-size:16px">Kiel</span> <font size="3">Days</font>SECRET</div>'
    )
    words = html_text(f"<p>Nurse</p>{columns}<p>Apply</p>").split()
    assert words == ["Nurse", "Full", "time", "or", "part", "time", "Kiel", "Days", "Apply"]


@pytest.mark.parametrize("size", ["0" * 200_000 + "9", "." + "0" * 200_000 + "!9"])
def test_a_long_size_takes_no_time(size):
    """A pattern that tries each split of the zeros would hold up all of chai for minutes."""
    started = time.process_time()
    html_text(f'<p style="font-size:{size}">Kept</p>')
    assert time.process_time() - started < 2


@pytest.mark.parametrize(
    "markup",
    [
        '<b style="font-size:0">' * 50_000 + "x" + "</b>" * 50_000,
        '<b style="font-size:0">x<i class="c">y</i></b>' * 50_000,
        '<b style="font-size:0">' + "x<i>y</i>" * 50_000 + "</b>",
        '<b style="font-size:0">x' * 50_000,
    ],
    ids=["nested", "repeated", "many texts in one", "unclosed"],
)
def test_many_elements_of_size_zero_take_no_time(markup):
    started = time.process_time()
    visible_html(markup)
    assert time.process_time() - started < 5


@pytest.mark.parametrize(
    ("markup", "expected"),
    [
        (
            '<p>About us</p>You will lead a team of ten in our R&D<div style="display:none">x</div>',
            "About us\n\nYou will lead a team of ten in our R&D",
        ),
        ("R&amp;D<span hidden>x</span>", "R&D"),
        (
            "Apply at https://example.org/?a=1&b=2<div hidden>x</div>",
            "Apply at https://example.org/?a=1&b=2",
        ),
        ("<p>About us</p>We work in R&D", "About us\n\nWe work in R&D"),
        ("a<div hidden>SECRET</div>b", "a\nb"),
    ],
)
def test_text_at_the_end_and_around_a_cut_block_is_whole(markup, expected):
    assert html_text(markup) == expected


@pytest.mark.parametrize("escapes", [1, 2])
def test_escaped_markup_is_cut_before_its_attributes_are_unescaped(escapes):
    markup = (
        "Intro<p>Before</p>"
        '<p style="font-family:&quot;Open Sans&quot;; display:none">SECRET</p>'
        "<p>Vue &lt;template&gt; tags &lt;/template&gt; too</p>"
    )
    for _ in range(escapes):
        markup = escape(markup)

    result = html_text(markup)

    assert "SECRET" not in result
    assert result.startswith("Intro\n\nBefore\n\nVue") and "tags" in result


@pytest.mark.parametrize("escapes", [1, 2])
@pytest.mark.parametrize(
    ("opening", "closing"),
    [
        ("<div hidden>", "</div>"),
        ('<span style="display:none">', "</span>"),
        ("<template>", "</template>"),
        ("<div hidden><div>SECRET</div>", "</div>"),
    ],
)
def test_hidden_text_in_an_escaped_ad_stays_hidden_before_a_site_footer(opening, closing, escapes):
    """The site adds its paragraph after the whole ad has been escaped."""
    ad = f"<div><p>Build</p>{opening}SECRET{closing}<p>End</p></div>"
    for _ in range(escapes):
        ad = escape(ad)
    assert html_text(ad + "<p>More</p>") == "Build\n\nEnd\n\nMore"


def test_text_around_a_hidden_element_stays():
    result = html_text('<div>One<div hidden>SECRET</div><br hidden>Two</div><p style="">Three</p>')
    assert "SECRET" not in result
    assert result.replace("\n", "") == "OneTwoThree"


def test_a_url_import_reads_only_the_visible_description():
    description = "<p>" + "Plan the ward rota with the team. " * 20 + "</p>"
    node = {
        "@type": "JobPosting",
        "title": "Nurse",
        "description": description + '<div style="display:none">SECRET</div>',
    }
    page = f'<script type="application/ld+json">{json.dumps(node)}</script>'

    posting = structured_posting(page.encode())["posting"]

    assert "ward rota" in posting and "SECRET" not in posting
