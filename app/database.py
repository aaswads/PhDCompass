"""Short-lived connections. One process serves the local desktop."""
import json
import os
import sqlite3
import threading
from contextlib import contextmanager, closing
from datetime import datetime
from pathlib import Path

from .services.duplicates_schema import MIGRATION as DUPLICATES
from .services.recheck_schema import MIGRATION as RECHECK
from .services.materials_schema import MIGRATION as MATERIALS
from .services.contacts_schema import MIGRATION as CONTACTS
from .services.calendar_schema import MIGRATION as CALENDAR

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get('COMPASS_DB', ROOT / 'data' / 'compass.sqlite3'))
DEFAULTS = json.loads((ROOT / 'config/defaults.json').read_text('utf-8'))
LOCK = threading.RLock()


def now():
    return datetime.now().astimezone().isoformat(timespec='milliseconds')


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def connect():
    db = sqlite3.connect(DB_PATH, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


@contextmanager
def session(write=False):
    with LOCK, closing(connect()) as db, db:
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield db


MIGRATIONS = ['''
CREATE TABLE batches(id INTEGER PRIMARY KEY,filename TEXT NOT NULL,created_at TEXT NOT NULL,report TEXT NOT NULL);
CREATE TABLE jobs(
    id INTEGER PRIMARY KEY, data TEXT NOT NULL, batch_id INTEGER REFERENCES batches,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','shortlist','archived')),
    favorite INTEGER NOT NULL DEFAULT 0 CHECK(favorite=0 OR (favorite=1 AND state='shortlist')),
    application TEXT NOT NULL DEFAULT '未申请', note TEXT NOT NULL DEFAULT '', plan TEXT NOT NULL DEFAULT '',
    interest REAL CHECK(interest BETWEEN 0 AND 10), eligible INTEGER, position INTEGER DEFAULT 0,
    reasons TEXT NOT NULL DEFAULT '[]', skipped INTEGER NOT NULL DEFAULT 0, touched INTEGER NOT NULL DEFAULT 0,
    elo REAL NOT NULL DEFAULT 1500, comparisons INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE tags(id INTEGER PRIMARY KEY AUTOINCREMENT, dimension TEXT NOT NULL,
    name TEXT NOT NULL COLLATE NOCASE, UNIQUE(dimension,name));
CREATE TABLE job_tags(job_id INTEGER REFERENCES jobs ON DELETE CASCADE,
    tag_id INTEGER REFERENCES tags ON DELETE CASCADE, origin TEXT NOT NULL,
    PRIMARY KEY(job_id,tag_id));
CREATE TABLE events(id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES jobs, kind TEXT NOT NULL,
    created_at TEXT NOT NULL, round_id INTEGER NOT NULL DEFAULT 1, batch_id INTEGER REFERENCES batches,
    before TEXT DEFAULT '{}', after TEXT DEFAULT '{}', tags TEXT DEFAULT '[]', reasons TEXT DEFAULT '[]',
    other_id INTEGER REFERENCES jobs, undone INTEGER NOT NULL DEFAULT 0, group_id TEXT);
CREATE INDEX events_job ON events(job_id,kind);
CREATE INDEX events_group ON events(group_id);
CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
''', '''
-- v2. Archive membership alone is insufficient evidence of an application outcome.
UPDATE jobs SET application=CASE
    WHEN json_extract(data,'$.source_status') LIKE '已收到拒信%' THEN '已收到拒信'
    WHEN json_extract(data,'$.source_status') LIKE '已放弃%' THEN '放弃申请'
    WHEN json_extract(data,'$.source_status') LIKE '未申请%' THEN '未申请'
    WHEN json_extract(data,'$.source_status') LIKE '已申请%' THEN '已申请'
    ELSE '待核实' END
WHERE state='archived' AND touched=0 AND application='未申请'
    AND json_extract(data,'$.sheet')='已归档';
''', '''
-- v3. Keep the imported evidence and store only the user's overrides.
ALTER TABLE jobs ADD COLUMN track TEXT NOT NULL DEFAULT 'auto'
    CHECK(track IN ('auto','open','lead','paused'));
ALTER TABLE jobs ADD COLUMN milestones TEXT;
''', '''
-- v4. Search runs are staged independently of actual imports and user votes.
CREATE TABLE pool_runs (
    id TEXT PRIMARY KEY, batch TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('queued','running','preview','empty','failed','cancelled','imported')),
    message TEXT NOT NULL, target INTEGER NOT NULL, focus TEXT NOT NULL, context TEXT NOT NULL,
    searches INTEGER NOT NULL DEFAULT 0, summary TEXT NOT NULL DEFAULT '',
    candidates TEXT NOT NULL DEFAULT '[]', items TEXT NOT NULL DEFAULT '[]',
    imported_indices TEXT NOT NULL DEFAULT '[]'
);
CREATE UNIQUE INDEX pool_active ON pool_runs ((1)) WHERE status IN ('queued','running');
''', '''
-- v5. Keep daily work independent from both application status and preference events.
CREATE TABLE IF NOT EXISTS daily_actions (
    job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    started INTEGER NOT NULL DEFAULT 0 CHECK(started IN (0,1)),
    pinned INTEGER NOT NULL DEFAULT 0, done_on TEXT, resume_on TEXT,
    ready INTEGER CHECK(ready IN (0,1))
);
CREATE UNIQUE INDEX IF NOT EXISTS daily_current ON daily_actions(started) WHERE started=1;
''' + RECHECK + '\n' + DUPLICATES,
    # v6. Private application work stays separate from source fields and votes.
    '\n'.join((MATERIALS, CONTACTS, CALENDAR))]


def init_db():
    from .services.actions import seed
    Path(DB_PATH).parent.mkdir(exist_ok=True, parents=True)
    with LOCK, closing(connect()) as db, db:
        version = db.execute('PRAGMA user_version').fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError('数据库版本较新，请使用与之匹配的 PhD Compass')
        for i in range(version, len(MIGRATIONS)):
            db.executescript(f'BEGIN IMMEDIATE;{MIGRATIONS[i]}\nPRAGMA user_version={i+1};COMMIT;')
        db.execute('BEGIN IMMEDIATE')
        seed(db)


def settings(db):
    config = DEFAULTS.copy()
    for key, value in db.execute('SELECT key,value FROM settings'):
        if key in config:
            config[key] = json.loads(value)
    return config


def save_settings(db, values):
    db.executemany('INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)',
                   [(k, dump(v)) for k, v in values.items() if k in DEFAULTS])
