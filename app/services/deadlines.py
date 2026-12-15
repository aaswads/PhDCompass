"""Resolve application milestones without assigning years to month/day hints."""
from collections import defaultdict
from datetime import date, datetime
import re

from .timezones import BEIJING, deadline_clock, source_clock, validate_clock

KINDS = ("申请", "导师", "奖学金", "推荐信", "其他")
# A whole token is consumed even if it is not a real date. 2027-02-29 must
# not be retried as a valid yearless February 29.
_DATE = re.compile(
    r"(?<!\d)(?:(\d{4})\s*(?:年|[-./])\s*)?"
    r"(\d{1,2})\s*(?:月\s*(\d{1,2})(?:\s*日)?|[-/]\s*(\d{1,2})|\.\s*(\d{1,2}))(?!\d)"
)
_EDIT_DATE = re.compile(r"(?:(\d{4})-)?(\d{1,2})-(\d{1,2})")
_BREAK = re.compile(r"[。\n，,]|[；;](?![^（）()\n。]{0,96}[）)])|(?<!\d)、|、(?!\d)")
_LOG_PREFIX = re.compile(
    r"(?m)^\s*\d{4}-\d{1,2}-\d{1,2}(?:\s*[｜|]|\u3000| +(?=(?:上午|下午|官网)?复核))")
_FUNDING = re.compile(
    r"奖学金|院奖|全奖|资助|资金|港博奖|HKPFS|NPGS|RTP|RES中央|DLA|scholarship|funding|fellowship", re.I)
_PURPOSE = re.compile(r"(?:日期|时间|截止日)\s*(?:为|是|指|对应)[^，。；\n]{0,32}?(?:截止|期限)")
_REF = re.compile(r"推荐信|推荐函|推荐人|推荐(?=\s*\d)|reference letter|referee|recommendation", re.I)
_MENTOR = re.compile(r"导师|实验室(?!与)|课题组|supervisor|\bPI\b", re.I)
_REQUIRED = re.compile(
    r"截止|期限|最晚|最迟|齐件|缴费|交费|付.{0,10}申请费|交齐|齐交|交完整材料|"
    r"前.{0,6}(?:联系导师|递交|提交)|报名|网申|deadline|apply by|due by", re.I)
_UNDATED = re.compile(r"待公布|待核|待定|未公布|未列固定|滚动至|Stage\s*\d", re.I)
_PENDING_DATE = re.compile(r"(?<!等)待(?:核|确认|审|复核|定|公布)")
_UNCERTAIN = re.compile(r"存疑|冲突|此前记录|日期不明")
_NON_DEADLINE = r"开学|入学|入职|到岗|起聘|入组|入读|面试|开课|发榜|公布结果|出结果|发结果|发放|发布|起读|开始资助|结果公布|start date"
_STARTS = re.compile(r"(?:%s)(?:日期|时间|日)?\s*(?:为|是|在|于|[:：])?\s*$" % _NON_DEADLINE, re.I)
_ENDS = re.compile(
    r"^\s*[(（:：]?\s*(?:起|预计|拟|为|为期|或议定|计划|优先)?\s*(?:%s)(?!申请|截止)" % _NON_DEADLINE, re.I)
_LOCAL_TIME = re.compile(r"(?:北京(?:时间)?|上海(?:时间)?|中国时间)\s*$")
_RANGE = re.compile(r"\s*(?:至|到|[~–—-])\s*")
_ELIGIBILITY = re.compile(r"学位要求|获得.{0,12}学位|取得.{0,12}学位|获.{0,8}录取|资格要求")


def _format(year, month, day):
    # The leap year is only used to check month/day; it is never stored.
    value = date(int(year) if year else 2000, int(month), int(day))
    return value.isoformat() if year else value.isoformat()[5:]


def validate_milestones(value):
    """None resumes inference. An empty list explicitly removes inferred dates."""
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > 50:
        raise ValueError("日期节点应为列表，最多 50 项")
    result = []
    for i, item in enumerate(value, 1):
        if not isinstance(item, dict) or item.get("kind") not in KINDS:
            raise ValueError(f"第 {i} 个日期节点类型无效")
        text, note = item.get("date", ""), item.get("note", "")
        if not isinstance(text, str) or not isinstance(note, str) or len(note.strip()) > 1000:
            raise ValueError(f"请检查第 {i} 个日期节点，备注最多 1000 字")
        text, note = text.strip(), note.strip()
        if text:
            match = _EDIT_DATE.fullmatch(text)
            try:
                if not match:
                    raise ValueError
                text = _format(*match.groups())
            except ValueError:
                raise ValueError(f"第 {i} 个节点请填写有效的 YYYY-MM-DD 或 MM-DD 日期") from None
        elif not note:
            raise ValueError(f"第 {i} 个节点的日期和备注不能同时为空")
        try:
            clock = validate_clock(text, item.get("time", ""), item.get("timezone", ""))
        except ValueError as exc:
            raise ValueError(f"第 {i} 个节点，{exc}") from None
        result.append({"kind": item["kind"], "date": text, "note": note, **clock})
    return result


