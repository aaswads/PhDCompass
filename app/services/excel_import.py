"""Read XLSX in memory. A dry run and a commit use the same matching logic."""
from collections import Counter, defaultdict
from datetime import date, datetime
from difflib import SequenceMatcher
from hashlib import sha256
from io import BytesIO
import json
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit
from zipfile import ZipFile

from openpyxl import load_workbook

from app.database import dump, now


# The first alias is the human-readable label in the mapping editor.
ALIASES = {
    "school": ("学校", "学校（含QS）", "学校名称", "学校 / 机构", "大学", "院校", "university", "institution"),
    "qs": ("QS 综合排名", "QS排名", "QS rank"),
    "subject_rank": ("学科排名", "相关学科排名", "subject ranking"),
    "title": ("岗位名称", "岗位", "项目名称", "博士机会", "职位名称", "job title", "position"),
    "description": ("岗位描述", "描述", "简介", "研究内容", "abstract", "summary"),
    "external_id": ("岗位编号", "岗位ID", "职位编号", "项目编号", "job id", "vacancy id", "reference number"),
    "advisor": ("导师", "导师／项目联系人", "导师及研究团队", "导师姓名", "研究团队", "supervisor", "PI"),
    "topics": ("近期研究议题／问题", "研究议题"),
    "background": ("相关研究背景", "研究背景"),
    "direction": ("研究方向", "领域", "research area"),
    "methods": ("研究方法", "方法", "method"),
    "country": ("国家", "国家及地区", "国家/地区"),
    "region": ("所在地区", "地区", "城市", "location"),
    "deadline": ("申请截止日期", "申请截止", "截止日期", "DDL", "application deadline"),
    "funding": ("资助", "是否全奖/带薪", "资助类型", "资金", "奖学金", "funding type"),
    "salary": ("薪资", "薪资或奖学金", "stipend"),
    "fee": ("申请费用", "申请费"),
    "language": ("语言要求", "英语要求"),
    "url": ("岗位链接", "官方链接", "官方岗位链接", "申请链接", "网址", "链接", "link"),
    "score": ("AI 匹配度", "研究匹配/10", "初始匹配度", "匹配度", "AI初始匹配度", "AI match score"),
    "reason": ("AI 推荐理由", "推荐理由", "AI reason"),
    "source": ("数据来源", "来源", "检索来源", "检索工具"),
    "search_batch": ("检索批次", "批次", "batch"),
    "source_status": ("原表状态", "当前申请情况", "状态", "申请状态", "status"),
    "source_note": ("原表备注", "备注", "notes"),
    "tags": ("标签", "AI标签"),
}
DETAIL_SHEETS = {"chance", "已申请", "低优先级", "已归档"}
DATE_RE = re.compile(r"(?<!\d)(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})(?!\d)")
SCHOOL_RE = re.compile(r"(?:^|\s+)QS\s*(?P<year>20\d{2})?\s*[:：]?\s*(?P<rank>.+)$", re.I)
SOURCE_RE = re.compile(r"(?i)\b(?:PhD\s*(?:Compass|Radar)|Euro\s*PhD)\b")
WEB_RE = re.compile(r"^https?://[^\s<>]+$", re.I)
COUNTRY_RE = re.compile(
    r"^(中国香港|中国澳门|中国台湾|香港|中国|英国|美国|加拿大|澳大利亚|澳洲|新加坡|比利时|荷兰|"
    r"芬兰|挪威|瑞典|丹麦|瑞士|奥地利|德国|法国|爱沙尼亚|斯洛文尼亚|意大利|爱尔兰|韩国|卢森堡)"
)
COUNTRY_ALIASES = {
    "香港": "中国香港", "Hong Kong": "中国香港", "澳洲": "澳大利亚", "United States": "美国",
    "Canada": "加拿大", "Germany": "德国", "Denmark": "丹麦",
}


def _norm(text):
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def _header(text):
    return _norm(text).replace(" ", "").replace("_", "")


