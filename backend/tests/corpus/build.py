"""Render the corpus CVs: each persona.json in its layout to personas/<id>/cv.pdf, and the
scanned CV without a text layer to negatives/scan.pdf.

Run by hand after changing what a CV prints (a persona, a layout, this file or the
corpus models), then commit the PDFs and manifest.json (the tests read only those, so no
test needs a browser). It prints only the PDFs whose page or print script changed since
manifest.json; ``--all`` prints every one:

    npm ci --ignore-scripts --prefix frontend
    PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/usr/bin/google-chrome \\
        uv run python backend/tests/corpus/build.py

The PDFs print through the dashboard's Playwright in a
Chromium, in the system's Liberation and Carlito fonts (the metric twins of Arial, Times
and Calibri that real CVs are set in; a machine without them prints in a fallback).
manifest.json pins each PDF's SHA-256, the digest of the page and print script it was
printed from, and the Playwright and browser that printed it.
"""

import argparse
import calendar
import hashlib
import json
import subprocess
import sys
import tempfile
from html import escape
from itertools import zip_longest
from pathlib import Path
from string import Template

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from corpus_fixtures import CORPUS, SCANNED, SIDEBAR, personas

FRONTEND = CORPUS.parents[2] / "frontend"
WORDS = {
    "de": {
        "cv": "Lebenslauf",
        "personal": "Persönliche Daten",
        "contact": "Kontakt",
        "name": "Name",
        "address": "Anschrift",
        "phone": "Telefon",
        "email": "E-Mail",
        "birth_date": "Geburtsdatum",
        "nationality": "Staatsangehörigkeit",
        "marital_status": "Familienstand",
        "now": "heute",
        "current": "Aktuell",
        "months": [
            "Jan.",
            "Feb.",
            "März",
            "Apr.",
            "Mai",
            "Juni",
            "Juli",
            "Aug.",
            "Sep.",
            "Okt.",
            "Nov.",
            "Dez.",
        ],
    },
    "en": {
        "cv": "Curriculum Vitae",
        "personal": "Personal details",
        "contact": "Contact",
        "name": "Name",
        "address": "Address",
        "phone": "Phone",
        "email": "Email",
        "birth_date": "Date of birth",
        "nationality": "Nationality",
        "marital_status": "Marital status",
        "now": "present",
        "current": "Current",
        "months": [
            "Jan",
            "Feb",
            "Mar",
            "Apr",
            "May",
            "Jun",
            "Jul",
            "Aug",
            "Sep",
            "Oct",
            "Nov",
            "Dec",
        ],
    },
}
# A Node script: print each job's HTML to its PDF in one browser; a scan job prints a
# JPEG screenshot of the first page instead of the page's text. Prints the browser version.
# It runs as `node -e` in frontend: only an inline script resolves `playwright`
# from the working directory's node_modules.
PRINT = """
import { readFileSync } from "node:fs";
import { chromium } from "playwright";

const jobs = JSON.parse(readFileSync(process.argv[1], "utf8"));
const browser = await chromium.launch({
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
});
try {
  const page = await browser.newPage({ viewport: { width: 794, height: 1123 } });
  for (const job of jobs) {
    await page.goto(job.html, { waitUntil: "load" });
    await page.evaluate(() => document.fonts.ready);
    if (job.scan) {
      await page.addStyleTag({ content: "body { padding: 16mm 18mm; }" });
      const image = (await page.screenshot({ type: "jpeg", quality: 45 })).toString("base64");
      await page.setContent(
        "<style>@page { size: A4; margin: 0 } body { margin: 0 }" +
          " img { display: block; width: 210mm; height: 297mm }</style>" +
          `<img src="data:image/jpeg;base64,${image}">`,
      );
    }
    await page.pdf({ path: job.pdf, preferCSSPageSize: true, printBackground: true });
  }
  console.log(browser.version());
} finally {
  await browser.close();
}
"""


def printed_dates(entry, persona):
    """An entry's dates as the persona's layout prints them: in Europass form on a Europass
    CV, in words on a plain one and numeric on the others."""
    if entry.printed_dates is not None:
        return entry.printed_dates
    if entry.dates is None:
        return ""
    words = WORDS[persona.language]
    europass = persona.layout == "europass"

    def one(value, end=False):
        """One date of the entry."""
        year, _, month = value.partition("-")
        if not month:
            return year
        if europass:
            day = calendar.monthrange(int(year), int(month))[1] if end else 1
            return f"{day:02d}/{month}/{year}"
        if persona.layout == "plain":
            return f"{words['months'][int(month) - 1]} {year}"
        return f"{month}/{year}"

    dates = entry.dates
    if dates.kind == "single":
        return one(dates.start)
    last = words["current" if europass else "now"] if dates.current else None
    span = f"{one(dates.start)} – {last or one(dates.end, end=True)}"
    return f"[ {span} ]" if europass else span


