"""每日任务只记录操作进度。建议不回填个人判断，不产生偏好事件。"""
from datetime import datetime

from . import learning, preference
from .timezones import BEIJING


FOLLOW = {'已申请', '等待回复', '面试中'}
FUNDING = {'salary': (100, '带薪合同'), 'studentship': (90, '奖助岗位'),
           'competitive': (50, '竞争资助'), 'partial': (35, '部分资助'), 'self_funded': (0, '自费')}


def today():
    return datetime.now(BEIJING).date()


def in_scope(job):
    return (job['state'] != 'archived' and not job.get('duplicate_of')
            and (job['application'] in FOLLOW
                 or job['state'] == 'shortlist' and job['application'] in ('未申请', '准备申请')))


def _personal(job, model):
    if job.get('interest') is not None:
        return job['interest'] * 10, f"手填兴趣 {job['interest']:g}/10"
    evidence = []
    # A single pair gives at most a fifth of the weight of five different opponents.
    if job.get('favorite'):
        evidence.append((100, 3, '已心动'))
    if model['explicit']:
        positive = model['explicit'] > 0
        term = model['matched' if positive else 'avoided'][0]
        evidence.append((100 if positive else 0, 2, ('关注' if positive else '避开') + '「' + term + '」'))
    opponents = job['comparison']['opponents']
    if opponents and job.get('interest_estimate') is not None:
        confidence = min(1, opponents / 5)
        pair = 50 + (job['interest_estimate'] - 50) * confidence
        evidence.append((pair, 2 * confidence, f"比较倾向 {job['interest_estimate']:g}，{opponents} 个对手"))
    if model['score'] is not None:
        factor = model['factors'][0]
        signal = min(90, max(10, 50 + 15 * model['score']))
        evidence.append((signal, 1, f"历史偏好「{factor['name']}」等 {signal:.0f}/100"))
    if not evidence:
        return None, ''
    value = sum(v * w for v, w, _ in evidence) / sum(w for _, w, _ in evidence)
    return round(value, 1), ' · '.join(t for _, _, t in evidence)


def _score(job, model, ready, blind):
    factors = []

    def add(name, weight, value, note):
        if value is not None:
            factors.append(dict(name=name, weight=weight, value=round(value, 1), note=note))

    add('个人倾向', 30, *_personal(job, model))
    if not blind and job.get('score') is not None:
        add('AI 匹配', 25, job['score'] * 10, f"初始匹配 {job['score']:g}/10")
    days = job.get('days')
    if days is not None and days >= 0:
        add('时间紧迫度', 20, max(10, 100 - 3 * days), job['due_kind'] + ' ' + job['due'])
    funding = (job.get('recheck') or {}).get('funding_type')
    if funding in FUNDING:
        value, label = FUNDING[funding]
        add('资助', 15, value, '来源复核 · ' + label)
    checklist = job.get('materials_summary') or {}
    if checklist.get('total'):
        completed, total = checklist['done'], checklist['total']
        add('材料进度', 10, 100 * completed / total, f'清单已完成 {completed}/{total} 项')
    elif ready is not None:
        add('材料进度', 10, 100 if ready else 0, '已备齐' if ready else '尚有缺项')
    total = sum(f['weight'] for f in factors)
    score = round(sum(f['weight'] * f['value'] for f in factors) / total, 1) if total else None
    return dict(factors=factors, coverage=total, score=score)


