"""Local-only advisor notes. No network calls, e-mail delivery or preference events."""
from datetime import date, datetime
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import database as store
from .timezones import BEIJING

router = APIRouter(prefix='/api/contacts')
JobId = Annotated[int, Path(ge=1, le=2**63-1)]
RowId = Annotated[int, Field(ge=1, le=2**63-1)]


def _date(value):
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        raise ValueError('请填写完整日期')
    return date.fromisoformat(value)


class StrictFields(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)


class Profile(StrictFields):
    name: str = Field(max_length=200)
    email: str = Field(max_length=320)
    url: str = Field(max_length=2048)
    notes: str = Field(max_length=5000)
    topic: str = Field(max_length=250)
    signature: str = Field(max_length=100)
    subject: str = Field(max_length=500)
    body: str = Field(max_length=20000)
    next_on: str

    @field_validator('next_on')
    @classmethod
    def check_next(cls, text):
        if text:
            _date(text)
        return text

    @field_validator('url')
    @classmethod
    def check_url(cls, text):
        if text:
            parts = urlsplit(text)
            if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username is not None
                    or re.search(r'[\s\\\x00-\x1f]', text)):
                raise ValueError('请输入以 http 或 https 开头的导师主页地址')
        return text

    @field_validator('email')
    @classmethod
    def check_email(cls, text):
        if text and not re.fullmatch(r'[^@\s,;<>]+@[^@\s,;<>]+', text):
            raise ValueError('请填写一个邮箱地址')
        return text

    @field_validator('name', 'topic', 'signature', 'subject')
    @classmethod
    def one_line(cls, text):
        if re.search(r'[\x00-\x1f]', text):
            raise ValueError('请使用单行文字')
        return text


class Command(StrictFields):
    # Guard against overwriting newer drafts and reminders from another tab.
    version: int = Field(ge=0, le=2**63-1)


class Save(Command):
    action: Literal['save']
    profile: Profile


class Log(Command):
    action: Literal['log']
    id: RowId | None = None
    happened_on: str
    kind: Literal['sent', 'received', 'meeting', 'note']
    person: str = Field(default='', max_length=200)
    notes: str = Field(min_length=1, max_length=5000)


class Toggle(Command):
    action: Literal['undo', 'restore']
    id: RowId


class Complete(Command):
    action: Literal['complete']


def attach(db, jobs):
    """Only non-content summaries go to the dashboard or calendar."""
    if not jobs:
        return jobs
    summaries = {}
    rows = db.execute("""
        SELECT p.job_id, p.next_on, p.subject!='' OR p.body!='' AS has_draft,
               count(l.id) AS n, max(l.happened_on) AS last_on
          FROM contact_profiles p LEFT JOIN contact_logs l
            ON p.job_id=l.job_id AND l.undone=0 AND l.kind IN ('sent','received','meeting')
         GROUP BY p.job_id
    """)
    for row in rows:
        summaries[row['job_id']] = dict(next_on=row['next_on'], count=row['n'], last_on=row['last_on'] or '',
                                        has_draft=bool(row['has_draft']), configured=True)
    for job in jobs:
        job['contact_summary'] = summaries.get(job['id']) or dict(
            next_on='', count=0, last_on='', has_draft=False, configured=False)
    return jobs


def _profile(db, job_id):
    if not db.execute('SELECT 1 FROM jobs WHERE id=?', (job_id,)).fetchone():
        raise HTTPException(404, '找不到岗位')
    row = db.execute('SELECT * FROM contact_profiles WHERE job_id=?', (job_id,)).fetchone()
    return dict(row) if row else dict.fromkeys(Profile.model_fields, '') | dict(job_id=job_id, version=0)


@router.get('/{job_id}')
def read(job_id: JobId):
    with store.session() as db:
        profile = _profile(db, job_id)
        rows = db.execute("""SELECT * FROM contact_logs WHERE job_id=?
                            ORDER BY happened_on DESC, id DESC""", (job_id,))
        return dict(profile=profile, logs=[dict(row) for row in rows])


def _toggle(db, profile, cmd):
    ids = (profile['job_id'], cmd.id)
    row = db.execute('SELECT * FROM contact_logs WHERE job_id=? AND id=?', ids).fetchone()
    undo = cmd.action == 'undo'
    if not row or row['undone'] == undo:
        raise ValueError('找不到可操作的记录')
    db.execute('UPDATE contact_logs SET undone=? WHERE job_id=? AND id=?', (undo, *ids))
    # A subsequent reschedule always wins, even when undoing a completed reminder.
    day = row['reminder_on']
    if day and profile['next_on'] == ('' if undo else day):
        db.execute('UPDATE contact_profiles SET next_on=? WHERE job_id=?',
                   (day if undo else '', profile['job_id']))


@router.post('/{job_id}')
def change(job_id: JobId, cmd: Annotated[Save | Log | Toggle | Complete, Field(discriminator='action')]):
    today = datetime.now(BEIJING).date()
    with store.session(True) as db:
        profile = _profile(db, job_id)
        if profile['version'] != cmd.version:
            raise HTTPException(409, '联系资料已更新，请先复制编辑中的内容，再刷新页面')
        db.execute('INSERT OR IGNORE INTO contact_profiles(job_id) VALUES (?)', (job_id,))
        if isinstance(cmd, Save):
            fields = cmd.profile.model_dump()
            columns = ','.join(f'{key}=?' for key in fields)
            db.execute(f'UPDATE contact_profiles SET {columns} WHERE job_id=?', (*fields.values(), job_id))
        elif isinstance(cmd, Log):
            if _date(cmd.happened_on) > today:
                raise ValueError('沟通记录不能晚于今天，请将未来计划填在跟进日期中')
            values = (cmd.happened_on, cmd.kind, cmd.person, cmd.notes, job_id)
            if cmd.id is None:
                db.execute("""INSERT INTO contact_logs(happened_on,kind,person,notes,job_id)
                              VALUES(?,?,?,?,?)""", values)
            else:
                edited = db.execute("""UPDATE contact_logs SET happened_on=?,kind=?,person=?,notes=?
                                       WHERE job_id=? AND id=? AND undone=0 AND kind!='completed'""",
                                    (*values, cmd.id))
                if not edited.rowcount:
                    raise ValueError('找不到可编辑的记录')
        elif isinstance(cmd, Complete):
            if not profile['next_on']:
                raise ValueError('没有可完成的跟进提醒')
            db.execute("""INSERT INTO contact_logs(job_id,happened_on,kind,person,reminder_on)
                          VALUES(?,?,'completed',?,?)""",
                       (job_id, today.isoformat(), profile['name'], profile['next_on']))
            db.execute("UPDATE contact_profiles SET next_on='' WHERE job_id=?", (job_id,))
        else:
            _toggle(db, profile, cmd)
        db.execute('UPDATE contact_profiles SET version=version+1 WHERE job_id=?', (job_id,))
    return {'version': cmd.version + 1}