def _mapping(headers, overrides):
    lookup = {_header(h): h for h in reversed(headers) if h}
    result = {}
    for key, aliases in ALIASES.items():
        guess = next((lookup[_header(a)] for a in (*aliases, key) if _header(a) in lookup), "")
        choice = overrides.get(key, guess)
        result[key] = choice if not choice or choice in headers else guess
    return result


def _value(value):
    if isinstance(value, datetime) and value.time() == datetime.min.time():
        return value.date().isoformat()
    if isinstance(value, (str, int, float, type(None))):
        return value
    return str(value)


def _link(value):
    """Only ordinary HTTP(S) links can be shown as clickable links."""
    value = str(value or "").strip()
    if WEB_RE.fullmatch(value):
        try:
            if urlsplit(value).hostname:
                return value
        except ValueError:
            pass
    return ""


def _url_key(url):
    if not _link(url):
        return ""
    parts = urlsplit(url)
    params = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
              if not k.casefold().startswith("utm_")]
    # Preserve fragments: #page=14 and #page=15 can point to different projects.
    return (parts.netloc.casefold(), parts.path.rstrip("/"), urlencode(params), parts.fragment)


def _dates(text):
    dates = []
    for parts in DATE_RE.findall(text):
        try:
            iso = date(*map(int, parts)).isoformat()
        except ValueError:
            continue
        if iso not in dates:
            dates.append(iso)
    return dates


def _parse_score(value):
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:/\s*10|分|(%))?", value)
    if not match:
        return None
    number = float(match[1]) / (10 if match[2] else 1)
    return number if 0 <= number <= 10 else None


def _country(location):
    line = location.split("\n")[0].split("；")[0].strip()
    match = COUNTRY_RE.match(line)
    if match:
        return COUNTRY_ALIASES.get(match[1], match[1])
    last = line.split(",")[-1].strip()
    if last in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[last]
    # A location without a country, e.g. just a city, is not a known country.
    return re.split("[·｜，]", line)[0] if re.search("[·｜，]", line) else ""


def _parse_record(sheet, row, raw, links, mapping, warnings, percent_score):
    data = {key: str(raw[col]).strip() if raw.get(col) is not None else ""
            for key, col in mapping.items()}
    data.update(sheet=sheet, row=row, raw=raw, links=links)
    key = f"{sheet}!{row}"
    data["url"] = links.get(mapping["url"]) or _link(data["url"])
    if not data["title"] and data["description"]:
        title, _, body = data["description"].partition("\n")
        data.update(title=title.strip(), description=body.strip())
    if not data["title"]:
        warnings.append(f"{key} 缺少岗位名称和描述，已跳过")
        return None
    data["qs_year"] = ""
    rank = SCHOOL_RE.search(data["school"])
    if rank:
        data["school"] = data["school"][:rank.start()].strip()
        data["qs"] = data["qs"] or rank["rank"].strip()
        data["qs_year"] = rank["year"] or ""
    if not (data["school"] or data["url"] or data["external_id"]):
        warnings.append(f"{key} 缺少学校、链接和岗位编号，已跳过")
        return None
    data["country"] = data["country"] or _country(data["region"])
    score = _parse_score(str(raw[mapping["score"]] * 10) if percent_score else data["score"])
    if data["score"] and score is None:
        warnings.append(f"{key} 匹配度无法按 10 分制识别，保留原文")
    data["score"] = score
    deadlines = _dates(data["deadline"])
    data.update(deadline_text=data["deadline"], deadlines=deadlines,
                deadline=deadlines[0] if deadlines else None)
    if not data["source"]:
        tools = dict.fromkeys(SOURCE_RE.findall(data["source_note"].split("。")[0]))
        data["source"] = "、".join(tools)
    return data


