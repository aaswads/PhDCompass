"""Schema fragment included in the workbench migration."""

MIGRATION = """
CREATE TABLE IF NOT EXISTS recheck_runs(
    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed','cancelled')),
    searches INTEGER NOT NULL DEFAULT 0, message TEXT NOT NULL, skills TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS recheck_active ON recheck_runs((1)) WHERE status IN ('queued','running');
CREATE TABLE IF NOT EXISTS recheck_items(
    id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES recheck_runs ON DELETE CASCADE,
    job_id INTEGER NOT NULL REFERENCES jobs ON DELETE CASCADE,
    original TEXT NOT NULL, result TEXT, changes TEXT NOT NULL DEFAULT '{}', message TEXT NOT NULL DEFAULT '',
    UNIQUE(run_id,job_id)
);
CREATE INDEX IF NOT EXISTS recheck_job ON recheck_items(job_id,id DESC) WHERE result IS NOT NULL;
"""
