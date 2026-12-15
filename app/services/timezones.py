"""Only convert deadlines with an explicit time and an unambiguous zone."""
from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


BEIJING = timezone(timedelta(hours=8))
# Explicit standard / daylight abbreviations denote offsets, not regions.
# Do not infer a region from ambiguous labels such as CST, IST or Pacific.
_FIXED = {"UTC": 0, "GMT": 0, "EST": -5, "EDT": -4, "HKT": 8,
          "CET": 1, "CEST": 2, "EET": 2, "EEST": 3}
_OFFSET = re.compile(r"(?:UTC|GMT)([+-])([0-9]{1,2})(?::?([0-5][0-9]))?")
_IANA = re.compile(r"[A-Za-z]+(?:/[A-Za-z0-9_+-]+)+")
_TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
_ADJACENT = re.compile(
    r"^\s*(?:T|[（(])?\s*(?P<time>[0-9]{1,2}:[0-9]{2})(?::00)?\s*[（(]?\s*"
    r"(?P<zone>(?:UTC|GMT)[+-][0-9]{1,2}(?::?[0-9]{2})?|[A-Za-z]+(?:/[A-Za-z0-9_+-]+)*)"
    r"(?![A-Za-z0-9_+:/-])")


def _zone(name):
    if name in _FIXED:
        return timezone(timedelta(hours=_FIXED[name]))
    offset = _OFFSET.fullmatch(name)
    if offset:
        sign, hour, minute = offset.groups()
        minutes = int(hour) * 60 + int(minute or 0)
        if minutes <= 14 * 60:
            return timezone(timedelta(minutes=minutes if sign == "+" else -minutes))
    if len(name) <= 64 and _IANA.fullmatch(name):
        try:
            return ZoneInfo(name)
        except ZoneInfoNotFoundError:
            pass
    raise ValueError("请填写有效时区，如 Europe/London 或 UTC+08:00")


def _convert(day, clock, zone):
    local = datetime.fromisoformat(day + "T" + clock).replace(tzinfo=zone)
    # During a DST overlap or gap the two folds imply different instants.
    if local.utcoffset() != local.replace(fold=1).utcoffset():
        raise ValueError("该时刻在夏令时切换时重复或不存在，请核对并填写明确的 UTC 偏移")
    try:
        return local.astimezone(BEIJING)
    except OverflowError:
        raise ValueError("日期超出可换算范围") from None


def validate_clock(date_text, time_text, zone_text):
    """Return optional node fields. Never add nulls to legacy date-only records."""
    if not isinstance(time_text, str) or not isinstance(zone_text, str):
        raise ValueError("时刻与时区应为文字")
    clock, name = time_text.strip(), zone_text.strip()
    if not clock and not name:
        return {}
    if not date_text or not _TIME.fullmatch(clock) or not name:
        raise ValueError("请同时填写日期、当地时刻（HH:MM）和时区，或清空时刻和时区")
    zone = _zone(name)
    if len(date_text) == 10:
        _convert(date_text, clock, zone)
    return {"time": clock, "timezone": name}


def source_clock(day, after, *, standalone=False):
    """Read only a clock immediately after this date, never a neighbouring date's time."""
    match = _ADJACENT.match(after)
    if not match:
        return {}
    rest = after[match.end():].strip()
    if standalone and rest not in ("", ")", "）"):
        return {}
    if rest.startswith(("+", "-", "−", "＋", "－")):
        return {}  # never reduce a malformed UTC offset to UTC
    tail = re.split(r"北京|上海|中国时间", rest, maxsplit=1)[0]
    if re.search(r"\d{1,2}:\d{2}", tail):
        return {}  # two times for the same day without a labelled conversion
    try:
        return validate_clock(day, match["time"].zfill(5), match["zone"])
    except ValueError:
        return {}


def deadline_clock(node, now):
    if not node.get("time") or not node.get("timezone"):
        return None
    try:
        target = _convert(node["date"], node["time"], _zone(node["timezone"]))
    except ValueError:
        return None
    return dict(local=node["date"] + " " + node["time"], timezone=node["timezone"],
                beijing=target.replace(tzinfo=None).isoformat(" ", timespec="minutes"),
                remaining_hours=(target - now).total_seconds() / 3600, expired=target <= now)
