"""Keep the relation independent of application, preference and import history."""

MIGRATION = """
CREATE TABLE IF NOT EXISTS duplicate_decisions (
    id INTEGER PRIMARY KEY,
    left_id INTEGER NOT NULL REFERENCES jobs ON DELETE CASCADE,
    right_id INTEGER NOT NULL REFERENCES jobs ON DELETE CASCADE,
    primary_id INTEGER REFERENCES jobs ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    undone_at TEXT,
    CHECK(left_id < right_id),
    CHECK(primary_id IS NULL OR primary_id IN (left_id, right_id))
);
-- A null primary records an explicit decision to keep both topics separate.
CREATE UNIQUE INDEX IF NOT EXISTS duplicate_pair ON duplicate_decisions(left_id, right_id)
    WHERE undone_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS duplicate_copy ON duplicate_decisions(
    CASE primary_id WHEN left_id THEN right_id ELSE left_id END
) WHERE primary_id IS NOT NULL AND undone_at IS NULL;
"""