def _find_headers(sheet, overrides):
    best = (0, 0, [])
    for i, row in enumerate(sheet.iter_rows(max_row=min(20, sheet.max_row)), 1):
        headers = [str(c.value).strip() if c.value is not None else "" for c in row]
        if not any(headers):
            continue
        mapping = _mapping(headers, overrides)
        score = sum(bool(col) for col in mapping.values())
        # A single value ("学校", "AI", "导师"...) in a data row may happen
        # to look like a heading. Keep the first row unless there is evidence.
        if not best[1] or (score >= 2 and score > best[0]):
            best = (score, i, headers)
    _, row_number, headers = best
    unique = []
    for index, name in enumerate(headers, 1):
        name = name or f"列 {index}"
        candidate, n = name, 1
        while candidate in unique:
            n += 1
            candidate = f"{name} ({n})"
        unique.append(candidate)
    return row_number, unique


def _read_book(content):
    try:
        with ZipFile(BytesIO(content)) as archive:
            files = archive.infolist()
            if len(files) > 2000 or sum(f.file_size for f in files) > 64 * 1024**2:
                raise ValueError("工作簿解压后过大，请分成多个文件")
            for entry in files:
                if entry.filename.endswith((".xml", ".rels")):
                    xml = archive.read(entry)
                    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
                        raise ValueError("工作簿含不支持的 XML 声明")
        return load_workbook(BytesIO(content), keep_links=False, data_only=False)
    except ValueError as exc:
        if str(exc).startswith("工作簿"):
            raise
        raise ValueError("无法读取工作簿，请另存为有效的 XLSX 文件") from exc
    except Exception as exc:
        raise ValueError("无法读取工作簿，请检查 XLSX 格式、加密和文件完整性") from exc


def _records(content, overrides, report):
    wb = _read_book(content)
    records = []
    try:
        for sheet in wb:
            if sheet.title == "按校查看" and DETAIL_SHEETS.intersection(wb.sheetnames):
                report["ignored"].append(sheet.title)
                continue
            if sheet.max_column > 500 or sheet.max_row * sheet.max_column > 1_000_000:
                raise ValueError(f"表「{sheet.title}」范围过大，请移除多余的行列或分表")
            header_row, headers = _find_headers(sheet, overrides)
            report["headers"].extend(h for h in headers if h not in report["headers"])
            mapping = _mapping(headers, overrides)
            if not mapping["description"] and not mapping["title"]:
                report["ignored"].append(sheet.title)
                continue
            report["sheets"][sheet.title] = 0
            for i, row in enumerate(sheet.iter_rows(min_row=header_row + 1), header_row + 1):
                if not any(c.value is not None or c.hyperlink for c in row):
                    continue
                report["sheets"][sheet.title] += 1
                report["total"] += 1
                raw, links, percent_score = {}, {}, False
                for header, cell in zip(headers, row):
                    raw[header] = _value(cell.value)
                    if header == mapping["score"] and isinstance(cell.value, (float, int)):
                        percent_score = "%" in cell.number_format
                    url = _link(cell.hyperlink.target) if cell.hyperlink else _link(cell.value)
                    if cell.data_type == "f":
                        # Never run incoming formulas. Literal hyperlinks have a safe URL to extract.
                        formula = re.match(r'^=HYPERLINK\(\s*"([^"]+)"', str(cell.value), re.I)
                        url = _link(formula[1]) if formula else ""
                        if not url:
                            report["warnings"].append(f"{sheet.title}!{cell.coordinate} 公式仅保留文本")
                    if url:
                        links[header] = url
                data = _parse_record(sheet.title, i, raw, links, mapping, report["warnings"], percent_score)
                if data:
                    records.append((data, mapping))
                else:
                    report["skipped"] += 1
    finally:
        wb.close()
    if any(col and col not in report["headers"] for col in overrides.values()):
        raise ValueError("选择的映射列不存在，请重新预览")
    report["mapping"] = _mapping(report["headers"], overrides)
    if not records:
        report["warnings"].append("没有可用的岗位记录，请检查列映射。需提供名称或描述，以及学校、链接或岗位编号之一")
    return records


