"""What the fields of a job site add to the head of an ad that an AI program checks."""

import pytest

from chai.jobs.judging.head import FIELD_CHARS, open_to, pay_field

# Germany comes last, after more names than fit.
EU = [
    "AT",
    "BE",
    "BG",
    "HR",
    "CY",
    "CZ",
    "DK",
    "EE",
    "FI",
    "FR",
    "GR",
    "HU",
    "IE",
    "IT",
    "LV",
    "LT",
    "LU",
    "MT",
    "NL",
    "PL",
    "PT",
    "RO",
    "SK",
    "SI",
    "ES",
    "SE",
    "DE",
]
MANY = f"DE, {', '.join(f'Country {n}' for n in range(17))} and 23 more"


@pytest.mark.parametrize(
    ("countries", "said"),
    [
        (["DE", "at "], "Germany, Austria"),
        (["Anywhere in the EU"], "Anywhere in the EU"),
        ([], ""),
        (None, ""),
        ("DE", ""),
        (["DE", 5], ""),
        (["DE", "x" * 500], ""),
        (EU, ", ".join(EU)),
        (["Germany", *(f"Country {n}" for n in range(40))], MANY),
    ],
)
def test_the_countries_of_a_remote_job_stand_as_words(countries, said):
    """What the site itself wrote stays as it is, and a missing or broken field makes no line."""
    job = {"location": "Remote", "metadata": {"eligible_countries": countries}}
    assert open_to(job) == said
    assert len(said) <= FIELD_CHARS + len(" and 23 more")


@pytest.mark.parametrize(
    ("salary", "said"),
    [
        (
            {"min": 78000, "max": 90000, "currency": "EUR", "interval": "per-year-salary"},
            "EUR 78,000 to 90,000 a year",
        ),
        (
            {"min": 25, "max": 25, "currency": "USD", "interval": "per-hour-wage"},
            "USD 25 an hour",
        ),
        (
            {"min": 3000, "max": None, "currency": "EUR", "interval": "per-month-salary"},
            "EUR from 3,000 a month",
        ),
        ("up to\n60k", "up to 60k"),
        ({}, ""),
        (None, ""),
        (["60k"], ""),
    ],
)
def test_the_pay_of_the_site_is_one_short_line(salary, said):
    assert (
        pay_field(
            {"ats": "dvinci" if isinstance(salary, str) else "lever", "salary": salary}, "provider"
        )
        == said
    )


def test_the_list_and_the_job_read_the_same_site_fields(app):
    """Lever gives pay and contract separately from the hours in the list."""
    ws = app.state.workspace
    metadata = {
        "ats": "lever",
        "categories": {"commitment": "Full-time permanent"},
        "salary": {"min": 50000, "max": 60000, "interval": "per-year-salary", "currency": "EUR"},
    }
    job = ws.ingest_job(
        {
            "title": "Baker",
            "posting": "Bake bread.",
            "company": "Example Bakery",
            "metadata": metadata,
        },
        metadata_origin="provider",
    )
    [listed] = ws.list_jobs(employment="permanent", only_with_pay=True)["items"]
    assert ws.list_jobs(employment="full_time")["total"] == 1
    for row in (listed, ws.get_job(job["id"])):
        assert row["site_contract"] == "permanent"
        assert row["site_salary"] == {
            "min_amount": 50000,
            "max_amount": 60000,
            "interval": "yearly",
            "currency": "EUR",
        }
        assert row["job_type"] == "full_time"


@pytest.mark.parametrize(
    "metadata",
    [
        {"ats": "dvinci", "source": "hnhiring", "salary": "Equity only"},
        {
            "source": "hnhiring",
            "salary": "Equity only",
            "workplace_type": "remote",
            "is_remote": True,
            "job_type": "fulltime",
        },
        {
            "source": "indeed",
            "collector": "sites",
            "salary": {"min_amount": 78000, "interval": "yearly"},
        },
    ],
)
def test_guesses_are_not_site_fields(workspace, metadata):
    """Neither the ad nor its filters use estimates or keywords from the reader."""
    posting = "Example Oven | Engineer | Berlin | No remote | Equity only"
    job = workspace.ingest_job(
        {"posting": posting, "metadata": metadata}, metadata_origin="provider"
    )
    assert job["posting"] == posting
    [listed] = workspace.list_jobs(
        only_with_pay="unknown", work_mode="unknown", employment="unknown"
    )["items"]
    for row in (job, listed):
        assert not row.get("site_salary") and not row.get("job_type")
    assert not pay_field(metadata, "provider")
    assert workspace.list_jobs(remote=True)["total"] == 0
    assert workspace.list_jobs(job_type="fulltime")["total"] == 0


def test_only_the_site_can_supply_a_pay_field(workspace):
    """A program cannot turn its own salary into the site's statement."""
    metadata = {"salary": "EUR 78,000", "ats": "dvinci"}
    workspace.ingest_job({"title": "Baker", "metadata": metadata})
    job = workspace.ingest_job(
        {"posting": "Cook", "metadata": metadata}, metadata_origin="provider"
    )
    [listed] = workspace.list_jobs(only_with_pay=True)["items"]
    assert listed["site_salary"] == job["site_salary"] == "EUR 78,000"


@pytest.mark.parametrize("market", ["jp", "www"])
def test_indeed_hours_keep_the_saved_codes(workspace, market):
    """Keep both schedules in each market."""
    metadata = {
        "source": "indeed",
        "collector": "sites",
        "job_type": "fulltime",
        "job_types": ["fulltime", "parttime"],
    }
    job = workspace.ingest_job(
        {
            "url": f"https://{market}.indeed.com/viewjob?jk=synthetic",
            "posting": "Bake bread.",
            "metadata": metadata,
        },
        metadata_origin="provider",
    )
    [listed] = workspace.list_jobs(employment="part_time")["items"]
    assert workspace.get_job(job["id"])["job_type"] == listed["job_type"] == "full_or_part_time"
    assert workspace.list_jobs(employment="full_time")["total"] == 1
    assert workspace.list_jobs(job_type="fulltime")["total"] == 1


def test_both_hours_and_a_ceiling_survive_the_site_fields(workspace):
    """Lever permits either schedule and gives only a maximum salary."""
    metadata = {
        "ats": "lever",
        "categories": {"commitment": "Full or part time"},
        "salary": {"min": 0, "max": 60000, "currency": "EUR", "interval": "per-year-salary"},
    }
    job = workspace.ingest_job(
        {"title": "Baker", "posting": "Bake bread.", "metadata": metadata},
        metadata_origin="provider",
    )
    for hours in ("full_time", "part_time"):
        [listed] = workspace.list_jobs(employment=hours, only_with_pay=True)["items"]
        for row in (listed, job):
            assert row["job_type"] == "full_or_part_time"
            assert not row.get("site_contract")
            assert row["site_salary"]["min_amount"] is None
            assert row["site_salary"]["max_amount"] == 60000


def test_saved_hours_from_the_sites_own_codes(workspace):
    """Both Glassdoor schedules count."""
    metadata = {
        "source": "glassdoor",
        "collector": "sites",
        "job_type": "fulltime",
        "job_types": ["fulltime", "parttime"],
    }
    job = workspace.ingest_job(
        {"posting": "Bake bread.", "metadata": metadata}, metadata_origin="provider"
    )
    assert workspace.get_job(job["id"])["job_type"] == "full_or_part_time"
    for hours in ("full_time", "part_time"):
        assert workspace.list_jobs(employment=hours)["total"] == 1
