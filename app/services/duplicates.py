"""Suggest pairs locally. Only an explicit user choice changes queue membership."""
from collections import defaultdict
from hashlib import sha256
import json
import re

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app import database as store
from .duplicates_schema import MIGRATION
from .pool_import import _Identity


router = APIRouter(prefix="/api/duplicates")


def _submitted(application):
    # Protect custom application statuses as well as submitted/interview/outcome stages.
    return application not in ("", "未申请", "准备申请", "待核实", "放弃申请")


def _active(db):
    rows = db.execute("""
        SELECT d.*, j.id AS copy_id, j.application AS copy_application, a.started, a.pinned
        FROM duplicate_decisions d
        LEFT JOIN jobs j ON j.id = CASE d.primary_id
            WHEN d.left_id THEN d.right_id WHEN d.right_id THEN d.left_id END
        LEFT JOIN daily_actions a ON a.job_id = j.id
        WHERE d.undone_at IS NULL ORDER BY d.id DESC
    """)
    decisions = []
    for row in rows:
        record = {k: row[k] for k in ("id", "left_id", "right_id", "primary_id", "created_at", "copy_id")}
        record["protected"] = bool(row["copy_id"] and (
            _submitted(row["copy_application"]) or row["started"] or row["pinned"]))
        decisions.append(record)
    return decisions


def attach(db, jobs):
    """Works with partial job lists too. A subsequently submitted copy must resurface."""
    copies = {d["copy_id"]: d["primary_id"] for d in _active(db) if d["copy_id"] and not d["protected"]}
    for job in jobs:
        job["duplicate_of"] = copies.get(job["id"])
    return jobs


def _blocked(main, copy, primaries):
    if copy["id"] in primaries:
        return "已有副本的主记录不能再作为副本"
    if _submitted(copy["application"]):
        return "保留已有申请记录的岗位"
    if copy["started"]:
        return "请先在首页完成当前任务或切换岗位"
    if copy["pinned"]:
        return "请先在首页取消该岗位的置顶"
    if main["state"] == "archived" and copy["state"] == "shortlist":
        return "保留已入选的岗位"
    if _submitted(main["application"]):
        return ""
    if copy["application"] == "准备申请" and main["application"] != "准备申请":
        return "保留已开始准备申请的岗位"
    if copy["favorite"] and not main["favorite"]:
        return "保留已标记心动的岗位"
    if copy["state"] == "shortlist" and main["state"] == "pending":
        return "保留已入选的岗位"
    return ""


def _project_link(a, b):
    # Shared admissions pages often have long paths too. Look for an actual
    # reference or descriptive words from one title in the final path segment.
    _, path, query = a.url
    slug = path.split("/")[-1]
    if re.search(r"(?<!\d)\d{3,}(?!\d)", slug) or any(
            k in ("id", "jobid", "project", "vacancy") and value for k, value in query):
        return True
    words = set(re.findall(r"[a-z]{4,}", slug)) - {
        "applications", "doctoral", "funded", "open", "positions", "projects", "research", "studentships"}
    return any(sum(word in title for word in words) >= 2 for title in (a.title, b.title))


def _evidence(a, b):
    if not a.title or not b.title or a.conflicting_codes(b):
        return []
    school = bool(a.schools & b.schools)
    detail = a.same_detail(b)
    advisor = bool(a.advisor and a.advisor == b.advisor)
    codes = a.shared_codes(b)
    topic = a.title == b.title or a.alternate_title(b)
    if not ((school or detail or advisor) and (codes or topic) or detail and advisor and _project_link(a, b)):
        if school and not (a.url and a.url == b.url) and not detail and a.similar_title(b):
            return ["同校课题标题相近"]
        return []
    reasons = []
    if codes:
        reasons.append("项目编号一致 " + "、".join(sorted(codes)).upper())
    if detail:
        reasons.append("同一详情链接" if a.url == b.url else "不同域名下详情路径相同")
    if topic:
        reasons.append("岗位名称一致" if a.title == b.title else "标题中有相同课题名")
    if advisor:
        reasons.append("导师一致")
    if school:
        reasons.append("学校一致")
    return reasons


