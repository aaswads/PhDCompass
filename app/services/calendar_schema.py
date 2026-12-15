"""Reminders are private. Dates on source records and application decisions stay untouched."""

MIGRATION = """
CREATE TABLE IF NOT EXISTS calendar_reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    day TEXT NOT NULL,
    title TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0 CHECK(done IN (0,1)),
    version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS calendar_job_day ON calendar_reminders(job_id,day);
"""
