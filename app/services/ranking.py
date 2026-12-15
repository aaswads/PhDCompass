"""Use explicit dates only. Exclude blocked or expired positions from scoring."""
from datetime import datetime
from collections import defaultdict
import json

from . import comparisons
from .deadlines import annotate_dates
from .timezones import BEIJING


def suggested_track(job):
    # General admission routes can still have application dates and funding.
    # Only flag explicit lead-only wording. Never infer that a vacancy is open.
    status = job.get('source_status') or ''
    clues = ('导师线索', '没有具体岗位', '未核实公开带薪博士岗', '待核实开放岗位',
             '待发布具体博士招聘', '导师资格和名额待核', '仅供套磁')
    return 'lead' if any(s in status for s in clues) else 'open'


def annotate(job, weights, today):
    annotate_dates(job, today)
    job['priority'] = None
    days = job['days']
    urgency = None
    if days is not None:
        if days < 0:
            return
        # A complete deadline today scores 10. At thirty or more days urgency is 1.
        urgency = round(max(1, 10 - 0.3 * days), 2)
    values = (job.get('interest'), job.get('score'), urgency)
    if job.get('eligible') != 0 and all(v is not None or not w for v, w in zip(values, weights)):
        job['priority'] = round(sum(v * w for v, w in zip(values, weights) if w) / 100, 2)


def jobs_for(db, config, ids=None):
    from . import duplicates, recheck
    tags = defaultdict(list)
    for row in db.execute("""SELECT t.*,jt.job_id,jt.origin FROM tags t JOIN job_tags jt
                          ON t.id=jt.tag_id WHERE jt.origin!='blocked' ORDER BY t.id"""):
        info = dict(row)
        tags[info.pop('job_id')].append(info)
    today = datetime.now(BEIJING).date()
    result = []
    sql = 'SELECT * FROM jobs'
    if ids is not None:
        sql += ' WHERE id IN (' + ','.join('?' for _ in ids) + ')'
    for row in db.execute(sql, ids or ()):
        obj = dict(row)
        obj['milestones'] = json.loads(obj['milestones']) if obj.get('milestones') else None
        job = {**json.loads(obj.pop('data')), **obj}
        job['tags'] = tags[job['id']]
        job['reasons'] = json.loads(job['reasons'])
        job['suggested_track'] = suggested_track(job)
        job['effective_track'] = job['suggested_track'] if job.get('track', 'auto') == 'auto' else job['track']
        result.append(job)
    duplicates.attach(db, result)
    recheck.attach(db, result)
    for job in result:
        annotate(job, config['priority'], today)
        if (job['effective_track'] != 'open' or job.get('duplicate_of')
                or (job.get('recheck') or {}).get('status') == 'closed'):
            job['priority'] = None
    comparisons.annotate(db, result)
    return result


def progress(db, config):
    rid = config['round_id']
    decided = db.execute("""SELECT COUNT(DISTINCT job_id) FROM events
        WHERE round_id=? AND undone=0 AND kind IN ('reject','keep','favorite','skip')""", (rid,)).fetchone()[0]
    viewed = db.execute("SELECT COUNT(DISTINCT job_id) FROM events WHERE kind='expose'").fetchone()[0]
    latest = db.execute("""SELECT job_id FROM events WHERE kind='expose' AND round_id=?
                        ORDER BY id DESC LIMIT 1""", (rid,)).fetchone()
    skipped = [r[0] for r in db.execute("""SELECT DISTINCT job_id FROM events JOIN jobs ON jobs.id=job_id
                 WHERE round_id=? AND kind='skip' AND undone=0 AND skipped>0 AND state='pending'""", (rid,))]
    pairs = [list(r) for r in db.execute("""SELECT job_id,other_id FROM events WHERE kind='compare'
             AND job_id<other_id AND undone=0 AND round_id=? ORDER BY id""", (rid,))]
    undo = db.execute("""SELECT kind FROM events WHERE undone=0 AND kind IN
        ('reject','keep','favorite','unfavorite','skip','restore','compare') ORDER BY id DESC LIMIT 1""").fetchone()
    return dict(decided=decided, viewed=viewed, skipped=skipped, current=latest[0] if latest else None,
                pairs=pairs, rated_pairs=comparisons.rated_pairs(db), undo=undo[0] if undo else None)
