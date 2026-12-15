"""Explain pending-job recommendations and replay a chronological screening split."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
import json
import math

from . import preference


PRIOR = 10
MIN_TRAIN = 20
MIN_TEST = 10
MIN_CLASS = 3
DECISIONS = {"keep", "favorite", "reject"}


def _index(rows):
    return {(row["dimension"], row["name"]): row for row in rows
            if row["dimension"] in preference.RESEARCH
            and row["samples"] >= preference.MIN_KEYWORD_SAMPLES and row["score"] is not None}


def _keys(tags):
    return {(t["dimension"], t["name"]) for t in tags
            if t.get("dimension") and t.get("name") and t.get("origin") != "blocked"}


def _rank(tags, lookup, interests, avoid):
    keys = _keys(tags)
    matched = sorted({name for _, name in keys if name.casefold() in interests})
    avoided = sorted({name for _, name in keys if name.casefold() in avoid})
    groups = defaultdict(list)
    for key in sorted(keys):
        if key in lookup:
            groups[key[0]].append(lookup[key])

    # Average inside each dimension first, so a long list of correlated topic tags
    # cannot swamp a single method. Ten neutral observations shrink sparse scores.
    factors = []
    for dimension, rows in groups.items():
        for row in rows:
            n = row["samples"]
            contribution = row["score"] * n / (n + PRIOR) / len(rows) / len(groups)
            factors.append(dict(dimension=dimension, name=row["name"], samples=n,
                                contribution=round(contribution, 6)))
    factors.sort(key=lambda f: -abs(f["contribution"]))
    return {
        "explicit": int(bool(matched)) - int(bool(avoided)),
        "matched": matched, "avoided": avoided,
        "score": round(sum(f["contribution"] for f in factors), 6) if factors else None,
        "factors": factors,
    }


def _twice_credit(positives, negatives):
    """Keep integer credits until pooling. Correct pairs earn two, ties one."""
    ordered = sorted(negatives)
    return sum(bisect_left(ordered, s) + bisect_right(ordered, s) for s in positives)


def _scores(personal_credit, ai_credit, pairs):
    personal = personal_credit / (2 * pairs)
    ai = ai_credit / (2 * pairs)
    return dict(ready=True, personal_auc=round(personal, 6),
                ai_auc=round(ai, 6), delta=round(personal - ai, 6))


def _timeline(db):
    # IDs are appended in transaction order. Do not split an atomic bulk action.
    events = list(db.execute("""
        SELECT id, job_id, kind, group_id, batch_id, tags, reasons,
               json_extract(before,'$.state') AS prior_state,
               json_type(after,'$.ai_score') AS ai_type,
               json_extract(after,'$.ai_score') AS ai_score
          FROM events WHERE undone=0 AND kind!='undo' ORDER BY id"""))
    first = {}
    for event in events:
        if event["kind"] in DECISIONS and event["prior_state"] == "pending":
            first.setdefault(event["job_id"], event)
    return events, list(first.values())


def _boundary(votes, tenths):
    boundary = len(votes) * tenths // 10
    if boundary:
        group = votes[boundary - 1]["group_id"]
        while group and boundary < len(votes) and votes[boundary]["group_id"] == group:
            boundary += 1
    return boundary


def _snapshots(events, cutoff):
    tags = {}
    for event in events:
        if event["id"] > cutoff:
            break
        tags[event["job_id"]] = json.loads(event["tags"] or "[]")
    return tags


def _train(db, cutoff, snapshots, weights):
    # Both evidence and group membership must be available by the cutoff.
    # No current tags, current AI scores or later comparisons enter the fit.
    decisions, _, pairs, _ = preference._history(db, until_id=cutoff)
    groups, by_job = defaultdict(list), defaultdict(list)
    for job_id, tags in snapshots.items():
        for key in _keys(tags):
            if key[0] in preference.RESEARCH:
                groups[key].append({"id": job_id})
    for idx, pair in enumerate(pairs):
        by_job[pair.first].append(idx)
        by_job[pair.second].append(idx)
    return _index(preference._group(key, jobs, decisions, weights, pairs, by_job)
                  for key, jobs in groups.items())


def _ai(event, job):
    # A recorded null is an observation, not permission to fill in a later score.
    proxy = event["ai_type"] is None
    if proxy:
        batch, old = job.get("batch_id"), event["batch_id"]
        if batch is None or old is None or batch > old:
            return None, False
        score = job.get("score")
    else:
        score = event["ai_score"]
        if event["ai_type"] not in ("integer", "real"):
            return None, False
    if type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 10:
        return None, False
    return score, proxy


def _relevant(event):
    d = preference.Decision()
    d.screen(event)
    return any(d.direct(dim) for dim in preference.RESEARCH)


def _window(db, jobs_by_id, weights, events, train, late):
    cutoff = train[-1]["id"] if train else 0
    snapshots = _snapshots(events, cutoff)
    lookup = _train(db, cutoff, snapshots, weights)
    seen = practical = missing = unscored = proxies = 0
    positives, negatives = [], []
    for event in late:
        job_id = event["job_id"]
        if job_id in snapshots:
            seen += 1
            continue
        if not _relevant(event):
            practical += 1
            continue
        # Explicit preferences have no historical versions and are not backfilled.
        personal = _rank(json.loads(event["tags"] or "[]"), lookup, set(), set())["score"]
        ai, proxy = _ai(event, jobs_by_id.get(job_id, {}))
        missing += ai is None
        unscored += personal is None
        if personal is None or ai is None:
            continue
        proxies += proxy
        (negatives if event["kind"] == "reject" else positives).append((personal, ai))

    paired = len(positives) + len(negatives)
    result = dict(ready=False, train=len(train), test=len(late) - seen, paired=paired,
                  positive=len(positives), negative=len(negatives),
                  missing_ai=missing, unscored=unscored, proxy_ai=proxies,
                  excluded_seen=seen, excluded_practical=practical,
                  pairs=len(positives) * len(negatives),
                  personal_auc=None, ai_auc=None, delta=None)
    credits = (0, 0)
    train_labels = {v["kind"] != "reject" for v in train if _relevant(v)}
    if len(train) < MIN_TRAIN:
        message = f"训练样本不足，至少需要 {MIN_TRAIN} 个初筛岗位。"
    elif len(train_labels) < 2:
        message = "训练样本需同时包含保留与拒绝。"
    elif paired < MIN_TEST or min(len(positives), len(negatives)) < MIN_CLASS:
        message = f"共同样本不足，至少需要 {MIN_TEST} 个，其中保留与拒绝各至少 {MIN_CLASS} 个。"
    else:
        credits = tuple(_twice_credit([s[i] for s in positives], [s[i] for s in negatives]) for i in (0, 1))
        result.update(_scores(*credits, result["pairs"]))
        message = "这是一次历史回测。浏览顺序和标签覆盖会影响结果，不能据此推断未来效果。"
    return {**result, "message": message}, credits


def _rolling(db, jobs, weights, events, votes):
    """Train on each prefix. No score from one fit is compared with another fit."""
    cuts = [_boundary(votes, t) for t in (4, 6, 8, 10)]
    blocks = []
    personal_credit = ai_credit = 0
    for index, (start, stop) in enumerate(zip(cuts, cuts[1:]), 1):
        block, credits = _window(db, jobs, weights, events, votes[:start], votes[start:stop])
        blocks.append(dict(index=index, **block))
        if block["ready"]:
            personal_credit += credits[0]
            ai_credit += credits[1]
    valid = [block for block in blocks if block["ready"]]
    totals = {key: sum(b[key] for b in valid)
              for key in ("paired", "positive", "negative", "pairs", "proxy_ai")}
    result = dict(ready=False, method="40/20/20/20", blocks=blocks, usable_blocks=len(valid),
                  personal_auc=None, ai_auc=None, delta=None, **totals)
    if len(valid) >= 2:
        result.update(_scores(personal_credit, ai_credit, totals["pairs"]))
        message = "仅汇总达标时间段内的正负配对，不跨段比较。历史差异不能推断未来效果。"
    else:
        message = "至少两个时间段达到样本门槛才汇总，当前数据不足。"
    return {**result, "message": message}


def _validate(db, jobs, weights):
    events, votes = _timeline(db)
    boundary = _boundary(votes, 7)
    jobs_by_id = {job["id"]: job for job in jobs}
    result, _ = _window(db, jobs_by_id, weights, events, votes[:boundary], votes[boundary:])
    result["notes"] = [
        "按日志顺序以约 70% 初筛记录训练，后段只用此前未见的岗位。排除撤销和仅因实际条件或自定义原因拒绝的样本。",
        "使用当时的标签快照和当前行为权重。未将当前手动偏好或后续比较回填历史。无有效标签或缺 AI 分的岗位不参与对照，两项可能重叠。",
        "只比较两种排序都能打分的相同岗位。AUC 衡量保留项排在拒绝项前的比例，同分计半。",
    ]
    if result["proxy_ai"]:
        result["notes"].append(f"对照中 {result['proxy_ai']} 个旧记录没有 AI 快照，使用未晚于评价批次的库内分数近似。")
    result["rolling"] = _rolling(db, jobs_by_id, weights, events, votes)
    return result


def rank_tags(jobs, rows, explicit):
    """Reuse the same smoothed signals for screening and the application queue."""
    lookup = _index(rows)
    interests = {term.casefold() for term in preference._terms(explicit.get("interests", ""))}
    avoid = {term.casefold() for term in preference._terms(explicit.get("avoid", ""))}
    return {str(j["id"]): _rank(j.get("tags", []), lookup, interests, avoid) for j in jobs}


def analyze(db, jobs, rows, weights, explicit):
    """Rank pending jobs from the current profile and validate a separate historical fit."""
    ranking = rank_tags((j for j in jobs if j["state"] == "pending"), rows, explicit)
    return {"ranking": ranking, "validation": _validate(db, jobs, weights)}
