"""What the demo's areas share to write jobs, applications and papers through the services."""

from datetime import datetime, timedelta
from pathlib import Path

from ..actors import OWNER, acting_as, batch
from .marker import moment
from .postings import POSTINGS

FILES = Path(__file__).resolve().parent


class Upload:
    """The raw PUT of an upload grant, made in process: its headers and its bytes."""

    def __init__(self, grant, data):
        """Keep what the grant asks for and what is sent."""
        self.headers, self.data = grant["headers"], data

    async def stream(self):
        """The body in one piece."""
        yield self.data


class Records:
    """Write jobs, applications and their papers through the services, each on its day."""

    def __init__(self, app, agent, sources):
        """The services of ``app``, the acting agent and the ids of the sources by key."""
        self.workspace, self.documents = app.state.workspace, app.state.documents
        self.agent, self.sources = agent, sources
        self.today = datetime.now().date()

    def moment(self, **delta):
        """Date what the block writes so long ago."""
        return moment(self.workspace.db, **delta)

    def day(self, offset):
        """The day so many days from today."""
        return (self.today + timedelta(days=offset)).isoformat()

    def collect(
        self, key, title, company, location, source, days, salary=None, posting=None, **details
    ):
        """Archive a synthetic ad with its source metadata."""
        board = source == "voltline"
        metadata = {"source": "greenhouse" if board else "rss" if source == "feed" else "linkedin"}
        metadata.update(details)
        if board:
            metadata["ats"] = "greenhouse"
        if salary:
            currency, low, high = salary
            metadata["salary"] = {
                "currency": currency,
                "min_amount": low,
                "max_amount": high,
                "interval": "yearly",
            }
        with self.moment(days=days):
            return self.workspace.ingest_job(
                {
                    "title": title,
                    "company": company,
                    "location": location,
                    "url": f"https://careers.voltline.example.org/jobs/{key}"
                    if board
                    else f"https://jobs.example.org/{source}/{key}",
                    "posting": posting or POSTINGS[key],
                    "source_id": self.sources[source],
                    "metadata": metadata,
                    **({"source_key": f"greenhouse:voltline:{key}"} if board else {}),
                }
            )

    def change(self, application, **fields):
        """Change an application at its present version."""
        current = self.workspace.get_application(application["id"])
        return self.workspace.update_application(
            application["id"], {"expected_version": current["version"], **fields}
        )

    def note(self, job, body, application=None):
        """Write a note on a job, or on its application."""
        value = {"body": body, **({"application_id": application["id"]} if application else {})}
        return self.workspace.add_note(job["id"], value)

    def shortlist(self, job, by):
        """Start the job's application, by the owner or as the agent's triage."""
        if by is OWNER:
            with acting_as(OWNER):
                return self.workspace.create_application({"job_id": job["id"]})
        with acting_as(self.agent), batch():
            self.workspace.set_triage(job["id"], "shortlisted", job["version"])
        return self.workspace.db.one(
            "SELECT id FROM applications WHERE job_id=? AND status<>'closed'", (job["id"],)
        )

    def dismiss(self, job, by, reason):
        """Put a job aside with the reason."""
        with acting_as(by), batch():
            current = self.workspace.get_job(job["id"])["version"]
            self.workspace.set_triage(job["id"], "dismissed", current, reason=reason)
