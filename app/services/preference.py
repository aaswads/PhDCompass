"""Local, auditable preference summaries. Source status is never a vote."""

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations
from statistics import median

from app.database import now


TOPIC, METHOD, CONTEXT, CAREER = "研究方向", "研究方法", "应用场景", "职业发展"
RESEARCH = {TOPIC, METHOD, CONTEXT, CAREER}
SOURCE = "数据来源"
REASONS = {
    "研究方向不感兴趣": {TOPIC, CONTEXT},
    "研究内容缺乏工程属性": {TOPIC, CAREER},
    "研究方法不符合偏好": {METHOD},
    "职业发展方向不匹配": {CAREER},
    "学校排名不符合要求": {"学校", "排名"},
    "国家或地区不合适": {"国家及地区"},
    "资助条件不满足": {"资助类型"},
}
WEIGHTS = {"keep": 1, "favorite": 3, "reject": -2, "win": 2, "skip": 0}
MIN_SAMPLE = 3
MIN_KEYWORD_SAMPLES = 5


SUBMITTED = {"已申请", "等待回复", "面试中", "已录取", "已收到拒信"}


@dataclass
class Decision:
    """One screening judgement and a separate, optional comparison correction."""

    kind: str = ""
    reasons: tuple = ()
    correction: tuple = ()
    exposed: bool = False

    def screen(self, event):
        self.exposed = True
        kind = event["kind"]
        if kind == "expose":
            return
        if kind == "restore":
            kind = "keep" if json.loads(event["after"])["state"] == "shortlist" else ""
        self.kind = "keep" if kind == "unfavorite" else kind
        self.reasons = _reasons(event) if kind == "reject" else ()
        self.correction = ()

    @property
    def evaluated(self):
        return self.kind in ("keep", "favorite", "reject")

    def direct(self, dimension):
        if self.kind != "reject":
            return self.kind if self.evaluated else ""
        if dimension == SOURCE or (not self.reasons and dimension in RESEARCH):
            return "reject"
        return "reject" if _applies(self.reasons, dimension) else ""

    def signal(self, dimension):
        # An explicit comparison reason changes only the named dimension.
        return "reject" if _applies(self.correction, dimension) else self.direct(dimension)


def _reasons(event):
    return tuple(dict.fromkeys(json.loads(event["reasons"] or "[]")))


def _applies(reasons, dimension):
    return any(dimension in REASONS.get(reason, ()) for reason in reasons)


@dataclass(frozen=True)
class Pair:
    first: int  # Winner when the vote is decisive
    second: int
    outcome: str
    reasons: tuple
    round_id: int


def _history(db, until_id=None):
    overall = defaultdict(Decision)
    rounds = defaultdict(lambda: defaultdict(Decision))
    pairs = {}
    applications = Counter()
    for event in db.execute("""
            SELECT job_id, other_id, group_id, round_id, kind, reasons,
                   CASE WHEN kind IN ('compare', 'restore') THEN after END AS after
            FROM events WHERE undone=0 AND (? IS NULL OR id<=?) AND kind IN (
              'expose','keep','favorite','unfavorite','reject','restore','skip','compare','application'
            ) ORDER BY id""", (until_id, until_id)):
        job, rid = event["job_id"], event["round_id"]
        if event["kind"] == "application":
            applications[rid] += 1
        elif event["kind"] == "compare":
            # The log has two mirrored job records per pair. Count the group once.
            other = event["other_id"]
            outcome = json.loads(event["after"])["result"]
            if outcome == "lose":
                job, other, outcome = other, job, "win"
            reasons = _reasons(event)
            pairs[event["group_id"]] = Pair(job, other, outcome, reasons, rid)
            if outcome == "neither" and reasons:
                overall[event["job_id"]].correction = reasons
        else:
            overall[job].screen(event)
            rounds[rid][job].screen(event)
    return overall, rounds, list(pairs.values()), applications


def _comparison(pairs, members=None):
    """Count all sessions. For scoring, use only distinct cross-tag matchups."""
    counts = Counter()
    compared, winners, cross = set(), set(), {}
    for pair in pairs:
        a, b = pair.first, pair.second
        counts[pair.outcome] += 1
        if members is None or a in members:
            compared.add(a)
            if pair.outcome == "win":
                winners.add(a)
        if members is None or b in members:
            compared.add(b)
        if pair.outcome == "neither" and not pair.reasons:
            counts["unexplained"] += 1
        if pair.outcome == "win" and members is not None and ((a in members) != (b in members)):
            cross[min(a,b), max(a,b)] = a
    stats = dict(pairs=len(pairs), decisive=counts["win"], ties=counts["tie"],
                 neither=counts["neither"], passes=counts["pass"],
                 unexplained_neither=counts["unexplained"],
                 compared_jobs=len(compared), winning_jobs=len(winners))
    if members is not None:
        wins = [winner for winner in cross.values() if winner in members]
        stats.update(cross_wins=len(wins), cross_decisive=len(cross), cross_winners=len(set(wins)))
    return stats


