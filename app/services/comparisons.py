"""从未撤销的双边日志计算比较成绩。只读，不改个人评分、Elo 或申请优先级。"""


def rated_pairs(db):
    """同一对在不同轮次的有效评价只建立一条连接。"""
    rows = db.execute("""
        SELECT DISTINCT job_id, other_id FROM events
        WHERE kind='compare' AND undone=0 AND job_id<other_id
          AND json_extract(after, '$.result') IN ('win','tie','lose')
        ORDER BY job_id, other_id
    """)
    return [list(row) for row in rows]


def annotate(db, jobs):
    """每场每岗一行，包括与当前结果集之外的岗位进行的比较。"""
    by_id = {job["id"]: job for job in jobs}
    if not by_id:
        return
    for job in by_id.values():
        job["comparison"] = dict(wins=0, losses=0, ties=0, passes=0, neither=0,
                                 rated=0, total=0, opponents=0)
        job["interest_estimate"] = None

    # 详情或局部更新可以利用 events_job 索引。大批量读取时避免超出 SQLite 参数上限。
    ids = tuple(by_id) if len(by_id) <= 128 else ()
    where = "AND job_id IN (" + ",".join("?" for _ in ids) + ")" if ids else ""
    rows = db.execute(f"""
        SELECT job_id, other_id, json_extract(after, '$.result') AS outcome, count(*)
        FROM events WHERE kind='compare' AND undone=0 {where}
        GROUP BY job_id, other_id, outcome
    """, ids)
    labels = {"win": "wins", "lose": "losses", "tie": "ties", "pass": "passes", "neither": "neither"}
    opponents = {job_id: set() for job_id in by_id}
    for job_id, other_id, outcome, count in rows:
        if job_id not in by_id or outcome not in labels:
            continue
        stats = by_id[job_id]["comparison"]
        stats[labels[outcome]] += count
        stats["total"] += count
        if outcome in ("win", "lose", "tie"):
            stats["rated"] += count
            opponents[job_id].add(other_id)

    for job_id, job in by_id.items():
        stats = job["comparison"]
        stats["opponents"] = len(opponents[job_id])
        if stats["rated"]:
            # Beta(2, 2) 对称平滑。平局各计半胜，只有跳过或双弃时保留未知。
            points = stats["wins"] + stats["ties"] / 2
            job["interest_estimate"] = round(100 * (points + 2) / (stats["rated"] + 4), 1)