def _task(job, ready):
    """Return the action and an explanation. Administrative blocks outrank any score."""
    stage, track = job['application'], job['effective_track']
    check = job.get('recheck') or {}
    if track == 'paused':
        return '暂缓', '已暂停跟进', '需要重启时，在申请计划中调整路线。'
    if stage in FOLLOW:
        if stage == '面试中':
            return '已投跟进', '面试中', '核对面试时间和参会方式，准备研究介绍。'
        return '已投跟进', stage, '查看申请系统和邮箱，记录新回复或补件要求。'
    if job.get('eligible') == 0:
        return '暂缓', '条件不满足', '如条件变化，在申请计划中更新资格判断。'
    if check.get('status') == 'closed':
        return '暂缓', '来源复核显示已关闭', '检查下一批公告或归档此岗位。'
    days, hint = job.get('days'), job.get('review_days')
    if days is not None and days < 0:
        return '暂缓', '已过截止节点', '核对新一轮日期后再更新计划。'
    if track == 'lead':
        return '联系导师', '导师线索', '查看课题组招生页，核实博士名额与资助，再决定是否联系。'
    if hint is not None and hint <= 14 and (days is None or hint < days):
        return '核对条件', f"{job['review_md']} 仅有月日", '打开原公告核对招生年度和完整截止日期，在计划中补录。'
    kind = job.get('due_kind')
    urgent = days is not None and days <= 3
    why = (kind + ('节点在今天' if days == 0 else f'节点还剩 {days} 天')) if urgent else ''
    category = '立即处理' if urgent else '核对条件'
    if check.get('status') == 'uncertain':
        return category, why or '核对受理状态', '从院系官网确认本批次仍在受理，并核对申请入口。'
    if days is None and (check.get('status') != 'open' or check.get('deadline') != 'rolling'
                         or job.get('milestones') is not None):
        return category, '核对申请窗口', '查看官方公告的受理批次与截止时间，补录有效日期。'
    if kind in ('推荐信', '奖学金', '导师'):
        return category, why or kind + '节点', {
            '推荐信': '检查推荐信是否送达，核对推荐人上传截止时间。',
            '奖学金': '核对资助资格、单独申请入口和奖学金所需材料。',
            '导师': '确认是否需要导师同意，核对联系时间与材料要求。'}[kind]
    if job.get('eligible') is None:
        if urgent and kind == '申请':
            return category, why, '先确认申请入口仍开放，再核对语言要求及全部材料的送达时间。'
        return category, why or '核对申请资格', '对照官网检查学历、语言和国际生条件，在计划中记录是否满足。'
    category = '立即处理' if urgent else '优先准备'
    if ready:
        return category, why or '材料已齐', '在官方入口确认本轮仍开放，逐项检查附件和推荐信。'
    checklist = job.get('materials_summary') or {}
    if checklist.get('total'):
        remaining = checklist['total'] - checklist['done']
        return category, why or '已满足申请条件', f'打开材料清单，继续准备剩余的 {remaining} 项材料。'
    return category, why or '已满足申请条件', '对照项目材料清单，整理简历、研究陈述和推荐信。'


def describe(job, model, row, day, blind=False):
    ready = row.get('ready')
    checklist = job.get('materials_summary') or {}
    if checklist.get('total'):
        ready = int(checklist['done'] == checklist['total'])
    group, reason, step = _task(job, ready)
    # Explicit reminders can bring a follow-up forward. They cannot reopen a
    # blocked application or supersede a known deadline today.
    next_on = (job.get('contact_summary') or {}).get('next_on')
    reminders = [(r['day'], r['title']) for r in job.get('reminders', []) if not r['done']]
    if next_on:
        reminders.append((next_on, '查看最近的导师沟通记录，决定是否跟进。'))
    attention = None
    if reminders and group != '暂缓':
        first, task = min(reminders, key=lambda pair: pair[0])
        if first <= day:
            attention = first
            if group != '立即处理':
                reason, step = ('今天提醒' if first == day else first + ' 提醒'), task
        elif group in ('已投跟进', '联系导师') and next_on and job['application'] != '面试中':
            reason, step = '下次联系 ' + next_on, '按约定日期跟进导师，之前可整理沟通记录。'
    deferred = row.get('resume_on') if (row.get('resume_on') or '') > day else None
    done = row.get('done_on') == day
    active = not (done or deferred or group == '暂缓')
    follow = job['application'] in FOLLOW
    evaluation = (dict(score=None, factors=[], coverage=0) if group == '暂缓' or follow
                  else _score(job, model, ready, blind))
    return dict(group=group, reason=reason, step=step, active=active, started=bool(active and row.get('started')),
                pinned=row.get('pinned', 0), done=done, resume_on=deferred, ready=ready,
                attention=attention, **evaluation)