def _keys(data):
    school, title = _norm(data.get("school")), _norm(data.get("title"))
    number = _norm(data.get("external_id"))
    return (school, title), _url_key(data.get("url")), (school, number) if number else None


class _Index:
    """Compare against the previous database, never auto-merge sibling projects by link."""
    def __init__(self, db):
        self.data = {}
        self.urls = defaultdict(set)
        self.codes = defaultdict(set)
        self.names = defaultdict(set)
        self.by_school = defaultdict(set)
        for row in db.execute("SELECT id, data FROM jobs"):
            job_id = row["id"]
            data = self.data[job_id] = json.loads(row["data"])
            name, url, number = _keys(data)
            if name[0]:
                self.names[name].add(job_id)
                self.by_school[name[0]].add(job_id)
            if url:
                self.urls[url].add(job_id)
            if number:
                self.codes[number].add(job_id)

    def resolve(self, keys, shared):
        name, url, number = keys
        names, urls, codes = self.names[name], self.urls[url], self.codes[number]
        if len(codes) > 1:
            identified = codes & names & urls or codes & names or codes & urls
            if len(identified) == 1:
                return next(iter(identified)), set()
        if len(codes) == 1 and (not urls or codes & urls) and (not names or codes & names):
            return next(iter(codes)), set()
        strong = (names & urls) or names or urls
        if len(strong) == 1 and not codes:
            target = next(iter(strong))
            old_name, old_url, old_number = _keys(self.data[target])
            same_id = not number or not old_number or number == old_number
            same_url = not url or not old_url or url == old_url
            if same_id and same_url:
                if name == old_name or (not name[0] and name[1] == old_name[1]):
                    return target, set()
                if urls and not shared and name[0] == old_name[0]:
                    if SequenceMatcher(None, name[1], old_name[1]).ratio() >= .92:
                        return target, set()
        if names or urls or codes:
            return None, names | urls | codes
        if not (url or number) and len(name[1]) >= 6:
            similar = {j for j in self.by_school[name[0]]
                       if SequenceMatcher(None, name[1], _norm(self.data[j]["title"])).ratio() >= .88}
            return None, similar
        return None, set()


def _merge(old, new, mapping):
    # A narrow update file may supply only a title and a deadline. Retain absent fields.
    result = {**old, **new}
    for key, column in mapping.items():
        if not column and not new[key] and key in old:
            result[key] = old[key]
    if not mapping["deadline"]:
        for key in ("deadlines", "deadline_text"):
            if key in old:
                result[key] = old[key]
    if not new["qs_year"] and not mapping["qs"]:
        result["qs_year"] = old.get("qs_year", "")
    result["raw"] = {**old.get("raw", {}), **new["raw"]}
    result["links"] = {k: v for k, v in old.get("links", {}).items() if k not in new["raw"]}
    result["links"].update(new["links"])
    return result


def _initial_state(data):
    sheet, status = data["sheet"], data["source_status"]
    if sheet == "已归档" or status.startswith(("已归档", "不合适", "已收到拒信", "已放弃")):
        for prefix, label in (("已收到拒信", "已收到拒信"), ("已放弃", "放弃申请"),
                              ("未申请", "未申请"), ("已申请", "已申请")):
            if status.startswith(prefix):
                return "archived", label
        return "archived", "待核实"
    if sheet == "已申请" or status.startswith(("已申请", "已提交")):
        return "shortlist", "已申请"
    return "pending", "未申请"


