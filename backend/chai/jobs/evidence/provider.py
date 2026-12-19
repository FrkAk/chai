"""Read only fields the collector gets directly from a board or its posting."""

import re

from ..collectors.catalog import COMPANY_KINDS
from .facts import provider_fact, salary_value

# A negative flag alone does not establish that work is on site.
_REMOTE = {
    "arbeitnow",
    "indeed",
    "glassdoor",
    "jobposting-jsonld",
    "recruitee",
    "workable",
    "breezy",
    "bamboohr",
    "joincom",
    "smartrecruiters",
}
# Ashby's isRemote includes hybrid roles. Only workplaceType distinguishes them.
_WORKPLACE = {"lever", "lever-api", "ashby", "ashby-api", "bamboohr", "joincom"}
_EMPLOYMENT = {
    "indeed",
    "linkedin",
    "glassdoor",
    "arbeitnow",
    "ashby",
    "ashby-api",
    "lever-api",
    "jobposting-jsonld",
    "recruitee",
    "personio",
    "workable",
    "breezy",
    "bamboohr",
    "joincom",
    "smartrecruiters",
    "rippling",
    "workday",
    "oracle",
}
_TYPES = {
    "fulltime": "full_time",
    "salariedft": "full_time",
    "hourlyft": "full_time",
    "vollzeit": "full_time",
    "parttime": "part_time",
    "salariedpt": "part_time",
    "hourlypt": "part_time",
    "teilzeit": "part_time",
    "workingstudent": "working_student",
    "werkstudent": "working_student",
    "intern": "internship",
    "internship": "internship",
    "praktikum": "internship",
    "freelance": "freelance",
    "contractor": "freelance",
}
_CONTRACTS = {
    "permanent": "permanent",
    "unbefristet": "permanent",
    "temporary": "fixed_term",
    "fixedterm": "fixed_term",
    "befristet": "fixed_term",
}


def discard_guesses(metadata):
    """Keep reader estimates out of the facts stated by the site."""
    source = metadata.get("source")
    site = metadata.get("collector") == "sites"
    salary = metadata.get("salary")
    if source == "hnhiring" or (
        site
        and not (
            source == "linkedin"
            and isinstance(salary, dict)
            and salary.get("source") == "direct_data"
        )
    ):
        metadata["salary"] = None
    if source == "hnhiring" or (site and source == "linkedin"):
        metadata["is_remote"] = None
    if source == "hnhiring":
        metadata["job_type"] = None
        for key in ("job_types", "job_type_raw", "employment_type"):
            metadata.pop(key, None)
        metadata.pop("workplace_type", None)


def _collector(metadata):
    """Recognize the identities written by the collectors and reject conflicting keys."""
    source = metadata.get("source")
    if "extraction" in metadata:
        if "ats" in metadata or "collector" in metadata:
            return None
        page = metadata["extraction"]
        if page == "jobposting-jsonld" and source is None:
            return page
        if source in ("lever", "ashby") and page == source + "-api":
            return page
    elif "collector" in metadata:
        if (
            "ats" not in metadata
            and metadata["collector"] == "sites"
            and source in ("indeed", "glassdoor", "linkedin")
        ):
            return source
    elif "ats" in metadata:
        ats = metadata["ats"]
        if ats in COMPANY_KINDS and metadata.get("source", ats) == ats:
            return ats
    elif source == "arbeitnow":
        return source
    return None


def stated_pay(metadata, origin, facts):
    """The site's pay grade or first undisputed range, shared by checks and reads."""
    if origin != "provider":
        return None
    salary = metadata.get("salary")
    if isinstance(salary, str) and salary.strip() and _collector(metadata) == "dvinci":
        return salary
    return next(
        (item["value"] for item in facts if item["fact"] == "salary" and not item["disputed"]),
        None,
    )


def _label(given):
    """Match complete labels across spaces, hyphens and schema.org underscores."""
    return re.sub("[-_ ]", "", given.strip().casefold()) if isinstance(given, str) else ""


