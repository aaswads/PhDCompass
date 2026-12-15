"""In-memory exchanges. No file is written to the source workbook's path."""

import csv
import io
import json
import re

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.database import now
from app.services.preference import analyze


JOB_FIELDS = {
    "id": "内部 ID", "school": "学校", "title": "岗位名称", "country": "国家及地区",
    "region": "所在地区", "qs": "QS 综合排名", "qs_year": "QS 年份", "subject_rank": "学科排名",
    "deadline": "申请截止日期", "deadline_text": "截止说明", "deadlines": "全部明确日期",
    "due": "当前提醒日期", "days": "相距天数", "multiple_dates": "多个日期",
    "due_kind": "提醒类型", "deadline_nodes": "截止节点", "milestones": "人工节点",
    "review_date": "日期不完整", "review_md": "月日提醒", "review_days": "距月日提醒天数",
    "review_kind": "提醒类别", "track": "手动处理路线", "effective_track": "处理路线", "suggested_track": "自动识别路线",
    "deadline_clock": "截止时刻与时区", "duplicate_of": "主记录编号", "recheck": "岗位复核结果",
    "score": "AI 匹配度", "interest": "个人兴趣",
    "interest_estimate": "比较相对倾向（百分制）",
    "priority": "申请优先级", "state": "筛选状态", "favorite": "心动", "application": "申请状态",
    "eligible": "符合申请条件", "note": "个人备注", "plan": "申请计划",
    "tags": "标签及来源", "reasons": "归档原因", "url": "岗位链接",
    "advisor": "导师及团队", "description": "岗位描述", "direction": "研究方向",
    "topics": "近期研究议题", "methods": "研究方法", "background": "研究背景",
    "funding": "资助", "salary": "薪资", "fee": "申请费用", "language": "语言要求",
    "reason": "AI 推荐理由", "source": "数据来源", "search_batch": "检索批次",
    "source_status": "原表状态", "source_note": "原表备注", "sheet": "来源工作表",
    "row": "原始行", "external_id": "岗位编号", "batch_id": "导入批次",
    "created_at": "导入时间", "updated_at": "修改时间", "elo": "Elo",
    "comparison": "比较统计", "pair_wins": "比较胜出", "pair_losses": "比较落败",
    "pair_ties": "比较平手", "pair_neither": "比较双弃", "pair_passes": "比较跳过",
    "comparisons": "比较次数", "position": "手动顺序", "skipped": "跳过顺序",
    "touched": "已人工处理", "raw": "原始字段", "links": "原始链接",
}
XML_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _json(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


def _text(value):
    if isinstance(value, (list, dict, tuple)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return value


def _columns(jobs):
    extra = sorted({key for j in jobs for key in j if key not in JOB_FIELDS})
    return {**JOB_FIELDS, **{key: key for key in extra}}


def _tabular(jobs):
    # Retain the original comparison object alongside columns suitable for filtering.
    outcomes = ("wins", "losses", "ties", "neither", "passes")
    return [{**job, **{f"pair_{key}": job.get("comparison", {}).get(key)
                      for key in outcomes}} for job in jobs]


def _csv(jobs):
    out = io.StringIO(newline="")
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)

    def safe(value):
        value = _text(value)
        if isinstance(value, str) and re.match(r"^[\s\ufeff]*[=+@\-＝＋＠－]", value):
            return "'" + value
        return value

    jobs = _tabular(jobs)
    fields = _columns(jobs)
    writer.writerow([safe(title) for title in fields.values()])
    for job in jobs:
        writer.writerow([safe(job.get(key)) for key in fields])
    return out.getvalue().encode("utf-8-sig")


def _snapshot(db, settings, jobs):
    def rows(sql, json_keys=()):
        records = []
        for item in db.execute(sql):
            row = dict(item)
            for key in json_keys:
                if row[key]:
                    row[key] = json.loads(row[key])
            records.append(row)
        return records

    internal = {item["key"]: json.loads(item["value"]) for item in
                db.execute("SELECT key, value FROM settings") if item["key"] not in settings}
    return {
        "schema_version": db.execute("PRAGMA user_version").fetchone()[0],
        "exported_at": now(), "jobs": jobs, "settings": {**internal, **settings},
        "events": rows("SELECT * FROM events ORDER BY id", ("before", "after", "tags", "reasons")),
        "batches": rows("SELECT * FROM batches ORDER BY id", ("report",)),
        "tags": rows("SELECT * FROM tags ORDER BY id"),
        "job_tags": rows("SELECT * FROM job_tags ORDER BY job_id, tag_id"),
        "daily_actions": rows("SELECT * FROM daily_actions ORDER BY job_id"),
        "duplicate_decisions": rows("SELECT * FROM duplicate_decisions ORDER BY id"),
    }


def _xlsx(data):
    book = Workbook(write_only=True)
    overflow = []
    heading = Font(name="Helvetica Neue", size=10, bold=True)
    body = Font(name="Helvetica Neue", size=10)
    fill = PatternFill("solid", fgColor="F2F2F2")
    center = Alignment(vertical="center", horizontal="center")
    normal = Alignment(vertical="center")

    def table(name, rows, fields):
        sheet = book.create_sheet(name)
        sheet.sheet_view.showGridLines = False
        sheet.freeze_panes = "B2"
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(fields))}{len(rows)+1}"
        for col, key in enumerate(fields, 1):
            width = 52 if key in {"title", "description", "note", "funding", "school", "plan", "text"} else 22
            sheet.column_dimensions[get_column_letter(col)].width = width

        def cell(value, header=False):
            # Store even '=...', Excel errors and URLs as literal text, never formulas.
            if isinstance(value, str):
                value = XML_INVALID.sub("�", value)
            c = WriteOnlyCell(sheet, value=value)
            if isinstance(value, str):
                c.data_type = "s"
            c.font = heading if header else body
            if header:
                c.fill = fill
            c.alignment = center if header else normal
            return c

        sheet.append([cell(title, header=True) for title in fields.values()])
        for row_id, row in enumerate(rows, 2):
            cells = []
            for key, column in fields.items():
                value = _text(row.get(key))
                if isinstance(value, str) and len(value.encode("utf-16-le")) > 65534:
                    # Excel's cell limit is 32,767 UTF-16 code units.
                    for part, index in enumerate(range(0, len(value), 16000), 1):
                        overflow.append(dict(sheet=name, row=row_id, column=column,
                                             part=part, text=value[index:index + 16000]))
                    value = f"见长文本表 {name} 第 {row_id} 行 {column}"
                cells.append(cell(value))
            sheet.append(cells)

    table("岗位", _tabular(data["jobs"]), _columns(data["jobs"]))
    for key, name in [("events", "行为日志"), ("batches", "导入批次"),
                      ("tags", "标签"), ("job_tags", "标签关联"),
                      ("daily_actions", "今日任务"), ("duplicate_decisions", "查重记录")]:
        if rows := data[key]:
            table(name, rows, {key: key for key in rows[0]})
    table("设置", [{"key": k, "value": v} for k, v in data["settings"].items()],
          {"key": "配置项", "value": "值"})
    if overflow:
        table("长文本", overflow, {"sheet": "表名", "row": "行号", "column": "列名",
                                  "part": "片段序号", "text": "正文"})
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _md(value):
    # Escape arbitrary input, including image markup and HTML.
    plain = " ".join(str(value).splitlines())
    return re.sub(r"([\\`*_{}\[\]()#<>|!])", r"\\\1", plain)


