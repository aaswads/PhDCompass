"""Manual verification of existing vacancies. Never writes jobs or user decisions."""
import json
import logging
import threading
from uuid import uuid4

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app import database as store
from . import codex_runner as runner, recheck_evidence as evidence, search_skills
from .recheck_schema import MIGRATION

router = APIRouter(prefix='/api/recheck')
LIMIT = 5
_PAGE = 10
_workers = {}
_ACTIVE = ('queued', 'running')


def _installed(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recheck_runs'").fetchone()


def active(db):
    return bool(_installed(db) and db.execute(
        "SELECT 1 FROM recheck_runs WHERE status IN ('queued','running')").fetchone())


def ensure_idle():
    if _workers:
        raise ValueError('正在联网复核，请先取消或等本批结束')


def shutdown():
    with store.LOCK:
        workers = list(_workers.values())
        for cancel, _ in workers:
            cancel.set()
    for _, worker in workers:
        worker.join(timeout=5)


def recover():
    with store.session(True) as db:
        if _installed(db):
            db.execute("""UPDATE recheck_runs SET status='failed',updated_at=?,message=?
                          WHERE status IN ('queued','running')""",
                       (store.now(), '上次复核因服务重启或恢复备份而中断，没有自动重试。'))


def _snapshot(job):
    # Source date and status stay local. A later import can invalidate an old observation.
    return dict(**evidence.public_job(job), deadline=job.get('deadline_text') or job.get('deadline') or '',
                status=job.get('source_status') or '', checked_at=job.get('checked_at') or '')


def attach(db, jobs):
    indexed = {job['id']: job for job in jobs}
    for job in jobs:
        job['recheck'] = None
    if not indexed or not _installed(db):
        return jobs
    rows = db.execute("""SELECT job_id,original,result FROM recheck_items WHERE id IN (
                        SELECT MAX(id) FROM recheck_items WHERE result IS NOT NULL GROUP BY job_id)""")
    for row in rows:
        job = indexed.get(row['job_id'])
        if job and _snapshot(job) == json.loads(row['original']):
            job['recheck'] = json.loads(row['result'])
    return jobs


def _selected(db, ids):
    from . import duplicates
    placeholders = ','.join('?' for _ in ids)
    rows = db.execute(f'SELECT id,data FROM jobs WHERE id IN ({placeholders})', ids)
    jobs = [{**json.loads(row['data']), 'id': row['id']} for row in rows]
    duplicates.attach(db, jobs)
    return {j['id']: j for j in jobs if not j.get('duplicate_of')}


def _public(db, run):
    if run is None:
        raise ValueError('找不到该复核记录')
    result = dict(run)
    result['skills'] = json.loads(run['skills'])
    items = db.execute('SELECT * FROM recheck_items WHERE run_id=? ORDER BY id', (run['id'],))
    result['items'] = [dict(job_id=r['job_id'], original=json.loads(r['original']),
                            result=json.loads(r['result']) if r['result'] else None,
                            changes=json.loads(r['changes']), message=r['message']) for r in items]
    return result


def _get(db, run_id):
    return _public(db, db.execute('SELECT * FROM recheck_runs WHERE id=?', (run_id,)).fetchone())


@router.get('')
def overview(offset: int = Query(default=0, ge=0, le=1000000), recheck: bool = False):
    codex = runner.check(recheck=recheck)
    skills, _ = search_skills.load()
    with store.session() as db:
        rows = db.execute("SELECT * FROM recheck_runs ORDER BY rowid DESC LIMIT ? OFFSET ?",
                          (_PAGE + 1, offset)).fetchall()
        pool = db.execute("SELECT 1 FROM pool_runs WHERE status IN ('queued','running')").fetchone()
        return dict(limit=LIMIT, codex=codex, skills=skills, poolActive=bool(pool),
                    more=len(rows) > _PAGE, runs=[_public(db, row) for row in rows[:_PAGE]])


@router.get('/{run_id}')
def result(run_id: str):
    with store.session() as db:
        return _get(db, run_id)


def _finish(run_id, status, message):
    with store.session(True) as db:
        db.execute("""UPDATE recheck_runs SET status=?,updated_at=?,message=?
                      WHERE id=? AND status IN ('queued','running')""",
                   (status, store.now(), message, run_id))


def _publish(db, run, checks):
    latest = _selected(db, [item['job_id'] for item in run['items']])
    attach(db, list(latest.values()))
    accepted = 0
    for item, (data, message) in zip(run['items'], checks, strict=True):
        job = latest.get(item['job_id'])
        if not job or item['original'] != _snapshot(job):
            data, message = None, '岗位记录已变化，未采用本次复核'
        changes = {}
        if data:
            previous = job['recheck'] or {**job, **item['original']}
            for k, v in data.items():
                if k in ('evidence', 'checked_at', 'authority_url') or not v or v in ('unknown', 'uncertain'):
                    continue
                old = previous.get(k)
                if old and old != v:
                    changes[k] = old
            accepted += 1
        db.execute("""UPDATE recheck_items SET result=?,changes=?,message=?
                      WHERE run_id=? AND job_id=?""",
                   (store.dump(data) if data else None, store.dump(changes), message, run['id'], item['job_id']))
    summary = f'已复核 {len(checks)} 个岗位，{accepted} 个有可采信的公告依据。'
    db.execute("UPDATE recheck_runs SET status='completed',updated_at=?,message=? WHERE id=?",
               (store.now(), summary, run['id']))


def _work(run_id, entries, rules, cancel):
    def progress(count):
        with store.session(True) as db:
            db.execute("""UPDATE recheck_runs SET status='running',searches=?,updated_at=?,message=?
                          WHERE id=? AND status IN ('queued','running')""",
                       (count, store.now(), '正在核对公告、申请入口和截止时间', run_id))
    try:
        if cancel.is_set():
            return
        progress(0)
        checks = evidence.verify(entries, rules, cancel, progress)
        with store.session(True) as db:
            run = _get(db, run_id)
            if not cancel.is_set() and run['status'] in _ACTIVE:
                _publish(db, run, checks)
    except ValueError as exc:
        if not cancel.is_set():
            _finish(run_id, 'failed', str(exc)[:350])
    except Exception as exc:
        logging.error('Recheck task failed: %s', type(exc).__name__)
        _finish(run_id, 'failed', '复核任务异常，未采用本次结果。')
    finally:
        with store.LOCK:
            if cancel.is_set():
                _finish(run_id, 'cancelled', '复核已取消，未采用本次结果。')
            _workers.pop(run_id, None)


class Batch(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    ids: list[int] = Field(min_length=1, max_length=LIMIT)
    confirm: bool


@router.post('/start')
def start(batch: Batch):
    from . import pool
    ids = batch.ids
    if not batch.confirm or len(set(ids)) != len(ids) or not all(0 < i <= 2**63 - 1 for i in ids):
        raise ValueError('请确认复核范围，所选岗位不能重复')
    skills, rules = search_skills.load()
    if not rules or len(skills) != 3 or not all(s['ready'] for s in skills):
        raise ValueError('联合检索的三个技能未全部就绪，请检查安装后重新检测。')
    status = runner.check(recheck=True)
    if not status['ready']:
        raise ValueError(status['message'])
    with store.LOCK:
        ensure_idle()
        pool.ensure_idle()
        with store.session(True) as db:
            if active(db) or db.execute("SELECT 1 FROM pool_runs WHERE status IN ('queued','running')").fetchone():
                raise ValueError('已有联网任务在运行，请先取消或等本批结束')
            jobs = _selected(db, ids)
            if len(jobs) != len(ids):
                raise ValueError('部分岗位不存在或已合并，请刷新后重新选择。')
            entries = [evidence.public_job(jobs[i]) for i in ids]
            if any(not (e['school'] and e['title'] and (e['url'] or e['external_id'])) for e in entries):
                raise ValueError('每个岗位都需要学校、标题，以及公开详情链接或官方编号。请调整本批选择。')
            run_id, now = uuid4().hex, store.now()
            db.execute("""INSERT INTO recheck_runs (id,created_at,updated_at,status,message,skills)
                          VALUES (?,?,?,'queued',?,?)""",
                       (run_id, now, now, '正在启动 Codex', store.dump(skills)))
            db.executemany('INSERT INTO recheck_items(run_id,job_id,original) VALUES (?,?,?)',
                           [(run_id, i, store.dump(_snapshot(jobs[i]))) for i in ids])
            public = _get(db, run_id)
        cancel = threading.Event()
        worker = threading.Thread(target=_work, args=(run_id, entries, rules, cancel),
                                  daemon=True, name='compass-recheck')
        _workers[run_id] = (cancel, worker)
        try:
            worker.start()
        except RuntimeError:
            _workers.pop(run_id, None)
            _finish(run_id, 'failed', '无法启动复核，请重启工作台后重试。')
            raise ValueError('无法启动复核') from None
        return public


@router.post('/{run_id}/cancel')
def cancel(run_id: str):
    with store.session(True) as db:
        if _get(db, run_id)['status'] not in _ACTIVE or run_id not in _workers:
            raise ValueError('任务已经结束，请刷新页面。')
        _workers[run_id][0].set()
        db.execute("UPDATE recheck_runs SET status='cancelled',updated_at=?,message=? WHERE id=?",
                   (store.now(), '复核已取消，未采用本次结果。', run_id))
        return _get(db, run_id)