def sections(entries):
    """The entries grouped by the heading they print under, in order."""
    groups = []
    for entry in entries:
        if not groups or groups[-1][0] != entry.section:
            groups.append((entry.section, []))
        groups[-1][1].append(entry)
    return groups


def line(entry):
    """An undated entry's one printed line: its title, with its skills after a colon; an
    entry titled as its section's heading prints only its skills."""
    title = "" if entry.skills and entry.title == entry.section else entry.title
    return escape(": ".join(part for part in (title, ", ".join(entry.skills)) if part))


def bullets(entry):
    """The entry's highlights as a list."""
    if not entry.highlights:
        return ""
    return "<ul>" + "".join(f"<li>{escape(item.text)}</li>" for item in entry.highlights) + "</ul>"


def where(entry):
    """The entry's organization and place."""
    return escape(", ".join(part for part in (entry.organization, entry.location) if part))


def personal(persona, words):
    """(label, value) of each personal line: contact and the printed-only data."""
    data = persona.printed_only
    born = data.get("birth_date", "")
    if born and data.get("birth_place"):
        born += (" in " if persona.language == "de" else ", ") + data["birth_place"]
    rows = [
        ("address", data.get("address", "")),
        ("phone", persona.profile.phone),
        ("email", persona.profile.email),
        ("birth_date", born),
        ("nationality", data.get("nationality", "")),
        ("marital_status", data.get("marital_status", "")),
    ]
    return [(words[key], escape(value)) for key, value in rows if value]


def tabular(persona, words):
    """A Lebenslauf as a table: personal data, then each section with its dates on the left."""
    rows = [(words["name"], escape(persona.profile.name)), *personal(persona, words)]
    html = [f"<h1>{words['cv']}</h1>", f"<h2>{words['personal']}</h2>"]
    html += [
        f'<div class="row"><div>{label}</div><div>{value}</div></div>' for label, value in rows
    ]
    for heading, entries in sections(persona.entries):
        html.append(f"<h2>{escape(heading)}</h2>")
        for entry in entries:
            when = escape(printed_dates(entry, persona))
            if entry.dates or entry.highlights or entry.organization:
                what = f'<div class="title">{line(entry)}</div>{where(entry)}{bullets(entry)}'
            else:
                what = line(entry)
            html.append(f'<div class="row"><div class="when">{when}</div><div>{what}</div></div>')
    return "\n".join(html)


def two_column(persona, words):
    """A sidebar of contact, skills, languages and licenses beside the main column, whose
    entries print their place and dates on one line under the title."""
    profile = persona.profile
    aside = [f"<h3>{words['contact']}</h3>"]
    aside += [f"<p>{value}</p>" for _, value in personal(persona, words)]
    main = []
    for heading, entries in sections(persona.entries):
        if entries[0].kind in SIDEBAR:
            aside.append(f"<h3>{escape(heading)}</h3>")
            aside += [f"<p>{line(entry)}</p>" for entry in entries]
        else:
            main.append(f"<h2>{escape(heading)}</h2>")
            for entry in entries:
                meta = " · ".join(
                    part for part in (where(entry), escape(printed_dates(entry, persona))) if part
                )
                main.append(
                    f'<div class="entry"><p class="title">{line(entry)}</p>'
                    + (f'<p class="meta">{meta}</p>' if meta else "")
                    + bullets(entry)
                    + "</div>"
                )
    return (
        f"<header><h1>{escape(profile.name)}</h1><p>{escape(profile.headline)}</p></header>"
        f'<div class="columns"><aside>{"".join(aside)}</aside><main>{"".join(main)}</main></div>'
    )


def europass(persona, words):
    """The Europass form: personal lines up top, then sections with bracketed dates."""
    lines = "".join(
        f'<p><span class="label">{label}:</span> {value}</p>'
        for label, value in personal(persona, words)
    )
    html = [f"<header><h1>{escape(persona.profile.name)}</h1>{lines}</header>"]
    for heading, entries in sections(persona.entries):
        html.append(f"<h2>{escape(heading)}</h2>")
        for entry in entries:
            when = " ".join(
                part for part in (printed_dates(entry, persona), entry.location) if part
            )
            html.append(
                '<div class="entry">'
                + (f'<p class="when">{escape(when)}</p>' if when else "")
                + f'<p class="title">{line(entry)}</p>'
                + (f'<p class="org">{escape(entry.organization)}</p>' if entry.organization else "")
                + bullets(entry)
                + "</div>"
            )
    return "\n".join(html)


