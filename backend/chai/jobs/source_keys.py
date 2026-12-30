"""Exact source and URL identities; no similarity-based job matching."""

import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..addresses import is_web_address
from .collectors.google_careers import RESULTS


def _vacancy_route(fragment):
    """Keep hash paths verbatim and only simple vacancy IDs from their queries.

    Other fragment parameters may carry credentials or transient page state.
    """
    path, _, query = fragment.partition("#")[0].partition("?")
    if not path.startswith(("/", "!")) or path.startswith(("//", "!//")):
        return ""
    # Allow path punctuation but exclude userinfo and parameter assignments.
    if not re.fullmatch(r"[\w./%~!$&'()*+,;:-]+", path):
        return ""
    selectors = [
        field
        for field in query.split("&")
        if re.fullmatch(r"(?:id|jobId|job_id|requisitionId|gh_jid)=[A-Za-z0-9_-]+", field)
    ]
    if selectors:
        return path + "?" + "&".join(selectors)
    return "" if path in {"/", "!", "!/"} else path


def normalize_url(url):
    """Normalize a posting URL without losing client-side vacancy routes."""
    if not url:
        return ""
    p = urlsplit(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(p.query, keep_blank_values=True)
        if not k.lower().startswith("utm_")
        and k.lower() not in {"gclid", "fbclid", "ref", "source"}
    ]
    return urlunsplit(
        (
            p.scheme.lower(),
            p.netloc.lower(),
            p.path.rstrip("/") or "/",
            urlencode(sorted(query)),
            _vacancy_route(p.fragment),
        )
    )


def posting_identity(url):
    p = urlsplit(url)
    parts = [s for s in p.path.split("/") if s]
    host = (p.hostname or "").lower()
    if (
        host in {"boards.greenhouse.io", "job-boards.greenhouse.io"}
        and len(parts) >= 3
        and parts[1] == "jobs"
    ):
        return f"greenhouse:{parts[0]}:{parts[2]}"
    if host in {"jobs.lever.co", "jobs.eu.lever.co"} and len(parts) >= 2:
        return f"lever:{parts[0]}:{parts[1]}"
    if host == "jobs.ashbyhq.com" and len(parts) >= 2:
        return f"ashby:{parts[0]}:{parts[1]}"
    if p.scheme == "https" and p.netloc.lower() in ("www.google.com", "www.google.com:443"):
        match = re.fullmatch(re.escape(RESULTS) + r"([0-9]{1,25})(?:-[\w%.-]+)?/?", p.path)
        if match:
            return f"google_careers:google:{match[1]}"
    return "url:" + normalize_url(url) if url else None


def job_identities(url="", source_key=None):
    """Retain both the exact URL and a verified adapter/user-supplied source key."""
    return list(
        dict.fromkeys(
            value
            for value in (
                source_key,
                posting_identity(url),
                "url:" + normalize_url(url) if url else None,
            )
            if value
        )
    )


def stand_in_company(url):
    """What is stored as the company of a job that was saved without one."""
    return urlsplit(url).hostname or "Unknown company"


def stated_company(conn, job_id):
    """The company of a job, empty if only a stand-in for it is stored.

    The stand-in stays when the job gets another address, so every address it had counts. A
    correction counts as stated. Otherwise a company with exactly the name of such a host
    cannot be told from the stand-in, and is taken for one.
    """
    job = conn.execute("SELECT company,url,overrides FROM jobs WHERE id=?", (job_id,)).fetchone()
    if "company" in json.loads(job["overrides"]):
        return job["company"]
    keys = conn.execute("SELECT identity FROM job_identities WHERE job_id=?", (job_id,))
    urls = [job["url"], *(key.removeprefix("url:") for (key,) in keys)]
    stand_ins = map(stand_in_company, ["", *filter(is_web_address, urls)])
    return "" if job["company"] in stand_ins else job["company"]
