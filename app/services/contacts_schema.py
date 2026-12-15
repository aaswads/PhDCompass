"""Private contact details and communication history for each application."""

MIGRATION = """
CREATE TABLE IF NOT EXISTS contact_profiles (
    job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    name TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '', topic TEXT NOT NULL DEFAULT '', signature TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '', next_on TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS contact_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES contact_profiles(job_id) ON DELETE CASCADE,
    happened_on TEXT NOT NULL, kind TEXT NOT NULL, person TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '', reminder_on TEXT NOT NULL DEFAULT '', undone INTEGER NOT NULL DEFAULT 0
        CHECK(undone IN (0,1))
);
CREATE INDEX IF NOT EXISTS contact_log_job ON contact_logs(job_id, happened_on DESC, id DESC);
"""