def _employment(board, metadata):
    """Prefer the original terms over broader filter categories such as internship."""
    if board == "lever":
        categories = metadata.get("categories")
        if not isinstance(categories, dict):
            return
        field, raw = "categories.commitment", categories.get("commitment")
    elif board in _EMPLOYMENT:
        field = "job_type"
        if board not in ("lever-api", "ashby-api", "jobposting-jsonld"):
            if "job_type_raw" in metadata:
                field = "job_type_raw"
            elif "job_types" in metadata:
                field = "job_types"
        raw = metadata.get(field)
    else:
        return
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, list):
        return
    for given in raw:
        label = _label(given)
        if label in _TYPES:
            yield provider_fact("employment", _TYPES[label], field, given)
        elif label in _CONTRACTS:
            yield provider_fact("contract", _CONTRACTS[label], field, given)
        elif label in ("fullorparttime", "fullparttime"):
            yield provider_fact("employment", "full_time", field, given)
            yield provider_fact("employment", "part_time", field, given)
        elif parts := re.fullmatch("(fulltime|parttime)(permanent|fixedterm)", label):
            yield provider_fact("employment", _TYPES[parts[1]], field, given)
            yield provider_fact("contract", _CONTRACTS[parts[2]], field, given)


def _pay(board, salary):
    """Read a salary only from a field whose origin the reader can preserve."""
    if not isinstance(salary, dict):
        return
    if board == "linkedin" and salary.get("source") == "direct_data":
        interval = salary.get("interval")
        periods = {"yearly": "year", "monthly": "month", "hourly": "hour"}
        value = salary_value(
            salary.get("min_amount"),
            salary.get("max_amount"),
            salary.get("currency"),
            periods.get(interval) if isinstance(interval, str) else None,
        )
        if value:
            yield provider_fact("salary", value, "salary", salary)
    elif board == "lever":
        periods = {"per-year-salary": "year", "per-month-salary": "month", "per-hour-wage": "hour"}
        interval = salary.get("interval")
        if not isinstance(interval, str):
            return
        low = salary.get("min")
        # Treat a zero floor as unknown so only a stated positive ceiling survives.
        if type(low) in (int, float) and low == 0:
            low = None
        value = salary_value(low, salary.get("max"), salary.get("currency"), periods.get(interval))
        if value:
            yield provider_fact("salary", value, "salary", salary)
    elif board == "ashby" and isinstance(salary.get("summaryComponents"), list):
        for part in salary["summaryComponents"]:
            if not isinstance(part, dict) or part.get("compensationType") != "Salary":
                continue
            interval = part.get("interval")
            if not isinstance(interval, str):
                continue
            period = {"1 YEAR": "year", "1 MONTH": "month", "1 HOUR": "hour"}.get(interval)
            value = salary_value(
                part.get("minValue"), part.get("maxValue"), part.get("currencyCode"), period
            )
            if value:
                yield provider_fact("salary", value, "salary.summaryComponents", part)


def provider_facts(metadata):
    """Read the fields a collector states, ignoring guesses and contradictory modes."""
    board = _collector(metadata)
    if board is None:
        return
    given = metadata.get("workplace_type")
    mode = _label(given)
    remote = metadata.get("is_remote") is True
    if board in ("recruitee", "smartrecruiters") and mode == "hybrid":
        # A remote flag beside a hybrid label cannot establish fully remote work.
        remote = False
    if board in _WORKPLACE and mode in ("remote", "hybrid", "onsite"):
        if not (remote and mode == "onsite"):
            yield provider_fact("work_mode", mode, "workplace_type", given)
    elif board == "teamtailor":
        status = metadata.get("remote_status")
        if status in ("fully", "onsite", "hybrid"):
            mode = "remote" if status == "fully" else status
            yield provider_fact("work_mode", mode, "remote_status", status)
    elif board in ("recruitee", "smartrecruiters") and metadata.get("hybrid") is True:
        yield provider_fact("work_mode", "hybrid", "hybrid", True)
    elif board in _REMOTE and remote:
        yield provider_fact("work_mode", "remote", "is_remote", True)
    yield from _employment(board, metadata)
    yield from _pay(board, metadata.get("salary"))
