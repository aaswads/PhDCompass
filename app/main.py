"""Local JSON API and offline static assets."""
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import date
from typing import Literal
import json
import sqlite3

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import database as store
from .services import actions, backup, excel_import, export, preference, ranking, pool, recheck, duplicates, guidance
from .services import materials, contacts, calendar_events
from .services.deadlines import infer_milestones


@asynccontextmanager
async def lifespan(_app):
    store.init_db()
    pool.recover()
    recheck.recover()
    try:
        yield
    finally:
        recheck.shutdown()
        pool.shutdown()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1200, compresslevel=3)


@app.middleware("http")
async def local_requests(request: Request, call_next):
    if request.method not in ('GET', 'HEAD'):
        # Browsers cannot send this header cross-origin without CORS preflight.
        if request.headers.get('x-compass') != 'local':
            return JSONResponse({'detail': '仅允许从本地工作台操作'}, 403)
        if int(request.headers.get('content-length', '0')) > 26 * 1024 * 1024:
            return JSONResponse({'detail': '文件过大，请减小文件大小后重试'}, 413)
    response = await call_next(request)
    response.headers.update({
        'Cache-Control': 'no-store',
        'Content-Security-Policy': "default-src 'self'; style-src 'self' 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; object-src 'none'",
        'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff'
    })
    return response


app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost', '127.0.0.1'])


@app.exception_handler(ValueError)
async def validation_error(_request, exc):
    return JSONResponse({'detail': str(exc)}, 400)


@app.exception_handler(sqlite3.Error)
async def database_error(_request, exc):
    return JSONResponse({'detail': '数据库操作失败，变更已回滚。' + str(exc)}, 409)


def workspace_jobs(db, config, ids=None):
    # Only the local workspace needs reminders and progress. Keep them out of
    # searches, preference analysis, and ordinary job exports.
    jobs = ranking.jobs_for(db, config, ids)
    materials.attach(db, jobs)
    contacts.attach(db, jobs)
    calendar_events.attach(db, jobs)
    return jobs


def compact(jobs):
    return [{key: v for key, v in j.items() if key not in ('raw', 'links', 'background', 'source_note')}
            for j in jobs]


@app.get('/api/health')
def health():
    return Response('PhD Compass', media_type='text/plain')


@app.get('/api/state')
def state():
    with store.session() as db:
        config = store.settings(db)
        batches = [{**dict(b), 'report': json.loads(b['report'])}
                   for b in db.execute('SELECT * FROM batches ORDER BY id DESC')]
        active = db.execute("SELECT 1 FROM pool_runs WHERE status IN ('queued','running')").fetchone()
        jobs = workspace_jobs(db, config)
        day = guidance.today().isoformat()
        guidance.attach(db, config, jobs, day)
        return dict(jobs=compact(jobs), settings=config, poolActive=bool(active),
                    today=day, recheckActive=recheck.active(db),
                    progress=ranking.progress(db, config), batches=batches,
                    tags=[dict(t) for t in db.execute('SELECT * FROM tags ORDER BY id')],
                    backups=backup.snapshots())


class TodayAction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: int = Field(ge=1, le=2**63 - 1, strict=True)
    action: Literal['start','done','defer','restore','pin','unpin','ready','missing','clear']
    resume_on: date | None = None


@app.post('/api/today')
def today_action(spec: TodayAction):
    with store.session(True) as db:
        jobs = workspace_jobs(db, store.settings(db), [spec.id])
        if not jobs:
            raise HTTPException(404, '找不到岗位')
        guidance.change(db, jobs[0], spec.action, spec.resume_on)
    return state()


@app.get('/api/jobs/{job_id}')
def detail(job_id: int):
    with store.session() as db:
        jobs = workspace_jobs(db, store.settings(db), [job_id])
        if not jobs:
            raise HTTPException(404, '找不到岗位')
        events = [dict(e) for e in db.execute('SELECT kind,round_id,created_at,undone FROM events WHERE job_id=? ORDER BY id DESC LIMIT 40', (job_id,))]
        return {**jobs[0], 'history': events, 'inferred_nodes': infer_milestones(jobs[0])}


@app.post('/api/actions')
def apply_action(payload: dict):
    with store.session(True) as db:
        config = store.settings(db)
        previous = dict(db.execute("""SELECT j.id, j.application FROM daily_actions AS a
                                    JOIN jobs AS j ON j.id=a.job_id""")) if payload.get('kind') == 'edit' else {}
        result = actions.act(db, {**payload, 'round_id': config['round_id']})
        jobs = workspace_jobs(db, config, result['ids'])
        if result['kind'] not in ('expose', 'reorder', 'tags'):
            guidance.after_edit(db, jobs, previous)
        return dict(result=result, jobs=compact(jobs),
                    progress=ranking.progress(db, config))