def _applications(jobs, changes):
    statuses = Counter(j.get("application") or "待核实" for j in jobs)
    submitted = [j for j in jobs if j.get("application") in SUBMITTED]
    return dict(statuses=dict(statuses), changes=sum(changes.values()), submitted=len(submitted),
                active_submitted=sum(j.get("state") != "archived" for j in submitted))


def _rank(value):
    text = re.sub(r"(?i)^QS\s*(?:20\d\d)?\s*[:：]?\s*", "", str(value or ""))
    if re.search(r"待(?:核|查|审|复核|确认|定|公布|补)|未确认|未知|不详|^(?:TBD|TBC|unknown)$", text, re.I):
        return ""
    match = re.fullmatch(r"[#=第]?\s*(\d{1,4})\s*名?(?:（并列）)?", text.strip())
    if match and (rank := int(match[1])) > 0:
        for end, name in [(50, "QS 前 50"), (100, "QS 51–100"), (150, "QS 101–150"),
                          (300, "QS 151–300"), (9999, "QS 301 及以后")]:
            if rank <= end:
                return name
    return text.strip()


def _funding(text):
    if not text:
        return ""
    for pattern, label in [
        ("竞争|竞奖|competitive", "竞争性资助"),
        ("需自费|自筹经费|self-funded", "自筹经费"),
        ("不保证|不提供|无全奖|非全奖|未见|不含|无资助|not funded|not fully|unfunded", "其他资助说明"),
        ("待(?:核|查|审|复核|确认|定|公布|补|落实|院系确认)|未明确|未确认|不明|不确定|未知|不详|^(?:TBD|TBC|unknown)$", ""),
        ("岗位制|雇佣|受雇|带薪岗位|employment", "岗位制"),
        ("全额奖学金|全奖|fully funded", "全奖"),
        ("助研|助教|assistantship", "助研或助教"),
        ("奖学金|scholarship", "奖学金"),
    ]:
        if re.search(pattern, text, re.I):
            return label
    return "其他资助说明"


def _dimensions(job):
    # Apply corrected tags even when the original impression used inferred tags.
    # Historical snapshots remain intact in the event export.
    keys = {(tag["dimension"], tag["name"]) for tag in job.get("tags", [])}
    keys.update({
        ("学校", job.get("school")), ("排名", _rank(job.get("qs"))),
        ("国家及地区", job.get("country")), ("资助类型", _funding(job.get("funding"))),
        (SOURCE, job.get("source")),
    })
    return {key for key in keys if key[1]}


def _confidence(n):
    if n < MIN_SAMPLE:
        return "数据不足"
    if n < 10:
        return "初步"
    return "一般" if n < 30 else "较高"


def _counts(votes):
    evaluated = sum(v.evaluated for v in votes)
    kept = sum(v.kind in ("keep", "favorite") for v in votes)
    favorites = sum(v.kind == "favorite" for v in votes)
    return {
        "exposed": sum(v.exposed for v in votes), "evaluated": evaluated,
        "shortlisted": kept, "favorites": favorites,
        "rejected": sum(v.kind == "reject" for v in votes),
        "shortlist_rate": kept / evaluated if evaluated else None,
        "favorite_rate": favorites / evaluated if evaluated else None,
        "reasons": dict(Counter(r for v in votes for r in v.reasons).most_common()),
    }


def _group(key, jobs, history, weights, all_pairs, by_job):
    dimension, name = key
    ids = {job["id"] for job in jobs}
    seen = [(job, history[job["id"]]) for job in jobs if job["id"] in history]
    counts = _counts([vote for _, vote in seen])
    pairs = sorted({i for job_id in ids for i in by_job.get(job_id, ())})
    comp = _comparison([all_pairs[i] for i in pairs], ids)
    valid = Counter(v.signal(dimension) for _, v in seen)
    n = valid["keep"] + valid["favorite"] + valid["reject"]
    base = sum(weights[k] * valid[k] for k in ("keep", "favorite", "reject")) / n if n else None
    # A tournament only compares shortlisted jobs. Require multiple independently
    # supported winners and shrink the excess wins toward a balanced outcome.
    k = comp["cross_decisive"]
    bonus = 0
    if n >= MIN_KEYWORD_SAMPLES and k >= 5 and comp["cross_winners"] >= 3:
        bonus = weights["win"] * max(0, 2 * comp["cross_wins"] - k) / (k + 4)
    direct = [(j, v) for j, v in seen if v.direct(dimension)]
    high = [v for j, v in direct if j.get("score") is not None and j["score"] >= 8]
    low = [v for j, v in direct if j.get("score") is not None and j["score"] <= 6]
    return {
        "dimension": dimension, "name": name, "total": len(jobs), **counts,
        "samples": n, "score": round(base + bonus, 3) if n >= MIN_SAMPLE else None,
        "base_score": round(base, 3) if n >= MIN_SAMPLE else None,
        "comparison_bonus": round(bonus, 3), "comparison": comp, "wins": comp["winning_jobs"],
        "submitted": sum(j.get("application") in SUBMITTED for j in jobs),
        "confidence": _confidence(n),
        "positive_samples": valid["keep"] + valid["favorite"],
        "negative_samples": valid["reject"], "favorite_samples": valid["favorite"],
        "reasoned_negative_samples": sum(_applies(v.reasons + v.correction, dimension) for _, v in seen),
        "direct_samples": len(direct),
        "direct_rejections": sum(v.kind == "reject" for _, v in direct),
        "high": len(high), "high_rejected": sum(v.kind == "reject" for v in high),
        "low": len(low), "low_favorites": sum(v.kind == "favorite" for v in low),
    }


