"""Only restore named local snapshots. Always retain the replaced state."""
from contextlib import closing
from datetime import datetime
import os
import re
import sqlite3
from uuid import uuid4

from app import database as store


def folder():
    return store.DB_PATH.parent.parent / 'backups'


def snapshots():
    return [dict(name=p.name, size=p.stat().st_size) for p in
            sorted(folder().glob('compass-*.sqlite3'), reverse=True) if p.is_file() and not p.is_symlink()]


def verify(db):
    db.execute('PRAGMA trusted_schema=OFF')
    if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('备份未通过完整性校验')
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if not 1 <= version <= len(store.MIGRATIONS):
        raise ValueError('无法识别此版本的备份')
    for table in ('jobs', 'events', 'tags', 'job_tags', 'batches', 'settings'):
        db.execute(f'SELECT * FROM {table} LIMIT 1')
    if version >= 6:
        for table in ('material_items','material_files','contact_profiles','contact_logs','calendar_reminders'):
            db.execute(f'SELECT * FROM {table} LIMIT 0')


def create():
    with store.LOCK:
        folder().mkdir(parents=True, exist_ok=True)
        path = folder() / f"compass-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:6]}.sqlite3"
        temp = path.with_suffix('.part')
        with closing(store.connect()) as db, closing(sqlite3.connect(temp)) as dest:
            db.backup(dest)
            verify(dest)
        os.replace(temp, path)
        return path.name


def restore(name):
    with store.LOCK:
        if not re.fullmatch(r'compass-[\da-f-]+\.sqlite3', name) or name not in {s['name'] for s in snapshots()}:
            raise ValueError('请选择列表中的有效备份')
        source = folder() / name
        temp = store.DB_PATH.with_suffix('.restore')
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)) as db:
            verify(db)
            with closing(sqlite3.connect(temp)) as dest:
                db.backup(dest)
                verify(dest)
        saved = create()
        os.replace(temp, store.DB_PATH)
        try:
            store.init_db()
            from .ranking import jobs_for
            from . import calendar_events, contacts, materials
            with store.session() as db:
                jobs = jobs_for(db, store.settings(db))
                for module in (calendar_events, contacts, materials):
                    module.attach(db, jobs)
        except Exception:
            with closing(sqlite3.connect(folder() / saved)) as old, closing(store.connect()) as dest:
                old.backup(dest)
            raise ValueError('备份内容不兼容，已回滚') from None
        return saved
