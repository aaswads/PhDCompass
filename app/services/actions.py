"""用户筛选、标签及比较。所有写入使用调用者的事务。"""

import json
import re
from pathlib import Path
from uuid import uuid4

from app.database import dump, now, settings


CATALOG = json.loads(
    (Path(__file__).resolve().parents[2] / "config/tags.json").read_text(encoding="utf-8")
)
PATTERNS = {
    name: re.compile(r"(?<![a-z])(?:" + rule + r")(?![a-z])", re.IGNORECASE)
    for dimension in CATALOG.values()
    for name, rule in dimension.items() if rule
}
UNDOABLE = ("keep", "reject", "favorite", "unfavorite", "restore", "skip", "compare")
STATE_FIELDS = ("state", "favorite", "reasons", "skipped", "touched", "elo", "comparisons")
SNAPSHOT_FIELDS = STATE_FIELDS + (
    "note", "plan", "interest", "application", "position", "eligible", "track", "milestones"
)


def _save_aliases(db, aliases):
    db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('_tag_aliases',?)",
               (dump(aliases),))


def _aliases(db):
    row = db.execute("SELECT value FROM settings WHERE key='_tag_aliases'").fetchone()
    return json.loads(row[0]) if row else None


def seed(db):
    """只在首次启动初始化。规则通过 ID 关联，改名、合并或删除不会使原标签复活。"""
    if _aliases(db) is not None:
        return
    aliases = {}
    for dimension, labels in CATALOG.items():
        for name in labels:
            db.execute("INSERT OR IGNORE INTO tags(dimension,name) VALUES(?,?)",
                       (dimension, name))
            aliases[name.casefold()] = db.execute(
                "SELECT id FROM tags WHERE dimension=? AND name=?", (dimension, name)
            ).fetchone()[0]
    _save_aliases(db, aliases)


def _suggestions(data):
    text = " ".join(str(data.get(key) or "") for key in
                    ("title", "description", "direction", "topics", "methods"))
    funding = str(data.get("funding") or "")
    for name, pattern in PATTERNS.items():
        if name in CATALOG["岗位属性"]:
            if re.search("待(?:核|查|审|复核|确认|定|公布|补|落实|院系确认)|不保证|竞争|不含|未明确|无全奖|无资助|不提供|非全奖|自费|"
                         "不确定|未确认|另获|仅覆盖|需另|另申|自筹|未承诺|无全额|未保证|"
                         "not funded|not fully|unfunded|competitive", funding, re.I):
                continue
            target = funding
        else:
            target = text
        if pattern.search(target):
            yield name
    # 模糊区间、联合办学的多个名次不做推断。
    rank = re.fullmatch(r"[=#第]?\s*(\d{1,4})名?", str(data.get("qs") or "").strip())
    if rank and 1 <= int(rank[1]) <= 150:
        yield "QS Top 150"


def auto_tag(db, job_id, data):
    """只替换自动标签，保留用户明确添加和排除的关系。"""
    aliases = _aliases(db)
    if aliases is None:
        seed(db)
        aliases = _aliases(db)
    inferred = {aliases.get(label.casefold()) for label in _suggestions(data)}
    supplied = data.get("tags") or []
    if not isinstance(supplied, list):
        supplied = re.split(r"[,，、;；|\n]", str(supplied))
    changed = False
    for label in supplied:
        name = str(label).strip()
        if not 0 < len(name) <= 100:
            continue  # 长文本保留在原始字段，避免误拆成标签。
        key = name.casefold()
        if key not in aliases:
            row = db.execute("SELECT id FROM tags WHERE name=? COLLATE NOCASE ORDER BY id",
                             (name,)).fetchone()
            aliases[key] = row[0] if row else db.execute(
                "INSERT INTO tags(dimension,name) VALUES('来源标签',?)", (name,)
            ).lastrowid
            changed = True
        inferred.add(aliases[key])
    if changed:
        _save_aliases(db, aliases)
    db.execute("DELETE FROM job_tags WHERE job_id=? AND origin='auto'", (job_id,))
    db.executemany("INSERT OR IGNORE INTO job_tags(job_id,tag_id,origin) VALUES(?,?,'auto')",
                   ((job_id, tag) for tag in sorted(inferred - {None})))


def _id(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("无效编号")
    return value


def _ids(values, allow_empty=False):
    if not isinstance(values, list) or (not allow_empty and not values):
        raise ValueError("请选择需要操作的项目")
    values = [_id(value) for value in values]
    if len(values) != len(set(values)):
        raise ValueError("请勿重复选择同一项")
    return values


def _text(value, limit=100, required=True):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f"请填写有效文本，最多 {limit} 字")
    return value.strip() if required else value