def _candidates(jobs, decisions):
    copies = {d["copy_id"]: d["primary_id"] for d in decisions if d["copy_id"]}
    primaries = set(copies.values())
    # Respect "different" even when a member of that pair later acquires a primary.
    different = {tuple(sorted(copies.get(i, i) for i in (d["left_id"], d["right_id"])))
                 for d in decisions if not d["primary_id"]}
    identities, index = {}, defaultdict(set)
    for job_id, job in jobs.items():
        if job_id in copies:
            continue
        identity = identities[job_id] = _Identity.of(job)
        keys = [("school", s) for s in identity.schools]
        if identity.advisor:
            keys.append(("advisor", identity.advisor))
        if identity.url:
            keys.append(("path", identity.url[1:]))
        previous = set()
        for key in keys:
            previous.update(index[key])
            index[key].add(job_id)
        for old_id in sorted(previous):
            old = jobs[old_id]
            if (old_id, job_id) in different or old["state"] == job["state"] == "archived":
                continue
            if not (signals := _evidence(identities[old_id], identity)):
                continue
            blocked = {old_id: _blocked(old, job, primaries), job_id: _blocked(job, old, primaries)}
            signature = sha256(store.dump([old, job, blocked]).encode()).hexdigest()
            yield dict(left_id=old_id, right_id=job_id, reasons=signals, blocked=blocked, signature=signature)


def _jobs(db, pair=()):
    keys = ("school", "title", "url", "advisor", "external_id", "deadline_text", "source", "search_batch")
    jobs = {}
    sql = """SELECT j.id, data, state, favorite, application, note, plan, interest, updated_at,
                    a.started, a.pinned
             FROM jobs j LEFT JOIN daily_actions a ON a.job_id = j.id"""
    if pair:
        sql += " WHERE j.id IN (?, ?)"
    for row in db.execute(sql + " ORDER BY j.id", pair):
        job = dict(row)
        data = json.loads(job.pop("data"))
        job.update({k: data.get(k) for k in keys})
        jobs[job["id"]] = job
    return jobs


@router.get("")
def overview():
    with store.session() as db:
        jobs, decisions = _jobs(db), _active(db)
    pairs = sorted(_candidates(jobs, decisions), key=lambda pair: -len(pair["reasons"]))
    ids = {p[k] for p in pairs + decisions for k in ("left_id", "right_id")}
    return dict(pairs=pairs, decisions=decisions, jobs=[jobs[i] for i in sorted(ids)])


class Decision(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    left_id: int = Field(ge=1, le=2**63 - 1)
    right_id: int = Field(ge=1, le=2**63 - 1)
    primary_id: int | None
    signature: str


@router.post("/decide")
def decide(choice: Decision):
    left, right, primary = choice.left_id, choice.right_id, choice.primary_id
    if primary is not None and primary not in (left, right):
        raise ValueError("主记录必须是这两个岗位之一")
    with store.session(True) as db:
        selected = _jobs(db, (left, right))
        pair = next(_candidates(selected, _active(db)), None)
        if not pair or pair["left_id"] != left or pair["signature"] != choice.signature:
            raise ValueError("岗位信息或查重决定已更新，请刷新后重新比较")
        if primary is not None and (reason := pair["blocked"][primary]):
            raise ValueError(reason)
        row = db.execute("""INSERT INTO duplicate_decisions(left_id,right_id,primary_id,created_at)
                            VALUES (?,?,?,?)""", (left, right, primary, store.now()))
        return {"id": row.lastrowid}


class Undo(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: int = Field(ge=1, le=2**63 - 1)


@router.post("/undo")
def undo(choice: Undo):
    with store.session(True) as db:
        row = db.execute("UPDATE duplicate_decisions SET undone_at=? WHERE id=? AND undone_at IS NULL",
                         (store.now(), choice.id))
        if row.rowcount != 1:
            raise ValueError("查重决定不存在或已经撤回，请刷新页面")
        return {"id": choice.id}
