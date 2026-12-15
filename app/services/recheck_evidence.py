"""Evidence for a single, bounded web check of existing public vacancies."""
import json
import re
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlsplit

from . import codex_runner as runner, pool_import as gate
from .timezones import BEIJING, deadline_clock, validate_clock

# A spreadsheet link may contain a session, contact address or tracking ID.
# Never forward a fragment or an unrecognised query parameter to the runner.
_PUBLIC_QUERY = re.compile(r'(?i)(?:job|vacancy|position|posting|project|requisition|offer|ad)?_?id|job|ref|lang|locale|jid|jobno|jobnumber|p_job_id')
_ID_FIELDS = ('school', 'title', 'external_id')
_DETAILS = ('department', 'funding', 'language', 'eligibility', 'international', 'advisor',
            'materials', 'route', 'evidence')
_PENDING = re.compile(r'(?<!等)待(?:确认|核|审|验证|定|复核|补|查|公布|更新)|\b(?:pending|tbd|tbc)\b', re.I)
_INACCESSIBLE = re.compile(
    r'无法(?:打开|访问|加载|判断)|未(?:能|见|显示|明确)|页面(?:失效|不存在)|链接失效|'
    r'仅(?:有|见)搜索摘要|\b(?:403|404|410)\b|access denied|not found|unavailable', re.I)


def _public_url(value):
    if not value or len(value) > 2079 or not gate._url_key(value):
        return ''
    parts = urlsplit(value)
    query = [(k, v) for k, v in parse_qsl(parts.query) if _PUBLIC_QUERY.fullmatch(k)
             and re.fullmatch(r'[\w.-]{1,100}', v)]
    return parts._replace(query=urlencode(query), fragment='').geturl()


def _text(value):
    if not isinstance(value, str) or gate._INVALID.search(value) or _PENDING.search(value):
        return ''
    return runner._detail(value)


def public_job(job):
    return {**{k: _text(job.get(k))[:500] for k in _ID_FIELDS},
            'url': _public_url(_text(job.get('url')))}


def _schema():
    spec = runner.schema(skills=True)
    fields = spec['properties']['candidates']['items']['properties']
    for name in ('international', 'materials', 'timezone', 'time'):
        fields[name] = {'type': 'string'}
    spec['properties']['candidates']['items'] = runner._object(fields)
    return spec


def _prompt(entries, rules):
    guidance = runner._guidance({'mode': 'skills', '_skill_rules': rules})
    return f"""{runner._instructions()}{guidance}
本轮仅复核下方指定的存量岗位，每个岗位只核对其公开公告和直接关联的官方页面，禁止新增、替换、扩展检索或匹配个人资料。
按输入顺序在 candidates 中各返回一条。确认同一院校、同一岗位和同一批次后原样复制 school、title。
external_id 填实际看到的岗位编号。岗位不一致、网址失效、页面不可访或只见检索摘要时，status 用 uncertain、url 留空，禁止据此推断已关闭。
仅在页面明确已关闭、已招满或明确标出已过的申请截止日期时填 closed。在 evidence 中明确写出“已关闭”“已截止”或“已招满”等公告依据。
仍在受理时 evidence 明写“正在接受申请”，写明正式申请日期 YYYY-MM-DD、时间和时区（按公告原文），不要混入其他日期。
time 只填公告明确的当地截止时刻 HH:MM（24 小时制），timezone 只填公告明确、可唯一对应的 IANA 时区或 UTC 偏移（如 Europe/Amsterdam、UTC+08:00），不可猜测或用校址推算。若填写时区，evidence 中另附与 timezone 相同的标识。
international 仅写国际生的申请及学费资助限制，materials 写公告明确列出的材料、规格与推荐信要求，advisor 写具体导师及联系要求。
eligibility 写学历、专业背景、毕业时间等硬条件，language 写语言要求及豁免条件。route 写申请入口与步骤。
不确定的文字或时间字段留空。无个人偏好，score 填 null，reason 及无关字段留空，不估算个人资格。
{json.dumps(entries, ensure_ascii=False)}"""


def _same_job(original, item):
    before, after = gate._Identity.of(original), gate._Identity.of(item)
    if not (before.schools & after.schools and before.title and before.title == after.title):
        return False
    if before.conflicting_codes(after):
        return False
    if before.number:
        return before.number == after.number
    return bool(before.url and before.url == after.url)


