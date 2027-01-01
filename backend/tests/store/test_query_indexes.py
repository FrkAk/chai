"""Hot reads and cascade deletes use indexes instead of full table scans."""

from chai.jobs.ad_age import AD_DATES_SQL
from chai.jobs.discovery.sources import SOURCE_COUNTS
from chai.jobs.discovery.tasks import DETECTION_SQL
from chai.jobs.groups import GROUPS, NEWEST_SQL, OFFER_SQL, REFUSAL_SQL, best_match_sql
from chai.jobs.reads import SAVED_SOURCE_SQL
from chai.jobs.verdicts import PROFILE_DEMANDS_SQL
from chai.street.employer import EMPLOYER_JOBS

QUERIES = [
    ("SELECT id FROM knowledge WHERE job_id=?", "knowledge"),
    ("SELECT png FROM cv_photos WHERE version=?", "cv_photos"),
    (
        "SELECT 1 FROM preparation_runs WHERE json_extract(snapshot,'$.photo_version')=?",
        "preparation_runs",
    ),
    ("SELECT id,name FROM files WHERE knowledge_id=?", "files"),
    (
        "SELECT id,version,text,visibility,approved,always_include FROM claims WHERE knowledge_id=?",
        "claims",
    ),
    (PROFILE_DEMANDS_SQL, "v"),
    ("SELECT * FROM chat_messages WHERE chat_key=? ORDER BY number", "chat_messages"),
    ("DELETE FROM chat_messages WHERE chat_key=?", "chat_messages"),
    ("SELECT * FROM chat_messages WHERE application_id IS ? ORDER BY number", "chat_messages"),
    ("DELETE FROM chat_messages WHERE application_id IS ?", "chat_messages"),
    ("DELETE FROM chat_messages WHERE application_id IS ? AND number IN (?,?)", "chat_messages"),
    (
        "SELECT coalesce(max(number),0)+1 FROM chat_messages WHERE application_id IS ?",
        "chat_messages",
    ),
    (EMPLOYER_JOBS, "ad"),
    ("DELETE FROM settings WHERE key GLOB 'company:abc:*'", "settings"),
    (
        (
            "SELECT d.id FROM documents d WHERE d.application_id=? "
            "AND NOT EXISTS(SELECT 1 FROM documents child WHERE child.previous_id=d.id)"
        ),
        "child",
    ),
    ("SELECT * FROM events ORDER BY created_at DESC LIMIT 12", "events"),
    ("SELECT max(created_at) FROM events WHERE application_id=? AND actor<>'system'", "events"),
    ("SELECT id FROM events WHERE job_id=?", "events"),
    ("SELECT * FROM notes WHERE job_id=? ORDER BY created_at DESC", "notes"),
    ("SELECT id FROM notes WHERE application_id=?", "notes"),
    ("SELECT id FROM files WHERE job_id=?", "files"),
    ("SELECT id FROM files WHERE sha256=?", "files"),
    ("SELECT id FROM tasks WHERE job_id=?", "tasks"),
    ("SELECT id FROM tasks WHERE source_id=?", "tasks"),
    ("SELECT id FROM postings WHERE source_id=?", "postings"),
    (f"SELECT {AD_DATES_SQL} FROM jobs j WHERE j.id=?", "postings"),
    (f"SELECT {REFUSAL_SQL} FROM jobs j WHERE j.id=?", "e"),
    (OFFER_SQL.format(background="x"), "j"),
    (OFFER_SQL.format(background="x"), "v"),
    # Per-source counts of sources_list.
    (SOURCE_COUNTS.format(ids="?"), "p"),
    # Per-source time to detection of sources_list and of a finished check.
    (DETECTION_SQL.format(ids="?"), "p"),
    (DETECTION_SQL.format(ids="?"), "e"),
    # jobs_list source_id: the jobs one saved source found.
    (f"SELECT j.id FROM jobs j WHERE {SAVED_SOURCE_SQL}", "postings"),
    (f"SELECT j.id FROM jobs j WHERE {SAVED_SOURCE_SQL}", "j"),
    # jobs_list verdict: the new jobs of one group.
    *((f"SELECT j.id FROM jobs j WHERE {sql}", "j") for sql in GROUPS.values()),
    # Attribution: the changes of one call, and of one record.
    ("SELECT * FROM events WHERE batch_id=? ORDER BY created_at DESC LIMIT 50", "events"),
    (
        "SELECT * FROM events WHERE subject_type=? AND subject_id=? ORDER BY created_at DESC",
        "events",
    ),
]


def test_queries_do_not_scan_their_table(workspace):
    """Include the date functions that the queue uses on a workspace connection."""
    with workspace.db.connect() as conn:
        for sql, table in QUERIES:
            plan = conn.execute("EXPLAIN QUERY PLAN " + sql, ("x",) * sql.count("?")).fetchall()
            details = [row[-1] for row in plan]
            full_scans = [d for d in details if d.startswith(f"SCAN {table}") and "USING" not in d]
            assert not full_scans, (sql, details)
            assert not any("TEMP B-TREE" in detail for detail in details), (sql, details)


def test_newest_sorts_ad_days_once(workspace):
    """The computed day requires one scan of jobs and one sort."""
    with workspace.db.connect() as conn:
        plan = conn.execute(
            f"EXPLAIN QUERY PLAN SELECT j.id FROM jobs j ORDER BY {NEWEST_SQL} LIMIT 50 OFFSET 0"
        )
        details = [row[-1] for row in plan]
    assert sum("TEMP B-TREE" in detail for detail in details) == 1, details
    assert details.count("SCAN j") == 1, details
    assert any("USING INDEX postings_job" in step for step in details), details


def test_best_match_looks_up_each_answer_and_its_postings_by_job(workspace):
    """The list sorts the filtered ids once without scanning verdicts or postings."""
    sql = best_match_sql(" WHERE " + GROUPS["relevant"], titles=False)
    with workspace.db.connect() as conn:
        details = [row[-1] for row in conn.execute("EXPLAIN QUERY PLAN " + sql)]
    assert any("SEARCH v USING INDEX" in step and "LEFT-JOIN" in step for step in details), details
    assert any("USING INDEX postings_job" in step for step in details), details
    assert sum("TEMP B-TREE" in step for step in details) == 1, details