def _bias(rows):
    findings = []
    totals = [r["total"] for r in rows if r["dimension"] == TOPIC]
    middle = median(totals) if totals else 0
    for r in rows:
        if r["dimension"] not in RESEARCH or r["direct_samples"] < MIN_SAMPLE:
            continue
        label = f'{r["dimension"]}「{r["name"]}」'
        if r["high"] >= MIN_SAMPLE and 3 * r["high_rejected"] >= 2 * r["high"]:
            findings.append(f'{label}的高分岗位中，{r["high_rejected"]}/{r["high"]} 个被拒绝。')
        if r["low"] >= MIN_SAMPLE and 3 * r["low_favorites"] >= 2 * r["low"]:
            findings.append(f'{label}的低分岗位中，{r["low_favorites"]}/{r["low"]} 个被标记心动。')
        if r["dimension"] == TOPIC and r["total"] > middle and 3 * r["direct_rejections"] >= 2 * r["direct_samples"]:
            findings.append(f'{label}共 {r["total"]} 个，高于方向中位数 {middle:g}，'
                            f'有效初筛中有 {r["direct_rejections"]}/{r["direct_samples"]} 个负反馈。')
        if r["dimension"] == TOPIC and r["total"] < middle and 2 * r["favorites"] >= r["direct_samples"]:
            findings.append(f'{label}共 {r["total"]} 个，低于方向中位数 {middle:g}，'
                            f'有效初筛中有 {r["favorites"]}/{r["direct_samples"]} 个心动。')
    return findings


def _terms(text):
    return [part.strip() for part in re.split(r"[\n,，;；、]+", text) if part.strip()]


def _suggest(rows, explicit):
    interests = _terms(explicit["interests"])
    avoid = _terms(explicit["avoid"])
    overrides = {t.casefold() for t in interests + avoid}
    negative, evidence = [], []
    positive = defaultdict(list)
    for row in rows:
        dim, name, n = row["dimension"], row["name"], row["samples"]
        if dim not in RESEARCH or n < MIN_KEYWORD_SAMPLES or name.casefold() in overrides:
            continue
        # Relative wins are corroboration only. Never promote or demote a keyword
        # using just a handful of comparison results, or an unsupported score sign.
        if row["base_score"] > 0 and 3 * row["positive_samples"] >= 2 * n:
            positive[dim].append(name)
            action = "increase"
        elif (row["base_score"] < 0 and 3 * row["negative_samples"] >= 2 * n
              and row["reasoned_negative_samples"] >= 3):
            negative.append(name)
            action = "decrease"
        else:
            continue
        evidence.append({
            "action": action, "dimension": dim, "name": name, "samples": n,
            "positive": row["positive_samples"], "negative": row["negative_samples"],
            "confidence": row["confidence"], "cross_wins": row["comparison"]["cross_wins"],
            "cross_decisive": row["comparison"]["cross_decisive"],
        })
    return {
        "learned_interests": positive[TOPIC], "methods": positive[METHOD],
        "contexts": positive[CONTEXT], "career": positive[CAREER],
        "avoid": list(dict.fromkeys(avoid + negative)),
        "suggest_increase": list(dict.fromkeys(interests + [name for group in positive.values() for name in group])),
        "suggest_decrease": list(dict.fromkeys(avoid + negative)),
        "keyword_evidence": evidence,
    }


def _rounds(rounds, by_round, changes):
    result = []
    for rid in sorted(set(rounds) | set(by_round) | set(changes)):
        screen = _counts(rounds[rid].values())
        comp = _comparison(by_round[rid])
        result.append({"round_id": rid, **screen, "comparison": comp,
                       "wins": comp["winning_jobs"], "application_changes": changes[rid]})
    return result