def plain(persona, words):
    """One column: a centered head, then entries with their dates on the right."""
    profile = persona.profile
    contact = " · ".join(
        escape(part) for part in (profile.location, profile.phone, profile.email) if part
    )
    extra = " · ".join(
        f"{label}: {value}"
        for label, value in personal(persona, words)
        if label not in (words["phone"], words["email"])
    )
    html = [
        f"<header><h1>{escape(profile.name)}</h1><p>{escape(profile.headline)}</p>"
        f"<p>{contact}</p>" + (f"<p>{extra}</p>" if extra else "") + "</header>"
    ]
    for heading, entries in sections(persona.entries):
        if heading:
            html.append(f"<h2>{escape(heading)}</h2>")
        for entry in entries:
            when = escape(printed_dates(entry, persona))
            head = f'<span><span class="title">{line(entry)}</span>'
            head += (f", {where(entry)}" if where(entry) else "") + "</span>"
            head += f'<span class="when">{when}</span>' if when else ""
            html.append(f'<div class="entry"><div class="head">{head}</div>{bullets(entry)}</div>')
    return "\n".join(html)


def interleaved(persona, words):
    """Two columns printed row by row: each grid row holds one line of each column."""
    left = [("heading", words["contact"])]
    left += [("", value) for _, value in personal(persona, words)]
    right = []
    for heading, entries in sections(persona.entries):
        if entries[0].kind in SIDEBAR:
            left.append(("heading", escape(heading)))
            left += [("", line(entry)) for entry in entries]
            continue
        right.append(("heading", escape(heading)))
        for entry in entries:
            right.append(("title", line(entry)))
            meta = " · ".join(
                part for part in (where(entry), escape(printed_dates(entry, persona))) if part
            )
            if meta:
                right.append(("meta", meta))
            right += [("", "• " + escape(item.text)) for item in entry.highlights]
    cells = []
    for row in zip_longest(left, right, fillvalue=("", "")):
        cells += [f'<div class="{kind}">{text}</div>' for kind, text in row]
    profile = persona.profile
    return (
        f"<header><h1>{escape(profile.name)}</h1><p>{escape(profile.headline)}</p></header>"
        f'<div class="rows">{"".join(cells)}</div>'
    )


LAYOUTS = {
    "tabular": tabular,
    "two-column": two_column,
    "europass": europass,
    "plain": plain,
    "interleaved": interleaved,
}


def cv_html(persona):
    """The persona's CV as an HTML page in its layout."""
    words = WORDS[persona.language]
    page = Template((CORPUS / "layouts" / f"{persona.layout}.html").read_text(encoding="utf-8"))
    return page.substitute(
        lang=persona.language,
        title=escape(f"{words['cv']} {persona.profile.name}"),
        body=LAYOUTS[persona.layout](persona, words),
    )


def inputs_digest(target, persona_id):
    """The SHA-256 of what ``target`` is printed from: the print script, the target's name
    (the scan prints its page as an image) and the page of the persona's CV."""
    parts = (PRINT, target, cv_html(personas()[persona_id]))
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def main():
    """Print each PDF whose inputs changed since manifest.json, or every one with ``--all``,
    and record what printed it in manifest.json."""
    parser = argparse.ArgumentParser(description="Print the corpus PDFs whose inputs changed.")
    parser.add_argument("--all", action="store_true", help="print every PDF, changed or not")
    every = parser.parse_args().all
    people = personas()
    targets = {f"personas/{key}/cv.pdf": key for key in people} | {"negatives/scan.pdf": SCANNED}
    manifest = CORPUS / "manifest.json"
    files = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    digests = {target: inputs_digest(target, key) for target, key in targets.items()}
    stale = [
        target
        for target in targets
        if every or files.get(target, {}).get("inputs") != digests[target]
    ]
    if stale:
        with tempfile.TemporaryDirectory(prefix="corpus-") as scratch:
            jobs = []
            for target in stale:
                page = Path(scratch) / (target.replace("/", "-") + ".html")
                page.write_text(cv_html(people[targets[target]]), encoding="utf-8")
                pdf = str(CORPUS / target)
                jobs.append(
                    {"html": page.as_uri(), "pdf": pdf, "scan": target.startswith("negatives/")}
                )
            listing = Path(scratch) / "jobs.json"
            listing.write_text(json.dumps(jobs), encoding="utf-8")
            printed = subprocess.run(
                ["node", "--input-type=module", "-e", PRINT, str(listing)],
                cwd=FRONTEND,
                stdout=subprocess.PIPE,
                text=True,
                timeout=300,
                check=True,
            )
        package = json.loads((FRONTEND / "package-lock.json").read_text(encoding="utf-8"))
        generator = {
            "playwright": package["packages"]["node_modules/playwright"]["version"],
            "browser": printed.stdout.strip(),
        }
        for target in stale:
            files[target] = {
                "sha256": hashlib.sha256((CORPUS / target).read_bytes()).hexdigest(),
                "inputs": digests[target],
                "generator": generator,
            }
    # Rewritten even when nothing printed, so a removed persona leaves the manifest.
    pinned = {"files": {target: files[target] for target in sorted(targets)}}
    manifest.write_text(json.dumps(pinned, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
