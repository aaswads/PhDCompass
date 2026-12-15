"""Search, verify, then publish the final decision and any new jobs atomically."""
import json
import logging
import threading
from datetime import date, datetime
from uuid import uuid4

from app import database as store
from . import codex_runner as runner, pool_import, preference, ranking, search_skills

_workers = {}
_ACTIVE = ('queued', 'running')


def _context(db):
    settings = store.settings(db)
    p = preference.analyze(db, settings, ranking.jobs_for(db, settings), diagnostics=False)
    recent = db.execute("""SELECT items FROM pool_runs WHERE status='imported'
                         ORDER BY rowid DESC LIMIT 3""")
    results = [item for run in recent for item in json.loads(run['items'])]
    repeats = sum(item['status'] == 'duplicate' for item in results)
    # Only a search instruction goes to Codex. Keep previous listings and the
    # user's actual decisions local, including their reasons for archiving.
    fresh = len(results) >= 3 and repeats * 2 >= len(results)
    return dict(increase=p['suggest_increase'], decrease=p['suggest_decrease'],
                combinations=[c['terms'] for c in p['combinations']],
                strategy=p['strategy'], evaluated=p['evaluated'], pairs=p['comparison']['pairs'],
                total=p['total'], explicit=p['explicit'], fresh=fresh)


def _public(row):
    items = json.loads(row['items'])
    indices = json.loads(row['imported_indices'])
    data = {key: row[key] for key in ('id', 'batch', 'created_at', 'updated_at', 'status',
                                       'message', 'focus', 'summary', 'searches')}
    counts = {s: sum(i['status'] == s for i in items) for s in ('new','duplicate','review','expired')}
    context = json.loads(row['context'])
    return dict(**data, limit=row['target'], items=items, counts=counts, imported=len(indices),
                mode=context.get('mode', 'standard'), skills=context.get('skills', []),
                refill=context.get('refill', False), supplement=context.get('supplement'),
                imported_indices=indices)


def _get(db, run_id):
    row = db.execute('SELECT * FROM pool_runs WHERE id=?', (run_id,)).fetchone()
    if row is None:
        raise ValueError('找不到该检索记录，请刷新页面')
    return row


def recover():
    """On startup or database restore, never replay a paid search automatically."""
    with store.session(True) as db:
        db.execute("""UPDATE pool_runs SET status='failed', updated_at=?, message=?
                   WHERE status IN ('queued','running')""",
                   (store.now(), '上次检索因服务重启或恢复备份而中断，可重新发起。'))


def ensure_idle():
    if _workers:
        raise ValueError('正在联网检索，请先取消或等待结束，再恢复备份')


def shutdown():
    with store.LOCK:
        workers = list(_workers.values())
        for cancel, _ in workers:
            cancel.set()
    for _, worker in workers:
        worker.join(timeout=5)


def overview(recheck=False):
    from . import recheck as checks
    status = runner.check(recheck=recheck)
    manifest, _ = search_skills.load()
    with store.session() as db:
        runs = [_public(r) for r in db.execute('SELECT * FROM pool_runs ORDER BY rowid DESC LIMIT 30')]
        return dict(codex=status, context=_context(db), runs=runs, skills=manifest, recheckActive=checks.active(db))


def result(run_id):
    """Read one run without reloading the installation or the owner's preferences."""
    with store.session() as db:
        return _public(_get(db, run_id))


def start(limit, focus, *, refill=False, mode='standard'):
    if mode not in ('standard', 'skills'):
        raise ValueError('不支持的检索模式')
    manifest, rules = search_skills.load() if mode == 'skills' else ([], '')
    if mode == 'skills' and (not rules or len(manifest) != 3 or not all(s['ready'] for s in manifest)):
        missing = '、'.join(s['name'] for s in manifest if not s['ready'])
        raise ValueError(f'联合检索所需的技能未就绪（{missing or "规则不完整"}）。可重新检测或改用常规检索。')
    codex = runner.check(recheck=True)
    if not codex['ready']:
        raise ValueError(codex['message'])
    from . import recheck
    with store.LOCK:
        recheck.ensure_idle()
        with store.session(True) as db:
            if recheck.active(db) or _workers or db.execute("SELECT 1 FROM pool_runs WHERE status IN ('queued','running')").fetchone():
                raise ValueError('已有检索任务在运行，请等待结束或先取消')
            ctx = _context(db)
            ctx.update(refill=refill, mode=mode, skills=manifest)
            run_id, now = uuid4().hex, store.now()
            batch = f'Codex-{datetime.now():%Y%m%d-%H%M}-{run_id[:6]}'
            db.execute("""INSERT INTO pool_runs
                       (id,batch,created_at,updated_at,status,message,target,focus,context)
                       VALUES (?,?,?,?,'queued',?,?,?,?)""",
                       (run_id,batch,now,now,'已排队，准备启动 Codex',limit,focus,store.dump(ctx)))
            result = _public(_get(db,run_id))
        # Keep the same exact rules for the lifetime of the run. Only the
        # manifest belongs in the DB, API response and backup, never the text.
        if rules:
            ctx['_skill_rules'] = rules
        cancel = threading.Event()
        worker = threading.Thread(target=_work, args=(run_id, ctx, focus, limit, cancel),
                                  daemon=True, name='compass-search')
        _workers[run_id] = (cancel, worker)
        try:
            worker.start()
        except RuntimeError:
            _workers.pop(run_id, None)
            _finish(run_id, 'failed', '无法启动检索，请重新启动工作台后重试')
            raise ValueError('无法启动检索') from None
        return result