@app.post('/api/tags')
def tag_change(payload: dict):
    with store.session(True) as db:
        return actions.manage_tag(db, payload)


@app.post('/api/import')
def xlsx(file: UploadFile = File(), mapping: str = Form('{}'), choices: str = Form('{}'),
         commit: bool = Form(False)):
    name = Path(file.filename or '').name
    if not name.lower().endswith('.xlsx'):
        raise ValueError('请上传 .xlsx 文件')
    with store.session(commit) as db:
        return excel_import.run(db, file.file.read(), name, json.loads(mapping), json.loads(choices), commit)


class Options(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    theme: Literal['light', 'dark']
    blind: bool
    order: Literal['match', 'date', 'random', 'topic', 'batch', 'learned', 'source']
    priority: list[int]
    strategy: list[int]
    weights: dict[str, float]
    explicit: dict[str, str]
    round_id: int = Field(ge=1)

    @model_validator(mode='after')
    def validate_fields(self):
        for split in (self.priority, self.strategy):
            if len(split) != 3 or min(split) < 0 or sum(split) != 100:
                raise ValueError('各组比例须为非负整数且总计为 100')
        if self.weights.get('skip') != 0:
            raise ValueError('跳过表示暂不评价，权重固定为零')
        if self.weights.keys() != store.DEFAULTS['weights'].keys() or any(abs(v) > 100 for v in self.weights.values()):
            raise ValueError('行为权重须在 -100 到 100 之间')
        if self.explicit.keys() != store.DEFAULTS['explicit'].keys() or any(len(v) > 5000 for v in self.explicit.values()):
            raise ValueError('请检查偏好文本，每项最多 5000 字')
        return self


@app.post('/api/settings')
def settings(changes: dict):
    with store.session(True) as db:
        old = store.settings(db)
        opts = Options.model_validate({**old, **changes}).model_dump()
        if opts['round_id'] not in (old['round_id'], old['round_id'] + 1):
            raise ValueError('轮次已变化，请刷新后重试')
        store.save_settings(db, opts)
        return opts


@app.get('/api/insights')
def insights():
    with store.session() as db:
        config = store.settings(db)
        return preference.analyze(db, config, ranking.jobs_for(db, config))


FORMATS = {
    'json': ('compass.json', 'application/json'), 'csv': ('compass.csv', 'text/csv'),
    'xlsx': ('compass.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
    'profile': ('preference_profile.json', 'application/json'),
    'report': ('preference_report.md', 'text/markdown')
}


@app.get('/api/export/{fmt}')
def download(fmt: str):
    if fmt not in FORMATS:
        raise HTTPException(404)
    name, mime = FORMATS[fmt]
    with store.session() as db:
        config = store.settings(db)
        body = export.generate(db, config, ranking.jobs_for(db, config), fmt)
    return Response(content=body, media_type=mime, headers={'Content-Disposition': f'attachment; filename="{name}"'})


@app.post('/api/backup')
def snapshot():
    return dict(name=backup.create())


@app.post('/api/restore')
def restore(payload: dict):
    if payload.get('confirm') is not True or not isinstance(payload.get('name'), str):
        raise ValueError('请先确认要恢复的备份')
    with store.LOCK:
        pool.ensure_idle()
        recheck.ensure_idle()
        saved = backup.restore(payload['name'])
        pool.recover()
        recheck.recover()
        return dict(saved=saved)


class SearchSpec(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    mode: Literal['standard', 'skills'] = 'standard'
    limit: int = Field(default=5, ge=1, le=15)
    focus: str = Field(default='', max_length=1200)
    refill: bool = False


@app.get('/api/pool')
def pool_overview(recheck: bool = False):
    return pool.overview(recheck)


@app.post('/api/pool/start')
def start_pool(spec: SearchSpec):
    return pool.start(spec.limit, spec.focus.strip(), refill=spec.refill, mode=spec.mode)


@app.post('/api/pool/{run_id}/cancel')
def cancel_pool(run_id: str):
    return pool.cancel(run_id)


@app.get('/api/pool/{run_id}')
def pool_result(run_id: str):
    return pool.result(run_id)


@app.get('/api/pool/{run_id}/xlsx')
def pool_download(run_id: str):
    batch, body = pool.download(run_id)
    return Response(content=body, media_type=FORMATS['xlsx'][1],
                    headers={'Content-Disposition': f'attachment; filename="{batch}.xlsx"'})


app.include_router(recheck.router)
app.include_router(duplicates.router)
app.include_router(materials.router)
app.include_router(contacts.router)
app.include_router(calendar_events.router)
app.mount('/', StaticFiles(directory=store.ROOT / 'frontend', html=True), name='app')