def _report(profile):
    p, explicit = profile, profile["explicit"]
    core, related, discovery = p["strategy"]
    comp, apps = p["comparison"], p["applications"]

    def terms(key):
        return "、".join(_md(word) for word in p[key]) or "暂无"

    lines = [
        "# PhD Compass 检索偏好报告", "",
        f'配置版本 {p["version"]}，生成于 {p["updated_at"]}。', "",
        "## 下一轮博士岗位检索指令", "",
        "请按以下要求寻找博士岗位。先核实硬性条件，无法证实时不得视为符合。"
        "资格、资助、日期等信息缺乏依据时留空，不写占位文字。保留有依据的内容和限制。"
        "再结合明确兴趣和软性偏好排序，保留可核查的岗位链接。人工要求优先于统计推断。", "",
    ]
    for name, key in [("硬性申请条件", "hard"), ("明确兴趣", "interests"),
                      ("软性偏好", "soft"), ("主动降低优先级", "avoid")]:
        lines.append(f'- **{name}**　{_md(explicit[key]) or "未设置"}')
    lines.extend(["", f"请按核心方向 {core}%、相邻方向 {related}%、探索方向 {discovery}% 分配检索量。"
                  "降低优先级的词仍可探索。缺少证据时维持原有检索范围。", ""])
    for name, key in [("建议增加", "suggest_increase"), ("建议降低优先级", "suggest_decrease"),
                      ("学习到的研究方向", "learned_interests"), ("偏好的研究方法", "methods"),
                      ("应用场景", "contexts"), ("职业发展", "career")]:
        lines.append(f"- **{name}**　{terms(key)}")
    if p["combinations"]:
        lines.extend(["", "## 优先尝试的关键词组合", "",
                      "每组词在同一批岗位中共同出现。仅用于拓展查询，仍保留单项及探索机会。", ""])
        for c in p["combinations"]:
            lines.append(f'- {" × ".join(map(_md, c["terms"]))}，正反馈 {c["positive"]}/{c["samples"]}，'
                         f'其中心动 {c["favorites"]} 个。')
    lines.extend(["", "## 关键词依据", "",
                  f'至少 {p["min_keyword_samples"]} 个有效样本、同向反馈占比至少三分之二且兴趣均分同向，'
                  "才自动建议增减。降权另需至少 3 个有明确相关原因的拒绝。比较胜负只作辅助证据。", ""])
    for item in p["keyword_evidence"]:
        up = item["action"] == "increase"
        count = item["positive"] if up else item["negative"]
        cross = (f'跨标签胜出 {item["cross_wins"]}/{item["cross_decisive"]}'
                 if item["cross_decisive"] else "无跨标签胜负")
        lines.append(f'- {"增加" if up else "降低"} **{_md(item["name"])}**，'
                     f'{"正" if up else "负"}反馈 {count}/{item["samples"]}，'
                     f'可信程度「{item["confidence"]}」，{cross}。')
    if not p["keyword_evidence"]:
        lines.append("暂无满足门槛的自动建议。")
    lines.extend(["", "## 初筛、比较与申请", "",
                  f'- 库内 {p["total"]} 个岗位，初筛已曝光 {p["exposed"]} 个。'
                  f'评价 {p["evaluated"]} 个，保留 {p["shortlisted"]} 个，其中 {p["favorites"]} 个心动。'
                  f'研究兴趣有效样本 {p["samples"]} 个，可信程度「{p["confidence"]}」。',
                  f'- 比较 {comp["pairs"]} 对，涉及 {comp["compared_jobs"]} 个岗位。'
                  f'{comp["decisive"]} 对分出胜负，{comp["ties"]} 对平手，'
                  f'{comp["passes"]} 对跳过，{comp["neither"]} 对双弃，'
                  f'其中 {comp["unexplained_neither"]} 对未注明原因，不据此降权。',
                  f'- 有提交记录的岗位 {apps["submitted"]} 个（含归档和拒信），'
                  f'其中未归档 {apps["active_submitted"]} 个。申请状态不参与兴趣评分。', ""])
    for r in p["rounds"]:
        if r["evaluated"]:
            lines.append(f'- 第 {r["round_id"]} 轮初筛保留 {r["shortlisted"]}/{r["evaluated"]}。')
        if r["comparison"]["pairs"]:
            lines.append(f'- 第 {r["round_id"]} 轮比较 {r["comparison"]["pairs"]} 对，'
                         f'有 {r["comparison"]["decisive"]} 对分出胜负。')
    v = p["validation"]
    rolling = v["rolling"]
    lines.extend(["", "## 个人排序回测", "",
                  "先用前 40% 的初筛岗位学习，此后按时间分三段，只使用每段开始之前的信息。"
                  "每段至少用 20 个岗位学习，至少有 10 个可对照岗位且两类各 3 个，至少两段达标才汇总。"])
    if rolling["ready"]:
        lines.append(f'共 {rolling["usable_blocks"]} 段达标，{rolling["paired"]} 个岗位组成 '
                     f'{rolling["pairs"]} 个段内配对。个人排序命中率 {rolling["personal_auc"]:.1%}，'
                     f'原 AI {rolling["ai_auc"]:.1%}，其中 {rolling["proxy_ai"]} 个旧 AI 分为同批次近似值。')
    lines.extend([rolling["message"], "",
                  f'另按前七成和后三成划分，前期 {v["train"]} 个岗位用于学习，后期未见过的 {v["test"]} 个岗位用于检验。'
                  f'两种排序均可打分且有研究反馈的共 {v["paired"]} 个，'
                  f'其中保留 {v["positive"]} 个、拒绝 {v["negative"]} 个。', ""])
    if v["ready"]:
        lines.append(f'两两排序命中率为个人排序 {v["personal_auc"]:.1%}、原 AI {v["ai_auc"]:.1%}。')
    lines.extend([v["message"], ""] + [f"- {_md(note)}" for note in v["notes"]])
    changes = [t for t in p["trends"]["tags"] if t["delta"] is not None]
    lines.extend(["", "## 标签偏好变化", "",
                  f'每轮至少 {p["trends"]["min_samples"]} 份该标签的有效初筛。'
                  '比较最近两轮达标样本的保留率，95% Wilson 区间重叠时不判定方向。'
                  '各轮的岗位构成可能不同，变化不会自动覆盖明确要求。', ""])
    if not changes:
        lines.append("暂无标签在两轮中都积累了足够样本。")
    for change in changes:
        values = [point for point in change["points"] if point["rate"] is not None][-2:]
        rates = " → ".join(f'第 {pt["round_id"]} 轮 {pt["kept"]}/{pt["samples"]}' for pt in values)
        direction = {"up": "上升", "down": "下降", "uncertain": "方向不确定"}[change["direction"]]
        lines.append(f'- {_md(change["dimension"])}「{_md(change["name"])}」{rates}，{direction}。')
    lines.extend(["", "## 检索批次反馈", "",
                  "只统计可追溯到首次新增批次的初筛反馈，保留包含心动。重复和未收录不算拒绝。", ""])
    for batch in p["batches"]["sources"]:
        lines.append(f'- {batch["source"]} 共 {batch["runs"]} 批，返回 {batch["returned"]} 条，'
                     f'新增 {batch["new"]} 条、重复 {batch["duplicate"]} 条。'
                     f'已初筛 {batch["evaluated"]} 个，保留 {batch["kept"]} 个，其中心动 {batch["favorites"]} 个。')
    if not p["batches"]["sources"]:
        lines.append("暂无可追溯的批次。")
    lines.extend(["", "## 拒绝原因", "", "初筛可多选，次数按岗位去重。", ""])
    lines.extend([f"- {_md(r)}（{count} 次）" for r, count in p["reasons"].items()] or ["暂无记录。"])
    if comp["reasons"]:
        lines.extend(["", "比较中主动填写的双弃原因按对数统计。", ""])
        lines.extend(f"- {_md(r)}（{count} 对）" for r, count in comp["reasons"].items())
    lines.extend(["", "## AI 推荐偏差", "", "仅比较初筛有效样本。高分指至少 8 分，低分指至多 6 分。", ""])
    lines.extend([f"- {_md(line)}" for line in p["bias"]] or ["暂无足够证据判断推荐偏差。"])
    lines.extend(["", "## 分维度依据", "",
                  "各维度只统计相关拒绝原因。资助、资格和截止问题不会降低研究兴趣。"
                  "同一岗位可有多个标签，请勿将行数相加。少于 3 个有效样本时不计分。"
                  "跨标签胜负只统计两侧仅一方具备此标签的不同对阵。", "",
                  "| 维度 | 名称 | 初筛评价 | 保留 | 心动 | 初筛拒绝 | 正向 / 有效 | 跨标签胜出 / 胜负 | 综合得分 | 可信程度 |",
                  "|---|---|---:|---:|---:|---:|---:|---:|---:|---|"])
    for r in p["rows"]:
        if r["dimension"] == "学校" or not (r["exposed"] or r["samples"]):
            continue
        score = r["score"] if r["score"] is not None else "数据不足"
        c = r["comparison"]
        cross = f'{c["cross_wins"]}/{c["cross_decisive"]}' if c["cross_decisive"] else "暂无"
        support = f'{r["positive_samples"]}/{r["samples"]}' if r["samples"] else "暂无"
        lines.append(f'| {_md(r["dimension"])} | {_md(r["name"])} | {r["evaluated"]} '
                     f'| {r["shortlisted"]} | {r["favorites"]} | {r["rejected"]} '
                     f'| {support} | {cross} | {score} | {r["confidence"]} |')
    return ("\n".join(lines) + "\n").encode("utf-8")


def generate(db, settings, jobs, fmt):
    if fmt in ("profile", "report"):
        profile = analyze(db, settings, jobs)
        # Local per-job ranks are for the discovery queue, not search exchange.
        profile.pop("ranking", None)
        return _json(profile) if fmt == "profile" else _report(profile)
    if fmt == "csv":
        return _csv(jobs)
    if fmt in ("json", "xlsx"):
        data = _snapshot(db, settings, jobs)
        return _json(data) if fmt == "json" else _xlsx(data)
    raise ValueError("未知导出格式")