def _kind(text):
    if re.search(r"申请费|缴费|交费|齐件[（(]含|主轮.{0,8}非(?:导师|实验室|课题组)", text):
        return "申请"
    if _REF.search(text):
        return "推荐信"
    if _FUNDING.search(text):
        return "奖学金"
    if _MENTOR.search(text):
        return "导师"
    if re.search(r"成绩单|语言成绩|材料上传|内审|英语考试|补交|学位要求|获.{0,8}录取", text):
        return "其他"
    return "申请"


def _fragments(text, source=False):
    """Split on clause boundaries, not between numbers in '第 3、4 研究期'."""
    previous = ""
    has_alternate_time = source or len(_DATE.findall(text)) > 1
    for part in _BREAK.split(_LOG_PREFIX.sub("", text) if source else text):
        clause = part.strip()
        matches = list(_DATE.finditer(clause))
        if not matches and not source and _UNDATED.search(clause):
            yield {"kind": _kind(clause), "date": "", "note": clause}
        for index, match in enumerate(matches):
            year, month, cn_day, day, dot_day = match.groups()
            if dot_day and not year:
                continue  # scores, fees and other decimals
            try:
                value = _format(year, month, cn_day or day or dot_day)
            except ValueError:
                continue
            left = matches[index - 1].end() if index else 0
            right = matches[index + 1].start() if index + 1 < len(matches) else len(clause)
            before, after = clause[left:match.start()], clause[match.end():right]
            if _STARTS.search(before) or _ENDS.search(after):
                continue
            if index + 1 < len(matches) and _RANGE.fullmatch(after):
                if _ENDS.search(clause[matches[index + 1].end():]):
                    continue
            # A time zone conversion does not grant an extra application day.
            if has_alternate_time and _LOCAL_TIME.search(before):
                continue
            context = clause[left:right].strip(" 、")
            context = re.sub(r"[(（](?:上海(?:时间)?|北京时间|顶部)\s*$", "", context)
            if source:
                if _ELIGIBILITY.search(context):
                    continue
                if not _REQUIRED.search(context):
                    # An isolated "12-15 23:59 EST" can clarify a recorded
                    # application date, but cannot introduce a new deadline.
                    if not before.strip() and (clock := source_clock(value, after, standalone=True)):
                        yield {"date": value, "clock_only": True, **clock}
                    continue
                if re.search(r"催交|起始窗口|已非现行|复核[｜|]", context):
                    continue
                # In '推荐信至少三封，12 月 20 日截止' the subject is in the preceding clause.
                if (_kind(context) == "申请" and previous and len(previous) < 22
                        and _kind(previous) in ("推荐信", "奖学金") and not _DATE.search(previous)
                        and re.fullmatch(r"\s*(?:于|在)?", before)):
                    context = previous + "，" + context
            clock = {} if _PENDING_DATE.search(context) or _UNCERTAIN.search(context) else source_clock(value, after)
            yield {"kind": _kind(context), "date": value, "note": context, **clock}
        previous = clause


def _matching_dates(nodes, date_key):
    exact = [n for n in nodes if n["date"] == date_key]
    return exact or [n for n in nodes if n["date"] and n["date"][-5:] == date_key[-5:]
                     and (len(n["date"]) == 5 or len(date_key) == 5)]


def _supplement(nodes, extra):
    """Use a note to clarify a matching source date; never transfer its year to a new date."""
    date_key = extra["date"]
    same_day = _matching_dates(nodes, date_key)
    if extra.get("clock_only"):
        return same_day[0] if len(same_day) == 1 and same_day[0]["kind"] == "申请" else None
    extra["note"] = "备注 · " + extra["note"]
    if not same_day:
        nodes.append(extra)
        return extra
    if len(same_day) != 1:
        return
    node = same_day[0]
    if len(date_key) > len(node["date"]) and node["kind"] == extra["kind"]:
        node.update(extra)
    elif node["kind"] == "申请" and _DATE.fullmatch(node["note"]):
        # A plain date in the spreadsheet gives no information about its purpose.
        if extra["kind"] != "申请" or re.search(r"缴费|申请费|交费|齐件", extra["note"]):
            node.update(kind=extra["kind"], note=extra["note"])
    elif node["date"] == date_key and node["kind"] != extra["kind"] and extra["kind"] != "申请":
        nodes.append(extra)
        return extra
    return node if node["kind"] == extra["kind"] else None


def _add_notes(nodes, notes):
    # Collect before assigning: two conflicting times in separate clauses
    # cannot turn a calendar date into a precise deadline.
    clocks = defaultdict(set)
    for extra in _fragments(notes, source=True):
        clock = extra.pop("time", None), extra.pop("timezone", None)
        target = _supplement(nodes, extra)
        if target and clock[0]:
            clocks[target["kind"], target["date"]].add(clock)
    for node in nodes:
        options = clocks.get((node["kind"], node["date"]))
        if not options or len(options) != 1 or "time" in node:
            continue
        clock, zone = next(iter(options))
        original = re.search(r"[0-9]{1,2}:[0-9]{2}", node["note"])
        if original and original[0].zfill(5) != clock:
            continue
        try:
            node.update(validate_clock(node["date"], clock, zone))
        except ValueError:
            pass  # e.g. yearless source time lands in a DST gap in the recorded year


