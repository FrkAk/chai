"""``Workspace``: the settings, composed with the services of Jobs (``jobs/``) and of
applications (``street/``). Changes are recorded with ``store/events.py``."""

import json
import threading

from .common import encode, now
from .errors import conflict
from .jobs.batches import BatchOperations
from .jobs.bulk import BulkChanges
from .jobs.identity import JobIdentity
from .jobs.job_changes import JobChanges
from .jobs.job_signals import SignalService
from .jobs.places import place
from .jobs.reads import JobReads
from .jobs.verdicts import Verdicts, profile_demands
from .store.db import Database
from .street import profiles
from .street.application_changes import ApplicationChanges
from .street.applications import ApplicationReads
from .street.notes import Notes
from .street.replies import ReplyChanges
from .street.shortlist import Shortlist
from .street.timeline import Timeline


class Workspace(
    JobReads,
    JobChanges,
    JobIdentity,
    Notes,
    Timeline,
    ApplicationReads,
    ApplicationChanges,
    ReplyChanges,
    Shortlist,
    BulkChanges,
    BatchOperations,
    Verdicts,
):
    place = staticmethod(place)
    profile_demands = staticmethod(profile_demands)

    def __init__(self, path):
        self.db = Database(path)
        self.discovery = None
        self.check_order = (), {}, []
        self.demo = False
        self.update_lock = threading.Lock()
        # Duplicate features per job, reused until that job changes.
        self._duplicates = ({}, {}, None)
        self._duplicates_lock = threading.Lock()
        self.signals = SignalService(self)
        # The companies in the web search now, with the versions it began with.
        self.searching = {}

    def chat_company(self, conn, job_id):
        """A refresh changes the lines. Only Forget advances the name-wide version."""
        if not (match := profiles.company(conn, job_id)):
            return None, []
        key = match[0]
        forgotten = conn.execute(
            "SELECT version FROM settings WHERE key=?", (key.rsplit(":", 1)[0],)
        ).fetchone()
        profile = profiles.read(conn, key)
        return (key, forgotten[0] if forgotten else 0), profile["lines"] if profile else []

    def save_company_profile(self, job_id, program, lines):
        """Resolve the ad and store its company profile in the same transaction."""
        with self.db.transaction() as conn:
            if not (match := profiles.company(conn, job_id)):
                conflict("Check the employer on this ad.")
            profiles.save(conn, match[0], program, lines)

    def get_settings(self, key, default=None):
        row = self.db.one("SELECT * FROM settings WHERE key=?", (key,))
        return (
            {"data": json.loads(row["data"]), "version": row["version"]}
            if row
            else {"data": default if default is not None else {}, "version": 0}
        )

    def set_settings(self, key, data, expected_version=None):
        with self.db.transaction() as c:
            row = c.execute("SELECT version FROM settings WHERE key=?", (key,)).fetchone()
            version = row["version"] if row else 0
            if expected_version is not None and expected_version != version:
                conflict(details={"current_version": version, "id": key})
            if row and self.get_settings(key)["data"] == data:
                return {"data": data, "version": version}
            c.execute(
                "INSERT INTO settings(key,data,version,updated_at) VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET data=excluded.data,version=excluded.version,updated_at=excluded.updated_at",
                (key, encode(data), version + 1, now()),
            )
        return {"data": data, "version": version + 1}