def _combinations(jobs, history, suggestions, weights):
    """Find cross-dimension terms with support on the very same jobs."""
    from .actions import CATALOG

    priority = {s.casefold() for s in suggestions["suggest_increase"]}
    avoid = {s.casefold() for s in suggestions["suggest_decrease"]}
    counts = defaultdict(Counter)
    for job in jobs:
        vote = history.get(job["id"])
        if not vote or not vote.evaluated:
            continue
        # Pair only vocabulary from the built-in public research taxonomy.
        # Do not pass custom labels into new queries via co-occurrence.
        tags = {(t["dimension"], t["name"]) for t in job.get("tags", [])
                if t["dimension"] in RESEARCH and t["name"] in CATALOG.get(t["dimension"], {})
                and t["name"].casefold() not in avoid}
        for left, right in combinations(sorted(tags), 2):
            if left[0] == right[0]:
                continue
            key = (left[1], right[1])
            if not priority.intersection(s.casefold() for s in key):
                continue
            # A rejection about either label applies to this combination.
            # Unrelated constraints like funding do not count against it.
            signals = {vote.signal(left[0]), vote.signal(right[0])}
            if "reject" in signals:
                counts[key]["reject"] += 1
            elif vote.kind in ("keep", "favorite"):
                counts[key][vote.kind] += 1
    choices = []
    for terms, votes in counts.items():
        n = sum(votes.values())
        positive = votes["keep"] + votes["favorite"]
        if (n >= MIN_KEYWORD_SAMPLES and 3 * positive >= 2 * n
                and sum(weights[k] * v for k, v in votes.items()) > 0):
            choices.append(dict(terms=list(terms), samples=n, positive=positive,
                                favorites=votes["favorite"]))
    return sorted(choices, key=lambda c: (-c["positive"], -c["favorites"], c["samples"], c["terms"]))[:3]


def analyze(db, settings, jobs, *, diagnostics=True):
    """Return the same profile used by the UI and both preference exports."""
    history, rounds, pairs, changes = _history(db)
    weights = {**WEIGHTS, **settings.get("weights", {})}
    explicit = {"interests": "", "hard": "", "soft": "", "avoid": "",
                **settings.get("explicit", {})}
    groups, by_job, by_round = defaultdict(list), defaultdict(list), defaultdict(list)
    # A configured tag with no matching job is not evidence of disinterest.
    for row in db.execute("SELECT dimension, name FROM tags"):
        groups[tuple(row)] = []
    for job in jobs:
        for key in _dimensions(job):
            groups[key].append(job)
    for index, pair in enumerate(pairs):
        by_job[pair.first].append(index)
        by_job[pair.second].append(index)
        by_round[pair.round_id].append(pair)
    rows = [_group(key, members, history, weights, pairs, by_job) for key, members in groups.items()]
    rows.sort(key=lambda r: (-r["samples"], -r["evaluated"], -r["exposed"],
                             -r["total"], r["dimension"], r["name"]))
    screen = _counts(history.values())
    comp = _comparison(pairs)
    comp["reasons"] = dict(Counter(r for p in pairs if p.outcome == "neither"
                                    for r in p.reasons).most_common())
    samples = sum(any(v.signal(dim) for dim in RESEARCH) for v in history.values())
    profile = {
        "version": 3, "updated_at": now(), "total": len(jobs), **screen, "screening": screen,
        "min_keyword_samples": MIN_KEYWORD_SAMPLES,
        "weights": weights, "explicit": explicit, "strategy": settings.get("strategy", [70, 20, 10]),
        "samples": samples, "confidence": _confidence(samples), "rows": rows,
        "comparison": comp, "wins": comp["winning_jobs"], "applications": _applications(jobs, changes),
        "rounds": _rounds(rounds, by_round, changes),
        "search_instructions": [
            "优先满足 explicit.hard，注明尚未核实的条件。明确兴趣和软性偏好优先于自动推断。",
            "按 strategy 中核心、相邻、探索的百分比分配检索量，保留探索机会。",
            "增加 suggest_increase 相关岗位。减少 suggest_decrease 的检索占比，仍允许入选。",
            "优先尝试 combinations 中的跨维度组合，保留单项及探索机会，不把组合当作硬性条件。",
            "keyword_evidence 按标签分别统计。同一岗位可能有多个标签，不要相加。",
            "比较仅反映候选之间的相对取舍。无原因双弃、申请进度均不代表研究兴趣。"
        ],
        "bias": _bias(rows), **_suggest(rows, explicit),
    }
    profile["combinations"] = _combinations(jobs, history, profile, weights)
    if diagnostics:
        from . import learning, trends
        profile.update(learning.analyze(db, jobs, rows, weights, explicit))
        profile.update(trends.analyze(db, jobs, history, rounds, rows))
    return profile