def _observation(original, item, opened, now):
    """Closed as well as open claims require the actual vacancy and authority visits."""
    if not isinstance(item, dict) or not isinstance(item.get('assessment'), dict):
        return None, '缺少结构化的来源信息'
    data = item['assessment']
    details = {k: _text(data.get(k) if k in ('department', 'route') else item.get(k))[:1000]
               for k in _DETAILS}
    checked = gate._iso(_text(item.get('checked_at')))
    if checked != now.date():
        return None, '核验日期与本次任务不符'
    url, authority = _text(item.get('url')), _text(data.get('authority_url'))
    key, origin = gate._url_key(url), gate._url_key(authority)
    if not (key and (key[1] or key[2]) and key in opened and origin in opened):
        return None, '未能对应到本轮实际打开的岗位详情和官方依据'
    if (_public_url(url) != url or _public_url(authority) != authority):
        return None, '来源链接含非公开或无法识别的参数'
    if not ((data.get('source') == 'official' and key == origin) or
            (data.get('source') == 'designated' and key != origin and (origin[1] or origin[2]))):
        return None, '未能证实官方来源或招聘平台授权'
    if not _same_job(original, {**{k: _text(item.get(k)) for k in _ID_FIELDS}, 'url': url}):
        return None, '学校、岗位标题、编号或原公告无法匹配'
    evidence = details['evidence']
    if (not evidence or gate._CONFLICT.search(evidence) or gate._UNVERIFIED.search(evidence)
            or _INACCESSIBLE.search(evidence)):
        return None, '公告证据不足或存在冲突'
    closed = gate._CLOSED.search(evidence)
    accepting = gate._STILL_OPEN.search(gate._CLOSED.sub('', evidence))
    status = item.get('status')
    if (closed and accepting) or bool(closed) != (status == 'closed'):
        return None, '公告没有一致的停止招生依据'
    deadline = _text(item.get('deadline'))
    fixed = gate._iso(deadline)
    if fixed:
        if set(re.findall(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)', evidence)) != {deadline}:
            deadline = ''
    elif deadline != 'rolling' or not gate._ROLLING.search(evidence):
        deadline = ''
    time = _text(item.get('time'))
    zone = _text(item.get('timezone'))
    if not (deadline and fixed and re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', time)
            and time in evidence and zone and len(zone) <= 64
            and re.search(r'(?<![a-zA-Z_])' + re.escape(zone) + r'(?![a-zA-Z0-9_+-])', evidence)):
        time = ''
    try:
        zone = validate_clock(deadline, time, zone).get('timezone', '')
    except ValueError:
        time = zone = ''
    clock = deadline_clock(dict(date=deadline, time=time, timezone=zone), now)
    expired = clock['expired'] if clock else fixed and fixed < now.date()
    if status == 'closed':
        if (fixed and not expired or deadline == 'rolling') and not re.search(
                r'已招满|名额已满|已关闭|停止接受申请|position (?:is |has been )?filled', evidence, re.I):
            return None, '停止招生与公告日期不一致'
    elif not (status == 'open' and accepting and details['route'] and deadline
              and not expired and data.get('hard_check') == 'pass'
              and data.get('kind') in runner._KINDS and data['kind'] != 'signal'):
        status = 'uncertain'
        if not deadline and not any(v for k, v in details.items() if k != 'evidence'):
            return None, '公告未能提供可采信的岗位信息'
    funding = data.get('funding_type')
    if funding not in runner._FUNDING or not details['funding']:
        funding = 'unknown'
    return dict(**details, school=original['school'], title=original['title'],
                status=status, deadline=deadline, time=time, timezone=zone, funding_type=funding,
                checked_at=checked.isoformat(), url=url, authority_url=authority), ''


def verify(entries, rules, cancel, progress):
    def parse(text, opened, count):
        if not count:
            raise ValueError('未收到联网检索记录，未采用本次回答。')
        try:
            result = json.loads(text)
        except (TypeError, ValueError):
            raise ValueError('复核结果格式无效。') from None
        items = result.get('candidates') if isinstance(result, dict) else None
        if not isinstance(items, list) or len(items) != len(entries):
            raise ValueError('复核结果数量与指定岗位不符。')
        now = datetime.now(BEIJING)
        return [_observation(original, item, opened, now) for original, item in zip(entries, items)]

    return runner._execute(_prompt(entries, rules), len(entries), cancel, progress,
                           output_schema=_schema(), parse=parse)
