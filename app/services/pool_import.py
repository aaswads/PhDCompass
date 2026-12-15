"""Conservative, insert-only staging for Codex's online search results.

Evidence comes from the search runner. Only unresolved web evidence is eligible
for another search. Local identity conflicts must never trigger an external call.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import date
from difflib import SequenceMatcher
from io import BytesIO
import json
import re
import unicodedata
from urllib.parse import parse_qsl, unquote, urlsplit

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import excel_import

_COLUMNS = {
    "school": "学校", "title": "岗位名称", "description": "岗位描述", "external_id": "岗位编号",
    "country": "国家", "advisor": "导师", "direction": "研究方向", "methods": "研究方法",
    "funding": "资助", "deadline": "申请截止日期", "language": "语言要求", "url": "岗位链接",
    "score": "AI 匹配度", "reason": "AI 推荐理由", "evidence": "招生证据",
    "checked_at": "核验日期", "eligibility": "申请条件", "status": "原表状态",
    "source": "数据来源", "search_batch": "检索批次",
}
_INPUTS = tuple(k for k in _COLUMNS if k not in {"source", "search_batch"})
_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_UNKNOWN = {"", "unknown", "n/a", "na", "none", "null", "tbc", "tbd", "-", "未提供",
            "无", "待确认", "待核实", "待核", "待审核", "待复核", "待定", "待补充",
            "未列明", "未公布", "未知", "不详"}
_ROLLING = re.compile(r"rolling|until (?:the (?:post|position|vacancy) is )?filled|招满|滚动|常年受理", re.I)
_CLOSED = re.compile(
    r"已截止|已关闭|停止(?:接受|受理|申请)|名额已满|已招满|不再(?:接受|受理)|已过期|已结束招聘|"
    r"applications? (?:are |is )?(?:now )?closed|deadline (?:has )?passed|"
    r"no longer (?:open|accepting|available)|position (?:has been |is )?filled|\bexpired\b", re.I)
_STILL_OPEN = re.compile(
    r"(?<!不)受理|(?<!不)接受申请|仍可(?:申请|投递|提交)|(?:仍|正在|继续)(?:开放|招募|招聘)|"
    r"applications? (?:are |is )?(?:still |now )?open|still accepting|still open|apply now", re.I)
_CONFLICT = re.compile(
    r"(?:来源|状态|日期|截止时间|页面|说法|公告).{0,12}(?:冲突|不一致|矛盾|有分歧)|"
    r"(?:conflicting|inconsistent) (?:deadlines|sources|dates|status)", re.I)
_LEAD = re.compile(r"仅供套磁|仅有导师线索|只有导师主页|仅为导师线索|expression of interest only", re.I)
_UNVERIFIED = re.compile(
    r"待核|待确认|(?<!等)待(?:审核|复核)|待验证|未确认|未(?:能)?核实|未证实|无法确认|仅(?:供)?(?:套磁|线索|联系)|"
    r"(?:没有|未见|无|未提供|缺少|未找到)(?:明确|具体|有效|可用)?(?:申请|招生|岗位|入口|名额)|"
    r"尚未开放|未开放|未(?:明确|公布)(?:申请|招生)|不接受申请|"
    r"not (?:currently |yet )?(?:open|accepting|verified|confirmed)|"
    r"unconfirmed|unverified|no (?:current |clear )?(?:opening|vacanc|application)|"
    r"expression of interest only", re.I)
_PATH = re.compile(
    r"申请|投递|提交|报名|网申|招生|招募|招聘|开放|截止|接收|递交|寄送|发送|邮箱|录取|"
    r"apply|applicat|submit|deadline|closing date|accepting|recruit|open|vacanc|"
    r"send .{0,30}(?:cv|resume)|\S+@\S+\.\S+", re.I)


def _iso(text):
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            return date.fromisoformat(text)
        except ValueError:
            pass
    return None


def _url_key(text):
    """Reduce web links for collision detection only. Preserve original display values."""
    if not excel_import._link(text) or "\\" in text:
        return None
    try:
        url = urlsplit(text)
        if not url.hostname:
            return None
        host = url.hostname.encode("idna").decode("ascii").lower().rstrip(".").removeprefix("www.")
        if url.username is not None or url.port not in (None, 80, 443):
            return None
    except (UnicodeError, ValueError):
        return None
    if (not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*\.)+[a-z][a-z0-9-]+", host)
            or host.endswith((".localhost", ".local", ".internal"))):
        return None
    query = sorted((key.casefold(), value) for key, value in parse_qsl(url.query, keep_blank_values=True)
                   if not key.casefold().startswith("utm_")
                   and key.casefold() not in {"fbclid", "gclid", "referrer", "mc_cid"})
    return host, unquote(url.path).casefold().rstrip("/"), tuple(query)


def _normalize(candidate):
    """Restrict output to schema fields, even when a search response is malformed."""
    if not isinstance(candidate, dict):
        candidate = {}
    values, problems = {}, []
    for key in _INPUTS:
        value = candidate.get(key)
        if key == "score":
            if key not in candidate or (value is not None and
                                        (type(value) not in (int, float) or not 0 <= value <= 10)):
                problems.append(key)
                value = None
        elif (not isinstance(value, str) or _INVALID.search(value)
              or len(value.encode("utf-16-le")) > 65534):
            problems.append(key)
            value = ""
        else:
            value = value.strip()
        values[key] = value
    values["source_status"] = values.pop("status")
    for field in ("skill_checks", "screen_note"):
        note = candidate.get(field)
        if isinstance(note, str) and note and not _INVALID.search(note):
            values[field] = note[:1200]
    error = "字段缺失或格式错误　" + "、".join(problems) if problems else ""
    return values, error


def _screen(item, today):
    status, evidence = item["source_status"], item["evidence"]
    deadline, checked = _iso(item["deadline"]), _iso(item["checked_at"])
    if status == "closed" or deadline and deadline < today:
        return "expired", "已经截止或明确停止招生", False
    if status == "excluded":
        return "review", "不符合明确的检索条件", False
    if status == "lead" or _LEAD.search(evidence):
        return "review", "仅有招生线索，没有正式申请路径", False
    if status not in ("open", "uncertain") or any(
            item[k].casefold() in _UNKNOWN for k in ("title", "school")):
        return "review", "学校、岗位名称或招生状态无效", False
    if checked is None or checked > today:
        return "review", "核验日期无效或晚于今天", False
    url = _url_key(item["url"])
    if not url or not (url[1] or url[2]) or len(item["url"]) > 2079:
        return "review", "缺少有效的岗位详情链接", False
    if not deadline and item["deadline"] not in ("rolling", "unknown"):
        return "review", "截止日期格式无效", False
    closed = _CLOSED.search(evidence)
    if _CONFLICT.search(evidence) or closed and _STILL_OPEN.search(_CLOSED.sub("", evidence)):
        return "review", "来源对截止日期或受理状态的说明不一致", True
    if closed:
        return "expired", "来源明确显示停止招生", False
    if status == "uncertain" and item.get("screen_note"):
        return "review", item["screen_note"], True
    if checked < today:
        return "review", "来源核验日期早于本次检索", True
    if (status == "uncertain" or _UNVERIFIED.search(evidence)
            or not (_PATH.search(evidence) or _ROLLING.search(evidence))):
        return "review", "现有证据不足以证明岗位正在受理申请", True
    if not deadline:
        if item["deadline"] == "unknown":
            return "review", "尚未找到完整的截止日期", True
        if not _ROLLING.search(evidence):
            return "review", "缺少滚动受理或招满即止的证据", True
    return "new", "岗位通过新增校验", False


def _key(text):
    return re.sub(r"[\W_]+", "", excel_import._norm(text))


def _schools(text):
    text = unicodedata.normalize("NFKC", excel_import.SCHOOL_RE.sub("", text or ""))
    parts = re.split(r"[\n()|/;]", text)
    return frozenset(_key(re.sub(r"(?i)^the\s+", "", s.strip())) for s in [text, *parts] if _key(s))


# Preserve full token boundaries. A match on "4156" inside "14156", "JP-4156",
# an intake year or a date must not merge unrelated vacancies on the same page.
_CODE = re.compile(r"[a-z0-9]+(?:[./_-][a-z0-9]+)*")
_LABEL = re.compile(
    r"^(?:岗位编号|项目编号|职位编号|编号|(?:job|vacancy|position|project)\s*(?:id|code|no\.?|number)|"
    r"ref(?:erence)?(?:\s*(?:no\.?|number))?)\s*[:#]?\s+|^(?:编号|ref|id|job id|岗位编号)[:#]\s*")


def _code_text(text):
    return re.sub("[‐‑‒–—−]", "-", excel_import._norm(text))


def _title_codes(title):
    return frozenset(token for token in _CODE.findall(_code_text(title))
                     if len(token) >= 4 and re.search(r"\d", token)
                     and not re.fullmatch(r"(?:19|20)\d{2}(?:[-./]\d{1,4}){0,2}", token))


def _topics(title, advisor):
    """An imported title may contain a supervisor prefix and a second language."""
    title = excel_import._norm(title)
    parts = re.split(r"\||\s+/\s+", title)
    parts += [re.sub(r"\([^()]+\)$", "", part) for part in parts]
    parts.extend(re.findall(r"\(([^()]+)\)", title))
    return frozenset(key for text in parts if (key := _key(text)) and len(key) >= 6
                     and key not in advisor and not _title_codes(text))


def _site(host):
    # Only for matching records. Never broaden URL validation or source checks.
    return re.sub(r"^(?:cdn|jobs|careers|www\d+)\.(?=[^.]+\.)", "", host)


@dataclass(frozen=True)
class _Identity:
    schools: frozenset
    title: str
    number: str
    title_codes: frozenset
    url: tuple | None
    advisor: str
    topics: frozenset

    @classmethod
    def of(cls, item):
        number = _LABEL.sub("", _code_text(str(item.get("external_id") or ""))).strip("# ")
        advisor = excel_import._norm(item.get("advisor"))
        advisor = "" if advisor in _UNKNOWN else _key(re.sub(r"\b(?:prof(?:essor)?|dr)\.?\s+", "", advisor))
        title = item.get("title")
        return cls(_schools(item.get("school")), _key(title),
                   "" if number in _UNKNOWN else number,
                   _title_codes(title), _url_key(item.get("url")), advisor, _topics(title, advisor))

    def shared_codes(self, other):
        common = (self.title_codes | {self.number}) & (other.title_codes | {other.number})
        return common - {""}

    def conflicting_codes(self, other):
        if self.number and other.number and self.number != other.number:
            return True
        if self.title_codes and other.title_codes and self.title_codes.isdisjoint(other.title_codes):
            return True
        return bool((self.number or self.title_codes) and (other.number or other.title_codes)
                    and not self.shared_codes(other))

    def alternate_title(self, other):
        # A shared subtitle, such as a programme or a supervisor name, is not enough.
        return self.title in other.topics or other.title in self.topics

    def similar_title(self, other):
        if min(len(self.title), len(other.title)) < 8:
            return False
        a, b = self.title[:512], other.title[:512]
        if min(len(a), len(b)) * 2 < .9 * (len(a) + len(b)):
            return False
        return SequenceMatcher(None, a, b).ratio() >= .9

    def same_detail(self, other):
        if not (self.url and other.url and self.url[1:] == other.url[1:] and (self.url[1] or self.url[2])):
            return False
        return (_site(self.url[0]) == _site(other.url[0])
                or bool(self.schools & other.schools and len(self.url[1]) >= 16))

    def match(self, other):
        school = bool(self.schools & other.schools)
        title = bool(self.title and self.title == other.title)
        same_url = bool(self.url and self.url == other.url)
        same_number = bool(self.number and self.number == other.number)
        detail = self.same_detail(other)
        advisor = bool(self.advisor and self.advisor == other.advisor)
        if self.conflicting_codes(other):
            if same_url or detail or school and (title or same_number):
                return "review", "同一链接或同校同名岗位出现不同编号"
            return None
        if school and same_url and (
                self.number in other.title_codes or other.number in self.title_codes
                or (not self.number and not other.number and self.title_codes & other.title_codes)):
            return "duplicate", "学校、详情链接和标题中的完整项目编号一致"
        if school and (title or same_number):
            return "duplicate", "已有同校同名岗位或相同岗位编号"
        if detail and (title or self.shared_codes(other)):
            return "duplicate", "详情路径相同且岗位名称或完整项目编号一致"
        if detail and advisor:
            return "review", "详情路径和导师一致，课题名称不同"
        if (school or advisor) and (self.alternate_title(other) or self.shared_codes(other)):
            return "review", "学校或导师相同，课题名称或项目编号有重合"
        if same_url:
            return ("duplicate", "相同链接和岗位名称") if title else ("review", "共用招生链接，课题可能不同")
        if detail:
            return "review", "不同域名下的详情路径相同"
        if same_number:
            return "review", "编号相同但学校不同"
        if title and len(self.title) >= 18:
            return "review", "已有同名课题，学校名称不同"
        if school and self.similar_title(other):
            return "review", "同校课题标题相近"
        return None


def _local_match(identity, existing):
    """An exact match outranks a weaker collision on a shared prospectus."""
    weak = None
    for job_id, state, old in existing:
        if match := identity.match(old):
            result = (match[0], f"{match[1]}，见岗位 #{job_id}", state)
            if match[0] == "duplicate":
                return result
            weak = weak or result
    return weak


def preview(db, candidates, batch, today):
    """Read-only review against every job, including archived jobs, and this batch."""
    if not isinstance(candidates, list):
        raise ValueError("候选结果应为列表")
    existing = [(row["id"], row["state"], _Identity.of(json.loads(row["data"])))
                for row in db.execute("SELECT id,state,data FROM jobs ORDER BY id")]
    items, incoming = [], []
    for i, candidate in enumerate(candidates):
        item, error = _normalize(candidate)
        identity = _Identity.of(item)
        local = _local_match(identity, existing)
        if local and local[0] == "duplicate":
            status, message, item["existing_state"] = local
            recheck = False
        elif error:
            status, message, recheck = "review", error, False
        else:
            status, message, recheck = _screen(item, today)
            if local and status != "expired":
                status, message, recheck = local[0], local[1], False
        item.update(index=i, status=status, message=message, recheck=recheck)
        items.append(item)
        if status != "new":
            continue
        for index, sibling in incoming:
            if match := identity.match(sibling):
                web_conflict = match[0] == "duplicate" and items[index]["deadline"] != item["deadline"]
                if web_conflict:
                    match = ("review", "同批次同一岗位出现不同截止日期")
                elif match[0] == "duplicate" and identity.title != sibling.title:
                    match = ("review", "同批次相同编号对应不同标题")
                item.update(status=match[0], message=f"{match[1]}，见本批第 {index+1} 条",
                            recheck=web_conflict)
                if match[0] == "review":
                    items[index].update(status="review", message=f"{match[1]}，见本批第 {i+1} 条",
                                        recheck=web_conflict)
                break
        else:
            incoming.append((i, identity))
    totals = Counter(item["status"] for item in items)
    return {"items": items, "counts": {s: totals[s] for s in ("new", "duplicate", "review", "expired")}}


def workbook(candidates, batch):
    """Serialize a prefiltered subset in memory. Never interpret cell text as formulas."""
    book = Workbook()
    ws = book.active
    ws.title = "新增岗位"
    ws.freeze_panes = "C2"
    ws.sheet_view.showGridLines = False
    widths = {"school": 36, "title": 55, "description": 65, "reason": 48, "url": 50,
              "evidence": 55, "eligibility": 45, "search_batch": 34, "funding": 40, "skill_checks": 55}
    columns = dict(_COLUMNS)
    if any(isinstance(c, dict) and c.get("skill_checks") for c in candidates):
        columns["skill_checks"] = "联合核验"
    for column, (key, title) in enumerate(columns.items(), 1):
        ws.column_dimensions[get_column_letter(column)].width = widths.get(key, 24)
        cell = ws.cell(1, column, title)
        cell.font = Font(name="Helvetica Neue", size=10, bold=True)
        cell.fill = PatternFill("solid", fgColor="F2F2F2")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for row, candidate in enumerate(candidates, 2):
        values = dict(candidate)
        if values.get("status") == "new":
            values["status"] = values.get("source_status")
        item, error = _normalize(values)
        if error or item["source_status"] != "open":
            raise ValueError(error or "只允许导出确认开放的新增岗位")
        item.update(status=item["source_status"], source="Codex", search_batch=batch)
        for column, key in enumerate(columns, 1):
            value = item.get(key, "")
            cell = ws.cell(row, column, value)
            if isinstance(value, str):
                cell.data_type = "s"
            cell.font = Font(name="Helvetica Neue", size=10)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            if key == "url" and _url_key(value):
                cell.hyperlink = value
                cell.font = Font(name="Helvetica Neue", size=10, color="0563C1", underline="single")
    ws.auto_filter.ref = ws.dimensions
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def commit(db, candidates, batch, today, indices):
    """Re-screen the original response within the caller's write transaction."""
    if (not isinstance(indices, list) or not indices or
            any(type(i) is not int or not 0 <= i < len(candidates) for i in indices)
            or len(set(indices)) != len(indices)):
        raise ValueError("候选序号无效或重复")
    items = preview(db, candidates, batch, today)["items"]
    selected = [items[i] for i in indices]
    if any(item["status"] != "new" for item in selected):
        raise ValueError("候选中存在重复、过期或未通过核验的岗位，已停止本次入库")
    content = workbook(selected, batch)

    def check(report):
        if (report["new"] != len(selected) or report["updated"] or report["duplicate"]
                or report["skipped"] or report["conflicts"] or report["warnings"]):
            raise ValueError("检测到岗位冲突或格式变化，已取消本次新增")

    filename = f"{batch}.xlsx"
    check(excel_import.run(db, content, filename))
    result = excel_import.run(db, content, filename, commit=True)
    check(result)
    return result