def _commit(db, filename, report, changes):
    from app.services.actions import auto_tag
    timestamp = now()
    summary = {k: v for k, v in report.items() if k not in {"headers", "samples", "conflicts", "batch_id"}}
    batch_id = db.execute(
        "INSERT INTO batches(filename, created_at, report) VALUES(?,?,?)",
        (filename, timestamp, dump(summary)),
    ).lastrowid
    report["batch_id"] = batch_id
    for job_id, data in changes:
        state, application = _initial_state(data)
        if job_id is None:
            job_id = db.execute(
                "INSERT INTO jobs(data,batch_id,created_at,updated_at,state,application) VALUES(?,?,?,?,?,?)",
                (dump(data), batch_id, timestamp, timestamp, state, application),
            ).lastrowid
        else:
            db.execute(
                """UPDATE jobs SET data=?, batch_id=?, updated_at=?,
                   state=CASE WHEN touched=0 AND favorite=0 AND ? THEN ? ELSE state END,
                   application=CASE WHEN touched=0 AND ? THEN ? ELSE application END
                   WHERE id=?""",
                (dump(data), batch_id, timestamp,
                 data["sheet"] in DETAIL_SHEETS or state != "pending", state,
                 data["sheet"] in DETAIL_SHEETS or state != "pending", application, job_id),
            )
        auto_tag(db, job_id, data)


def run(db, content: bytes, filename: str, mapping=None, choices=None, commit=False) -> dict:
    """Preview or apply a single batch. Caller owns the transaction and connection."""
    mapping = {} if mapping is None else mapping
    choices = {} if choices is None else choices
    if not isinstance(mapping, dict) or any(k not in ALIASES or not isinstance(v, str)
                                            for k, v in mapping.items()):
        raise ValueError("列映射格式不正确")
    if not isinstance(choices, dict):
        raise ValueError("重复岗位选择格式不正确")
    report = {
        "total": 0, "new": 0, "updated": 0, "duplicate": 0, "skipped": 0, "batch_id": None,
        "sheets": {}, "ignored": [], "headers": [], "fields": {k: v[0] for k, v in ALIASES.items()},
        "samples": [], "conflicts": [], "warnings": [], "choices": {}, "sha256": sha256(content).hexdigest(),
    }
    records = _records(content, mapping, report)
    if commit and not records:
        raise ValueError(report["warnings"][-1])
    index = _Index(db)
    urls = Counter(_url_key(data["url"]) for data, _ in records)
    seen, numbers, changed, changes = set(), {}, set(), []
    for data, columns in records:
        key = f'{data["sheet"]}!{data["row"]}'
        identity = _keys(data)
        name, url, number = identity
        if len(report["samples"]) < 5:
            report["samples"].append(data)
        if identity in seen:
            report["duplicate"] += 1
            continue
        seen.add(identity)
        job_id, possible = index.resolve(identity, shared=urls[url] > 1)
        # A recycled position number must not silently discard a different project.
        sibling = numbers.get(number)
        if number:
            numbers.setdefault(number, {"key": key, "title": data["title"], "url": data["url"]})
        if sibling and job_id is not None and len(index.codes[number]) <= 1:
            possible, job_id = {job_id}, None
        if job_id in changed:
            possible = {job_id}
            job_id = None
        if possible or (sibling and job_id is None):
            decision = str(choices.get(key, ""))
            candidates = possible - changed
            if decision == "skip":
                report["skipped"] += 1
                report["choices"][key] = decision
                continue
            if decision in {str(i) for i in candidates}:
                job_id = int(decision)
            elif decision != "new":
                report["conflicts"].append({
                    "key": key, "sibling": sibling, **{k: data[k] for k in ("title", "school", "url")},
                    "candidates": [
                        {"id": i, **{k: index.data[i].get(k, "") for k in ("title", "school", "url")}}
                        for i in sorted(candidates)
                    ],
                })
                continue
            report["choices"][key] = decision
        if job_id is None:
            report["new"] += 1
        else:
            old = index.data[job_id]
            data = _merge(old, data, columns)
            if {**old, "row": data["row"]} == data:
                report["duplicate"] += 1
                continue
            changed.add(job_id)
            report["updated"] += 1
        changes.append((job_id, data))
    if commit:
        if report["conflicts"]:
            raise ValueError("请先确认所有疑似重复岗位，或重新预览已变化的数据")
        _commit(db, filename, report, changes)
    return report