def _finish(run_id, status, message):
    with store.session(True) as db:
        db.execute("""UPDATE pool_runs SET status=?,message=?,updated_at=?
                   WHERE id=? AND status IN ('queued','running')""",
                   (status,message,store.now(),run_id))


def _publish(db, row, candidates, summary, *, originals, supplement=None):
    """Caller owns the write transaction. Screen against the latest user data."""
    today, batch = date.today(), row['batch']
    items = pool_import.preview(db, candidates, batch, today)['items']
    context = json.loads(row['context'])
    if supplement:
        context['supplement'] = supplement
    indices = []
    for item in items:
        if item['status'] != 'new':
            continue
        if len(indices) < row['target']:
            indices.append(item['index'])
        else:
            item.update(status='review', message='本轮已达到新增上限')
    if indices:
        pool_import.commit(db, candidates, batch, today, indices)
    for item in items:
        if item['status'] == 'new':
            item['message'] = '已加入未筛选岗位'
        elif supplement and supplement['failed'] and item['recheck']:
            item['message'] = '补充核验未完成，' + item['message']
        # Recheck is a transient decision, never a pending task for the user.
        del item['recheck']
    status = 'imported' if items else 'empty'
    message = f'本次检索返回 {len(items)} 个岗位，新增 {len(indices)} 个。'
    db.execute("""UPDATE pool_runs SET status=?,message=?,updated_at=?,summary=?,candidates=?,
               items=?,imported_indices=?,context=? WHERE id=?""",
               (status, message, store.now(), summary, store.dump(originals), store.dump(items),
                store.dump(indices), store.dump(context), row['id']))


def _work(run_id, ctx, focus, limit, cancel):
    def progress(searches, message=None):
        if not message:
            message = '正在检索并核对招生页面' if searches else '正在连接 Codex，等待返回网页检索进度'
        with store.session(True) as db:
            db.execute("""UPDATE pool_runs SET searches=?,status='running',updated_at=?,message=?
                       WHERE id=? AND status IN ('queued','running')""",
                       (searches, store.now(), message, run_id))
    try:
        progress(0)
        if cancel.is_set():
            return
        result = runner.run(ctx, focus, limit, cancel, progress)
        if cancel.is_set():
            return
        originals = result['candidates'][:limit]
        candidates = list(originals)
        with store.session() as db:
            row = _get(db, run_id)
            if row['status'] not in _ACTIVE or cancel.is_set():
                return
            preview = pool_import.preview(db, candidates, row['batch'], date.today())
            prior_searches = row['searches']
        disputed = [item['index'] for item in preview['items'] if item['recheck']]
        # Reserve places for all unresolved rows. Verification and discovery of
        # replacements share one extra CLI turn, even if that turn finds repeats.
        gap = max(0, limit - preview['counts']['new'] - len(disputed)) if ctx['refill'] else 0
        supplement = None
        if (disputed or gap) and not cancel.is_set():
            supplement = dict(checked=len(disputed), requested=gap, returned=0, failed=False)
            steps = []
            if disputed:
                steps.append(f'复核 {len(disputed)} 个岗位的招生公告和申请日期')
            if gap:
                steps.append(f'从其他来源补搜最多 {gap} 个岗位')

            def verifying(count):
                progress(prior_searches + count, '正在' + '，并'.join(steps))
            verifying(0)
            try:
                options = dict(context=ctx, exclude=originals, gap=gap) if gap else {}
                if not gap and ctx['mode'] == 'skills':
                    options['context'] = ctx
                elif not gap and ctx['explicit'].get('hard'):
                    options['context'] = {'explicit': {'hard': ctx['explicit']['hard']}}
                updates = runner.verify([candidates[i] for i in disputed], focus, cancel, verifying, **options)
                if not len(disputed) <= len(updates) <= len(disputed) + gap:
                    raise ValueError('复核结果数量不符')
                for i, item in zip(disputed, updates):
                    candidates[i] = item
                additions = updates[len(disputed):]
                candidates.extend(additions)
                originals.extend(additions)
                supplement['returned'] = len(additions)
            except ValueError:
                # A failed second lookup cannot promote an unresolved result or
                # prevent the already verified jobs from being added.
                supplement['failed'] = True
        with store.session(True) as db:
            row = _get(db, run_id)
            if row['status'] not in _ACTIVE or cancel.is_set():
                return
            _publish(db, row, candidates, result['summary'], originals=originals,
                     supplement=supplement)
    except ValueError as exc:
        _finish(run_id, 'failed', str(exc)[:500])
    except Exception as exc:
        logging.error('Search task failed: %s', type(exc).__name__)
        _finish(run_id, 'failed', '检索程序异常，未导入任何岗位。请重新检测 Codex 后重试。')
    finally:
        with store.LOCK:
            if cancel.is_set():
                _finish(run_id, 'cancelled', '检索已取消，岗位库未变。')
            _workers.pop(run_id, None)


def cancel(run_id):
    with store.session(True) as db:
        if _get(db, run_id)['status'] not in _ACTIVE or run_id not in _workers:
            raise ValueError('该任务已结束或无法取消，请刷新检索记录')
        _workers[run_id][0].set()
        db.execute("""UPDATE pool_runs SET status='cancelled',updated_at=?,message=? WHERE id=?""",
                   (store.now(),'检索已取消，岗位库未变。',run_id))
        return _public(_get(db,run_id))


def download(run_id):
    with store.session() as db:
        row = _get(db, run_id)
        added = set(json.loads(row['imported_indices']))
        items = [item for item in json.loads(row['items']) if item['index'] in added]
        if not items or row['status'] != 'imported':
            raise ValueError('该批次没有可下载的新增岗位')
        return row['batch'], pool_import.workbook(items, row['batch'])