def _apply_recheck(nodes, check):
    """An open review supersedes imported application dates, never other purposes."""
    if not check or check.get("status") != "open":
        return nodes
    day = check.get("deadline")
    if day == "rolling":
        verified = dict(kind="申请", date="", note="复核 · 滚动受理")
    elif isinstance(day, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        try:
            date.fromisoformat(day)
        except ValueError:
            return nodes
        try:
            clock = validate_clock(day, check.get("time", ""), check.get("timezone", ""))
        except ValueError:
            clock = {}  # the verified date is useful even without a verified zone
        verified = dict(kind="申请", date=day, note="复核 · 申请截止", **clock)
    else:
        return nodes
    return [verified] + [node for node in nodes if node["kind"] != "申请"]


def infer_milestones(job):
    """Read old and newly imported jobs alike. Leave the original text intact."""
    text = job.get("deadline_text") or ""
    if not text:
        text = "\n".join(d for d in (job.get("deadlines") or [job.get("deadline")]) if d)
    nodes = []
    for node in _fragments(text):
        if node not in nodes:
            nodes.append(node)
    if not nodes and text.strip() and not _DATE.search(text):
        nodes.append({"kind": _kind(text), "date": "", "note": text.strip()})
    notes = job.get("source_note") or ""
    # Some records label the single date in prose without repeating its digits.
    if len(nodes) == 1 and _DATE.fullmatch(nodes[0]["note"]):
        purpose = _PURPOSE.search(notes)
        if purpose and _kind(purpose[0]) != "申请":
            nodes[0].update(kind=_kind(purpose[0]), note="备注 · " + purpose[0])
    _add_notes(nodes, notes)
    return _apply_recheck(nodes, job.get("recheck"))


def _days_until(month_day, today):
    """Calendar reminder only, including February 29 across non-leap centuries."""
    month, day = map(int, month_day.split("-"))
    for year in range(today.year, min(today.year + 9, 10000)):
        try:
            marker = date(year, month, day)
        except ValueError:
            continue
        if marker >= today:
            return (marker - today).days
    return None


class _Deadline:
    """Computed fields are transient and never added to saved manual nodes."""

    def __init__(self, node, today, now):
        self.node = node
        self.clock = deadline_clock(node, now)
        day = date.fromisoformat(self.clock["beijing"][:10] if self.clock else node["date"])
        self.days = (day - today).days
        if self.clock and self.clock["expired"]:
            self.days = min(-1, self.days)
        # Calendar-only dates stay active all day, following known times on that day.
        self.order = (day, self.clock is None, self.clock["remaining_hours"] if self.clock else 0)


def annotate_dates(job, today, *, now=None):
    if now is None:
        now = datetime.now(BEIJING)
        if now.date() != today:
            now = datetime.combine(today, datetime.min.time(), BEIJING)
    manual = job.get("milestones")
    nodes = infer_milestones(job) if manual is None else manual
    certain, hints, unresolved = [], [], []
    review = not nodes
    for node in nodes:
        value = node["date"]
        pending_date = manual is None and _PENDING_DATE.search(node["note"])
        if len(value) == 10 and not pending_date and (manual is not None or not _UNCERTAIN.search(node["note"])):
            certain.append(_Deadline(node, today, now))
        else:
            review = True
            unresolved.append(node)
            if len(value) == 5 and not pending_date:
                days = _days_until(value, today)
                if days is not None:
                    hints.append((days, node))
    certain.sort(key=lambda entry: entry.order)
    upcoming = [entry for entry in certain if entry.days >= 0]
    selected = upcoming[0] if upcoming else None
    # Once all known submission windows have closed, a later reference deadline
    # alone must not put an unsent application back at the top of the queue.
    applications = [entry for entry in certain if entry.node["kind"] == "申请"]
    pending = unresolved + [entry.node for entry in upcoming]
    if (applications and job.get("application", "未申请") in ("未申请", "准备申请")
            and all(n["kind"] == "推荐信" for n in pending)):
        selected = applications[-1]
    elif selected is None:
        # A missed scholarship or supervisor date is not proof that applications closed.
        if not review and applications:
            selected = certain[-1]
        else:
            review = True
    review_days, hint = min(hints, key=lambda pair: pair[0], default=(None, {}))
    job.update(deadline_nodes=nodes, multiple_dates=len(nodes) > 1,
               deadline_clock=selected.clock if selected else None,
               due=selected.node["date"] if selected else None,
               due_kind=selected.node["kind"] if selected else None,
               days=selected.days if selected else None,
               review_date=review, review_days=review_days,
               review_md=hint.get("date"), review_kind=hint.get("kind"))
