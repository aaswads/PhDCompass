"""Personal, job-specific reminders and read-only deadline projections."""
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import database as store
from . import deadlines, ranking
from .timezones import BEIJING, deadline_clock

router = APIRouter(prefix='/api/calendar')
ID_LIMIT = 2**63 - 1


def _available(job):
    return (not job.get('duplicate_of') and job['state'] != 'archived'
            and job['application'] not in ('已录取', '已收到拒信', '放弃申请'))


def _calendar_nodes(job, now):
    """Use all resolved nodes, preserving source-day precision if no clock is known."""
    if (job.get('eligible') == 0 or job.get('effective_track') == 'paused'
            or (job.get('recheck') or {}).get('status') == 'closed'):
        return []
    submitted = job['application'] in ('已申请', '等待回复', '面试中')
    result = []
    for node in job.get('deadline_nodes', []):
        if submitted and node['kind'] == '申请':
            continue
        value = node['date']
        if not value:
            continue
        if job.get('milestones') is None and (deadlines._PENDING_DATE.search(node['note'])
                                               or deadlines._UNCERTAIN.search(node['note'])):
            continue
        clock = deadline_clock(node, now) if len(value) == 10 else None
        item = dict(kind=node['kind'], day=value)
        if clock:
            day, time = clock['beijing'].split()
            item.update(day=day, time=time, local=clock['local'], timezone=clock['timezone'])
        if item not in result:
            result.append(item)
    return result


def attach(db, jobs):
    now = datetime.now(BEIJING)
    index = {}
    for job in jobs:
        job['reminders'] = []
        job['calendar_nodes'] = []
        if _available(job):
            job['calendar_nodes'] = _calendar_nodes(job, now)
            index[job['id']] = job
    if index:
        for row in db.execute('SELECT * FROM calendar_reminders ORDER BY day, id'):
            if row['job_id'] in index:
                index[row['job_id']]['reminders'].append({**dict(row), 'done': bool(row['done'])})
    return jobs


class Job(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    job_id: int = Field(ge=1, le=ID_LIMIT)


class Reminder(Job):
    day: str = Field(pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')
    title: str = Field(min_length=1, max_length=140)

    @field_validator('day')
    @classmethod
    def valid_day(cls, value):
        date.fromisoformat(value)
        return value

    @field_validator('title')
    @classmethod
    def clean_title(cls, value):
        value = value.strip()
        if not value or not value.isprintable():
            raise ValueError('请填写一行提醒内容')
        return value


class Change(Job):
    version: str = Field(pattern=r'^[0-9a-f]{32}$')
    action: Literal['done', 'reopen', 'delete']


class Edit(Reminder):
    version: str = Field(pattern=r'^[0-9a-f]{32}$')
    action: Literal['edit']


def _check(db, job_id):
    found = ranking.jobs_for(db, store.settings(db), [job_id])
    if not found or not _available(found[0]):
        raise ValueError('岗位已移出日历，请刷新后重新选择')


@router.post('/reminders')
def create(data: Reminder):
    with store.session(True) as db:
        _check(db, data.job_id)
        row = db.execute('INSERT INTO calendar_reminders(job_id, day, title, version) VALUES (?,?,?,?)',
                         (data.job_id, data.day, data.title, uuid4().hex))
        return dict(id=row.lastrowid)


@router.post('/reminders/{reminder_id}')
def update(reminder_id: Annotated[int, Path(ge=1, le=ID_LIMIT)], data: Edit | Change):
    with store.session(True) as db:
        _check(db, data.job_id)
        current = db.execute('SELECT version FROM calendar_reminders WHERE id=? AND job_id=?',
                             (reminder_id, data.job_id)).fetchone()
        if not current or current['version'] != data.version:
            raise HTTPException(409, '提醒已有变化，请刷新页面后重试')
        if data.action == 'delete':
            db.execute('DELETE FROM calendar_reminders WHERE id=?', (reminder_id,))
        elif data.action == 'edit':
            db.execute('UPDATE calendar_reminders SET day=?, title=?, version=? WHERE id=?',
                       (data.day, data.title, uuid4().hex, reminder_id))
        else:
            db.execute('UPDATE calendar_reminders SET done=?, version=? WHERE id=?',
                       (data.action == 'done', uuid4().hex, reminder_id))
        return dict(id=reminder_id)
