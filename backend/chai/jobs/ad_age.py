"""What can be said about a job's age across all its postings."""

import json

from ..dates import local_day, publication

# The first day a site named for a posting. A corrected date overrules what sites said.
FIRST_DATE_SQL = (
    "iif(json_extract(j.overrides,'$.date_posted'),NULL,json_extract(payload,'$.history.dates[0]'))"
)
# Only dates, never the ad text or its return history, in the list and detail reads.
AD_DATES_SQL = f"""(SELECT json_group_array(json_array(first_seen_at,
 json_extract(payload,'$.history.first_look'), json_extract(payload,'$.history.new_since'),
 {FIRST_DATE_SQL}, json_extract(payload,'$.history.renewed_at')))
 FROM postings WHERE job_id=j.id)"""


def posted_at(metadata):
    """The source's valid moment, or its written day when it gave no zone."""
    for key in ("published_at", "date_posted"):
        day, moment = publication(metadata.get(key), iso_only=True)
        if day:
            return moment or day
    return None


def ad_age(job):
    """Prefer a publication date, then proven absence, then what chai first saw.

    A likely copy of an earlier job is a new ad, not a new job.
    """
    posts = json.loads(job.pop("ad_dates"))
    found = min([job["created_at"], *(at for at, *_ in posts)])
    since = max((since for _, _, since, *_ in posts if since and since < found), default=None)
    if job["signals"]["duplicate"]:
        since = None
    first = any(first and at == found for at, first, *_ in posts)
    age = {
        "kind": "new_since" if since else "first_look" if first else "found",
        "at": since or found,
        "found_at": found,
    }
    dates = []
    if posted := posted_at(job["metadata"]):
        dates.append(posted)
    for _, _, _, stated, renewed in posts:
        if stated:
            dates.append(stated)
            if renewed:
                age["renewed_at"] = max(age.get("renewed_at", ""), renewed)
    if dates:
        posted = min(dates)
        day = local_day(posted) if "T" in posted else posted
        if day <= local_day(found):
            age.update(kind="posted", at=posted)
    elif not any(map(job["metadata"].get, ("published_at", "date_posted", "published_raw"))):
        age["undated"] = True
    return age
