"""``chai search``: the jobs chai has stored, by words and filters; no job site is contacted."""

import re

from pydantic import ValidationError

from ..models import JobQuery
from ..web.responses import JobPage
from .client import USAGE, Client, Failure, local_time


def add_parser(subparsers):
    """Add ``chai search`` and its options."""
    parser = subparsers.add_parser(
        "search",
        help="search the jobs chai has stored",
        description="Search the jobs stored in the chai at CHAI_URL, best match first, "
        "then newest. No job site is contacted.",
    )
    parser.add_argument(
        "query",
        nargs="*",
        metavar="QUERY",
        help="words every job must contain, in its title, company, location or posting",
    )
    parser.add_argument("--triage", help="new, shortlisted, dismissed or active (not dismissed)")
    parser.add_argument("--company", help="exactly this company name")
    parser.add_argument("--location", help="a location containing this text")
    parser.add_argument(
        "--limit", type=int, default=20, metavar="N", help="at most N jobs (default 20)"
    )
    parser.add_argument("--json", action="store_true", help="print the result page as JSON")
    return parser


def run(args) -> int:
    """Print the stored jobs that match, as a table or as JSON."""
    try:
        query = JobQuery(
            q=" ".join(args.query),
            triage=args.triage,
            company=args.company,
            location=args.location,
            limit=args.limit,
        )
    except ValidationError as error:
        problems = (
            f"{'QUERY' if item['loc'] == ('q',) else '--' + item['loc'][0]}: {item['msg']}"
            for item in error.errors()
        )
        raise Failure("; ".join(problems) + ".", USAGE) from None
    with Client() as client:
        page = client.get("/jobs", JobPage, query.model_dump(exclude_defaults=True))
    if args.json:
        print(page.model_dump_json(exclude_unset=True))
    elif not page.items:
        print("No jobs match.")
    else:
        # A posting's control characters (C0, DEL, C1) could move the cursor or fake rows.
        controls = re.compile(r"[\x00-\x1f\x7f-\x9f]")
        rows = [
            [
                controls.sub(" ", text)
                for text in (
                    local_time(job.created_at),
                    job.title,
                    job.company,
                    job.location,
                    job.triage,
                    job.id,
                )
            ]
            for job in page.items
        ]
        # The widest title, company and location shown; a longer one ends in "…".
        caps = (None, 40, 24, 24, None, None)
        cells = [
            [
                text if cap is None or len(text) <= cap else text[: cap - 1] + "…"
                for text, cap in zip(row, caps, strict=True)
            ]
            for row in (("FIRST SEEN", "TITLE", "COMPANY", "LOCATION", "TRIAGE", "ID"), *rows)
        ]
        widths = [max(map(len, column)) for column in zip(*cells, strict=True)]
        for row in cells:
            print("  ".join(map(str.ljust, row, widths)).rstrip())
        if page.total > len(page.items):
            print(f"{len(page.items)} of {page.total} jobs; raise --limit to see more.")
    return 0