def order(job):
    g = job['guide']
    days = job.get('days')
    hint = job.get('review_days')
    # Only complete dates can make a task urgent. Month/day hints are checks only.
    soon = days is not None and 0 <= days <= 14
    review = hint is not None and 0 <= hint <= 14
    tie = ()
    if g.get('attention') and not (g['group'] == '立即处理' and days == 0):
        bucket, tie = 0, (0, 1, g['attention'])
    elif g['group'] == '已投跟进':
        bucket = 2 if job['application'] == '面试中' else 5
    elif g['group'] == '联系导师':
        bucket = 4
    elif soon or review:
        gap = min(days if soon else 99, hint if review else 99)
        bucket = 0 if gap <= 3 else 1
        if bucket == 0:
            # Compare days first. A date alone does not imply midnight.
            clock = job.get('deadline_clock') or {}
            tie = (gap, 2 if not soon or days > gap else 0, clock.get('beijing') or '9999')
    else:
        bucket = 3
    return (not g['active'], not g['started'], -g['pinned'], bucket,
            tie, -(g['score'] if g['score'] is not None else -1),
            -g['coverage'], -job['favorite'], job['id'])


def attach(db, config, jobs, day):
    scope = [j for j in jobs if in_scope(j)]
    if not scope:
        return
    rows = {r['job_id']: dict(r) for r in db.execute('SELECT * FROM daily_actions')}
    report = preference.analyze(db, config, jobs, diagnostics=False)
    models = learning.rank_tags(scope, report['rows'], report['explicit'])
    for job in scope:
        job['guide'] = describe(job, models[str(job['id'])], rows.get(job['id'], {}), day, config['blind'])
    for rank, job in enumerate(sorted(scope, key=order), 1):
        job['guide']['rank'] = rank


def after_edit(db, jobs, previous):
    """Finish a started application task on submission, without synthesizing a vote."""
    for job in jobs:
        if (previous.get(job['id']) in ('未申请', '准备申请') and job['application'] in FOLLOW):
            db.execute("""UPDATE daily_actions SET started=0, pinned=0, resume_on=NULL,
                          done_on=CASE WHEN started THEN ? ELSE done_on END WHERE job_id=?""",
                       (today().isoformat(), job['id']))
        elif not in_scope(job) or _task(job, None)[0] == '暂缓':
            db.execute('UPDATE daily_actions SET started=0, pinned=0 WHERE job_id=?', (job['id'],))


def change(db, job, action, resume_on=None):
    if not in_scope(job):
        raise ValueError('该岗位已离开申请队列，请刷新页面')
    if action in ('ready', 'missing', 'clear') and (job.get('materials_summary') or {}).get('total'):
        raise ValueError('该岗位已有材料清单，请在清单中更新各项进度')
    day = today()
    if action == 'defer' and (not resume_on or resume_on <= day):
        raise ValueError('请选择今天之后的恢复日期')
    blocked = _task(job, None)[0] == '暂缓'
    if blocked and action not in ('restore', 'unpin'):
        raise ValueError('此岗位已暂缓，请先检查申请计划或来源')
    if action == 'start':
        db.execute('UPDATE daily_actions SET started=0 WHERE started=1')
    db.execute('INSERT OR IGNORE INTO daily_actions(job_id) VALUES (?)', (job['id'],))
    updates = {
        'start': ('started=1,done_on=NULL,resume_on=NULL', ()),
        'done': ('started=0,done_on=?,resume_on=NULL', (day.isoformat(),)),
        'defer': ('started=0,done_on=NULL,resume_on=?', (resume_on.isoformat() if resume_on else None,)),
        'restore': ('started=0,done_on=NULL,resume_on=NULL', ()),
        'pin': ('pinned=(SELECT MAX(pinned)+1 FROM daily_actions)', ()),
        'unpin': ('pinned=0', ()),
        'ready': ('ready=1', ()), 'missing': ('ready=0', ()), 'clear': ('ready=NULL', ())
    }
    sql, values = updates[action]
    db.execute(f'UPDATE daily_actions SET {sql} WHERE job_id=?', (*values, job['id']))