def _job(db, job_id):
    row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        raise ValueError("岗位不存在，请刷新后重试")
    return row


def _snapshot(db, job):
    snap = {key: job[key] for key in SNAPSHOT_FIELDS}
    snap["reasons"] = json.loads(snap["reasons"] or "[]")
    if snap["milestones"] is not None:
        snap["milestones"] = json.loads(snap["milestones"])
    snap["tags"] = [dict(row) for row in db.execute(
        """SELECT t.id, t.dimension, t.name, jt.origin
           FROM job_tags jt JOIN tags t ON jt.tag_id=t.id
           WHERE jt.job_id=? AND jt.origin!='blocked' ORDER BY t.id""", (job["id"],))]
    return snap


def _log(db, job, kind, before, after, group, round_id, reasons=(), other=None):
    if kind in ("keep", "favorite", "unfavorite", "reject", "restore"):
        # Preserve the score the user saw even if a later workbook updates the job.
        after = {**after, "ai_score": json.loads(job["data"]).get("score")}
    db.execute(
        """INSERT INTO events(job_id,kind,created_at,round_id,batch_id,before,after,
                              tags,reasons,other_id,group_id)
           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (job["id"], kind, now(), round_id, job["batch_id"], dump(before), dump(after),
         dump(after["tags"]), dump(reasons), other, group))


def _update(db, job_id, values):
    if not values:
        return
    if not values.keys() <= set(SNAPSHOT_FIELDS):
        raise ValueError("该字段不允许编辑")
    values = {**values, "updated_at": now()}
    if "reasons" in values:
        values["reasons"] = dump(values["reasons"])
    if values.get("milestones") is not None:
        values["milestones"] = dump(values["milestones"])
    columns = ", ".join(f"{key}=?" for key in values)
    db.execute(f"UPDATE jobs SET {columns} WHERE id=?", (*values.values(), job_id))


def _tag(db, tag_id):
    row = db.execute("SELECT * FROM tags WHERE id=?", (_id(tag_id),)).fetchone()
    if row is None:
        raise ValueError("标签不存在，请刷新后重试")
    return row


def _assign(db, job_id, tags, mode):
    if mode == "replace":
        db.execute("UPDATE job_tags SET origin='blocked' WHERE job_id=?", (job_id,))
    db.executemany(
        """INSERT INTO job_tags(job_id,tag_id,origin) VALUES(?,?,'manual')
           ON CONFLICT(job_id,tag_id) DO UPDATE SET origin='manual'""",
        ((job_id, tag) for tag in tags))


def _merge(db, source_id, target_id):
    # 保留任何已确认的正标签，其次保留手动排除，最后才考虑自动匹配。
    db.execute(
        """INSERT INTO job_tags(job_id,tag_id,origin)
           SELECT job_id, ?, origin FROM job_tags WHERE tag_id=?
           ON CONFLICT(job_id,tag_id) DO UPDATE SET origin=CASE
               WHEN 'manual' IN (excluded.origin,job_tags.origin) THEN 'manual'
               WHEN 'blocked' IN (excluded.origin,job_tags.origin) THEN 'blocked'
               ELSE 'auto' END""", (target_id, source_id))


def manage_tag(db, payload):
    """改动词典时也为受影响的每个岗位记录变更前后快照。"""
    kind = payload.get("kind")
    if kind not in ("create", "update", "delete", "merge"):
        raise ValueError("不支持的标签操作")
    round_id = _id(payload.get("round_id", settings(db)["round_id"]))
    tag_id = None if kind == "create" else _tag(db, payload.get("id"))["id"]
    target = None
    if kind in ("delete", "merge"):
        if payload.get("confirm") is not True:
            raise ValueError("请先确认删除或合并标签")
        if kind == "merge":
            target = _tag(db, payload.get("target_id"))["id"]
            if target == tag_id:
                raise ValueError("请选择另一个目标标签")
    else:
        dimension = _text(payload.get("dimension"), 50)
        name = _text(payload.get("name"))
        if db.execute("""SELECT 1 FROM tags WHERE dimension=? AND name=? COLLATE NOCASE
                         AND id IS NOT ?""", (dimension, name, tag_id)).fetchone():
            raise ValueError("该维度下已存在同名标签")
        if kind == "create":
            tag_id = db.execute("INSERT INTO tags(dimension,name) VALUES(?,?)",
                                (dimension, name)).lastrowid
            return {"kind": kind, "id": tag_id}

    jobs = list(db.execute(
        "SELECT * FROM jobs WHERE id IN (SELECT job_id FROM job_tags WHERE tag_id=?)",
        (tag_id,)))
    snapshots = [_snapshot(db, job) for job in jobs]
    if kind == "update":
        db.execute("UPDATE tags SET dimension=?, name=? WHERE id=?", (dimension, name, tag_id))
    else:
        if target:
            _merge(db, tag_id, target)
        db.execute("DELETE FROM job_tags WHERE tag_id=?", (tag_id,))
        db.execute("DELETE FROM tags WHERE id=?", (tag_id,))
        aliases = _aliases(db) or {}
        _save_aliases(db, {label: target if old == tag_id else old
                           for label, old in aliases.items()})
    group = uuid4().hex
    for job, before in zip(jobs, snapshots):
        after = _snapshot(db, job)
        if before != after:
            db.execute("UPDATE jobs SET updated_at=? WHERE id=?", (now(), job["id"]))
            _log(db, job, "tags", before, after, group, round_id)
    return {"kind": kind, "id": tag_id, "target_id": target}


def _edit_fields(fields):
    if not isinstance(fields, dict) or set(fields) - {
        "note", "plan", "application", "interest", "eligible", "track", "milestones"
    }:
        raise ValueError("请检查可编辑的岗位信息")
    changes = dict(fields)
    for key in ("note", "plan"):
        if key in changes:
            changes[key] = _text(changes[key], 20000, required=False)
    if "application" in changes:
        changes["application"] = _text(changes["application"])
    if "track" in changes and changes["track"] not in ("auto", "open", "lead", "paused"):
        raise ValueError("跟进状态请选择自动、开放、导师线索或暂停")
    if "milestones" in changes:
        from .deadlines import validate_milestones

        changes["milestones"] = validate_milestones(changes["milestones"])
    score = changes.get("interest")
    if score is not None and (type(score) not in (int, float) or not 0 <= score <= 10):
        raise ValueError("兴趣评分应在 0 到 10 之间，未知时请留空")
    eligible = changes.get("eligible")
    if eligible is not None and (type(eligible) not in (int, bool) or eligible not in (0, 1)):
        raise ValueError("申请条件请选择满足、不满足或留空")
    return changes


def _triage(job, kind, reasons, target, skipped):
    if kind == "skip":
        if job["state"] != "pending":
            raise ValueError("只能跳过未筛选的岗位")
        return {"skipped": skipped}
    if kind == "unfavorite":
        if not job["favorite"]:
            raise ValueError("请先选择心动岗位")
        return {"favorite": 0, "touched": 1}
    changes = {"touched": 1, "skipped": 0, "reasons": [], "favorite": 0}
    if kind == "reject":
        changes.update(state="archived", reasons=reasons)
    elif kind == "restore":
        if job["state"] != "archived" or target not in ("pending", "shortlist"):
            raise ValueError("归档岗位可恢复到未筛选或待选池")
        changes["state"] = target
    else:
        changes.update(state="shortlist", favorite=1 if kind == "favorite" else job["favorite"])
    return changes


def _comparison(jobs, result, reasons):
    """返回左右两条独立变更，共用同一组号。平手是有效评价，无法判断不计次。"""
    if len(jobs) != 2 or any(job["state"] != "shortlist" for job in jobs):
        raise ValueError("请选择两个不同的待选岗位进行比较")
    if result == "pass":
        return [("pass", {}), ("pass", {})]
    if result == "neither":
        return [("neither", _triage(job, "reject", reasons, None, 0)) for job in jobs]
    if result not in ("left", "right", "tie"):
        raise ValueError("未知比较结果")
    score = {"left": 1, "right": 0, "tie": 0.5}[result]
    expected = 1 / (1 + 10 ** ((jobs[1]["elo"] - jobs[0]["elo"]) / 400))
    delta = 32 * (score - expected)
    labels = {"left": ("win", "lose"), "right": ("lose", "win"), "tie": ("tie", "tie")}
    return [
        (label, {"elo": job["elo"] + change, "comparisons": job["comparisons"] + 1})
        for label, job, change in zip(labels[result], jobs, (delta, -delta))
    ]


def _reorder(db, ids):
    """将当前可见岗位按指定次序放回原槽位，保留筛选条件隐藏的岗位。"""
    rows = db.execute("SELECT id FROM jobs WHERE state='shortlist' ORDER BY position,id")
    original = [row[0] for row in rows]
    subset = set(ids)
    if not subset.issubset(original):
        raise ValueError("只能调整待选岗位的顺序")
    order = iter(ids)
    return [next(order) if job_id in subset else job_id for job_id in original]


def _undo(db, round_id, expected=None):
    last = db.execute(
        """SELECT group_id,kind FROM events WHERE undone=0
           AND kind IN (?,?,?,?,?,?,?) ORDER BY id DESC LIMIT 1""", UNDOABLE).fetchone()
    if last is None:
        raise ValueError("暂无可撤销的筛选或比较")
    if expected is not None and expected != last["kind"]:
        raise ValueError("最近一次操作已变化，请刷新后重试")
    rows = list(db.execute("SELECT * FROM events WHERE group_id=? ORDER BY id", (last["group_id"],)))
    group = uuid4().hex
    for event in rows:
        job = _job(db, event["job_id"])
        before, after = json.loads(event["before"]), json.loads(event["after"])
        current = _snapshot(db, job)
        # 只还原被本动作实际改变的字段。后续标签、计划、申请、备注和导入更新独立保留。
        restore = {key: before[key] for key in STATE_FIELDS if before[key] != after[key]}
        if "touched" in restore and db.execute(
            "SELECT 1 FROM events WHERE job_id=? AND kind='application' AND id>?",
            (job["id"], event["id"])
        ).fetchone():
            restore.pop("touched")
        _update(db, job["id"], restore)
        restored = _snapshot(db, _job(db, job["id"]))
        restored["undone_event_id"] = event["id"]
        _log(db, job, "undo", current, restored, group, round_id, other=event["other_id"])
    db.execute("UPDATE events SET undone=1 WHERE group_id=?", (last["group_id"],))
    return {"kind": "undo", "ids": [e["job_id"] for e in rows], "group_id": group,
            "undone_kind": last["kind"]}


def act(db, payload):
    """处理一组用户操作；所有字段和关系都在写入前校验。"""
    kind = payload.get("kind")
    round_id = _id(payload.get("round_id", settings(db)["round_id"]))
    if kind == "undo":
        return _undo(db, round_id, payload.get("expected_kind"))
    if kind not in UNDOABLE + ("edit", "tags", "reorder", "expose"):
        raise ValueError("不支持的岗位操作")
    ids = _ids(payload.get("ids"))
    order = _reorder(db, ids) if kind == "reorder" else ids
    jobs = [_job(db, job_id) for job_id in order]
    reasons = payload.get("reasons", [])
    if not isinstance(reasons, list) or len(reasons) > 50:
        raise ValueError("请使用列表提交拒绝原因")
    reasons = list(dict.fromkeys(_text(reason, 1000) for reason in reasons))
    fields = _edit_fields(payload.get("fields", {})) if kind == "edit" else {}
    tags = None
    if kind == "tags" or (kind == "edit" and "tag_ids" in payload):
        mode = payload.get("mode", "add")
        if mode not in ("add", "replace"):
            raise ValueError("请选择添加或替换标签")
        tags = _ids(payload.get("tag_ids"), allow_empty=mode == "replace")
        for tag_id in tags:
            _tag(db, tag_id)

    compare = None
    if kind == "compare":
        compare = _comparison(jobs, payload.get("result"), reasons)
    changes = []
    if kind in UNDOABLE and not compare:
        skip_no = db.execute("SELECT COALESCE(MAX(skipped),0)+1 FROM jobs").fetchone()[0]
        changes = [_triage(job, kind, reasons, payload.get("target", "pending"), skip_no + i)
                   for i, job in enumerate(jobs)]

    group = uuid4().hex
    for index, job in enumerate(jobs):
        job_id = job["id"]
        before = _snapshot(db, job)

        def record(action, values, *, result=None, other=None):
            nonlocal before
            if action == "tags":
                _assign(db, job_id, tags, mode)
            elif action not in ("compare", "expose") and all(
                before[key] == val for key, val in values.items()
            ):
                return
            _update(db, job_id, values)
            after = _snapshot(db, _job(db, job_id)) if action != "expose" else before
            if action == "tags":
                if before == after:
                    return
                db.execute("UPDATE jobs SET updated_at=? WHERE id=?", (now(), job_id))
            if result:
                after["result"] = result
            feedback = reasons if action == "reject" or result == "neither" else []
            _log(db, job, action, before, after, group, round_id, feedback, other)
            before = after

        if compare:
            label, values = compare[index]
            record("compare", values, result=label, other=ids[1-index])
        elif changes:
            record(kind, changes[index])
        elif kind == "expose":
            record(kind, {})
        elif kind == "reorder":
            record(kind, {"position": index + 1})
        else:
            if "application" in fields and fields["application"] != job["application"]:
                record("application", {"application": fields["application"], "touched": 1})
            record("edit", {key: val for key, val in fields.items() if key != "application"})
            if tags is not None:
                record("tags", {})
    # 排序会同时规范化隐藏岗位的位置，客户端需同步全部受影响的行。
    return {"kind": kind, "ids": order, "group_id": group}
