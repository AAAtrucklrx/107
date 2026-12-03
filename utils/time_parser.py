"""
小蜗 — 自然语言时间解析工具
将"今天下午""下周三""第5周"等自然语言表达转换为具体日期
"""

import re
from datetime import date, datetime, time, timedelta, timezone
from utils.semester_time import semester_now, semester_today, tz_offset_hours


# 星期的中文映射
_WEEKDAY_MAP = {
    "周一": 0, "周二": 1, "周三": 2, "周四": 3, "周五": 4, "周六": 5, "周日": 6,
    "星期一": 0, "星期二": 1, "星期三": 2, "星期四": 3, "星期五": 4, "星期六": 5, "星期日": 6,
}

_CLOCK_RE = re.compile(
    r"(?P<period>凌晨|早上|上午|中午|下午|傍晚|晚上|今晚|夜里)?"
    r"(?P<hour>\d{1,2})"
    r"(?:(?::(?P<colon_minute>\d{1,2}))|"
    r"[点时](?:(?P<half>半)|(?P<cn_minute>\d{1,2})分?)?)"
)

_PERIOD_RANGES = (
    (("凌晨",), "00:00", "06:00"),
    (("早上", "上午"), "08:00", "12:00"),
    (("中午",), "11:00", "14:00"),
    (("下午",), "14:00", "18:00"),
    (("傍晚", "晚上", "今晚", "夜里"), "19:00", "22:00"),
)


def parse_natural_time(text: str, reference_date: date = None) -> dict:
    """
    解析自然语言时间表达。

    Args:
        text: 自然语言文本，如 "明天下午"、"周三上午"、"下周三3-4节"、"第5周周四"（绝对周次，按 config.SEMESTER 开学日换算）
        reference_date: 参考日期，默认今天

    Returns:
        {
            "date": date(2026, 7, 25),       # 解析出的日期
            "day_of_week": "周三",             # 星期几
            "period": "下午",                  # 时段: 上午/下午/晚上
            "period_start": "14:00",           # 时段开始
            "period_end": "18:00",             # 时段结束
            "sections": "3-4节",               # 节次（如有）
        }
    """
    ref = reference_date or semester_today()

    result = {
        "date": ref,
        "day_of_week": _weekday_to_chinese(ref.weekday()),
        "period": None,
        "period_start": "08:00",
        "period_end": "18:00",
        "sections": None,
    }

    # 解析 ISO 日期 (YYYY-MM-DD / YYYY/MM/DD / YYYY年M月D日)
    m_iso = re.search(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?", text)
    has_explicit_date = False
    if m_iso:
        try:
            result["date"] = date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            pass
        else:
            has_explicit_date = True

    # 解析日期偏移: 今天/明天/后天/昨天
    if not has_explicit_date and "今天" in text:
        result["date"] = ref
    elif not has_explicit_date and "明天" in text:
        result["date"] = ref + timedelta(days=1)
    elif not has_explicit_date and "后天" in text:
        result["date"] = ref + timedelta(days=2)
    elif not has_explicit_date and "昨天" in text:
        result["date"] = ref + timedelta(days=-1)

    # 解析 "第N周"（绝对周次：第N周周一 = SEMESTER.start_date + (N-1) 周；未写星期默认周一）
    m_week_no = re.search(r"第(\d+)周", text)
    has_week_no = False
    if m_week_no and not has_explicit_date:
        try:
            from config import SEMESTER
            semester_start = date.fromisoformat(SEMESTER["start_date"])
            week_no = int(m_week_no.group(1))
            m_wd = re.search(r"[周星期]([一二三四五六日天])", text)
            target_wd = _WEEKDAY_MAP.get(f"周{m_wd.group(1)}", 0) if m_wd else 0
            result["date"] = (semester_start + timedelta(weeks=week_no - 1)
                              + timedelta(days=(target_wd - semester_start.weekday()) % 7))
            has_week_no = True
        except (ValueError, TypeError):
            pass  # SEMESTER 不可解析时按相对周次兜底

    # 解析 "下周X"
    m_next_week = re.search(r"下周([一二三四五六日天])", text)
    if m_next_week and not has_explicit_date and not has_week_no:
        target_wd = _WEEKDAY_MAP.get(f"周{m_next_week.group(1)}", 0)
        days_ahead = 7 - ref.weekday() + target_wd
        result["date"] = ref + timedelta(days=days_ahead)

    # 解析 "周X"
    m_this_week = re.search(r"(?:这周)?周([一二三四五六日天])(?!期)", text)
    if m_this_week and "下周" not in text and not has_explicit_date and not has_week_no:
        target_wd = _WEEKDAY_MAP.get(f"周{m_this_week.group(1)}", 0)
        days_ahead = target_wd - ref.weekday()
        if days_ahead < 0:
            days_ahead += 7
        result["date"] = ref + timedelta(days=days_ahead)

    # 解析时段
    for names, period_start, period_end in _PERIOD_RANGES:
        matched = next((name for name in names if name in text), None)
        if matched:
            result["period"] = matched
            result["period_start"] = period_start
            result["period_end"] = period_end
            break

    # 解析节次
    m_section = re.search(r"(\d+-\d+)节", text)
    if m_section:
        result["sections"] = m_section.group(1) + "节"

    # 更新星期名称
    result["day_of_week"] = _weekday_to_chinese(result["date"].weekday())

    return result


def _clock_parts(match: re.Match, inherited_period: str = None) -> tuple[int, int, str]:
    """将一个中文或 24 小时时钟表达转换为 hour/minute。"""
    period = match.group("period") or inherited_period
    hour = int(match.group("hour"))
    minute_text = match.group("colon_minute") or match.group("cn_minute")
    minute = 30 if match.group("half") else int(minute_text or 0)

    if minute > 59:
        raise ValueError("分钟必须在 0 到 59 之间")
    if period:
        if not 0 <= hour <= 12:
            raise ValueError("带时段的小时必须在 0 到 12 之间")
        if period in ("凌晨", "早上", "上午"):
            hour = 0 if hour == 12 else hour
        elif period == "中午":
            if hour < 11:
                hour += 12
        elif period in ("下午", "傍晚", "晚上", "今晚", "夜里") and hour < 12:
            hour += 12
    elif not 0 <= hour <= 23:
        raise ValueError("小时必须在 0 到 23 之间")
    return hour, minute, period


def parse_event_time_range(text: str, reference_date: date = None) -> tuple[datetime, datetime]:
    """解析事件的完整起止时间；仅给出一个时钟时默认持续一小时。"""
    parsed = parse_natural_time(text, reference_date=reference_date)
    target_date = parsed["date"]
    clocks = list(_CLOCK_RE.finditer(text))

    if not clocks:
        start = datetime.combine(target_date, time.fromisoformat(parsed["period_start"]))
        end = datetime.combine(target_date, time.fromisoformat(parsed["period_end"]))
        return start, end

    start_hour, start_minute, start_period = _clock_parts(clocks[0])
    start = datetime.combine(target_date, time(start_hour, start_minute))
    if len(clocks) == 1:
        return start, start + timedelta(hours=1)

    end_match = clocks[1]
    end_raw_hour = int(end_match.group("hour"))
    inherited_period = start_period
    if (not end_match.group("period") and
            start_period in ("傍晚", "晚上", "今晚", "夜里") and
            end_raw_hour < int(clocks[0].group("hour"))):
        inherited_period = None
    end_hour, end_minute, _ = _clock_parts(end_match, inherited_period)
    end = datetime.combine(target_date, time(end_hour, end_minute))
    if end <= start:
        end += timedelta(days=1)
    return start, end


_CLASSROOM_DATE_RE = re.compile(
    r"(?:(\d{4})[-/年])?(\d{1,2})月(\d{1,2})[日号]|"
    r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})"
)
_CLASSROOM_RELATIVE_DAY = re.compile(r"今天|今日|今晚|明天|明日|后天|昨天")
_CLASSROOM_WEEKDAY = re.compile(r"(上|下|本|这)?(?:周|星期)([一二三四五六日天])")
_CLASSROOM_NUMBER = r"[0-9零〇一二两三四五六七八九十]+"
_CLASSROOM_SEPARATOR = r"\s*(?:到|至|[-~～—–])\s*"
_CLASSROOM_NOW = r"现在|此刻|这会儿|当前|马上"
CLASSROOM_DAY_START = "07:50"
CLASSROOM_DAY_END = "21:55"
_CLASSROOM_TEACHING_START = 7 * 60 + 50
_CLASSROOM_TEACHING_END = 21 * 60 + 55


class ClassroomTeachingWindowError(ValueError):
    """A relative query has no overlap with the current teaching window."""


def _classroom_date(text: str, ref: date) -> date:
    """Resolve the classroom date without changing legacy event-date semantics."""
    days = []
    for match in _CLASSROOM_DATE_RE.finditer(text):
        year, month, day, iso_year, iso_month, iso_day = match.groups()
        days.append(date(int(year or iso_year or ref.year), int(month or iso_month), int(day or iso_day)))
    offsets = {"今天": 0, "今日": 0, "今晚": 0, "明天": 1, "明日": 1, "后天": 2, "昨天": -1}
    days.extend(ref + timedelta(days=offsets[match[0]]) for match in _CLASSROOM_RELATIVE_DAY.finditer(text))
    if re.search(r"第\d+周", text):
        days.append(parse_natural_time(text.replace("周天", "周日"), ref)["date"])
    anchor = days[0] if days else None
    for match in _CLASSROOM_WEEKDAY.finditer(text):
        prefix, weekday = match.groups()
        weekday_index = "一二三四五六日".index(weekday.replace("天", "日"))
        if anchor is not None and not prefix:
            if anchor.weekday() != weekday_index:
                raise ValueError("Date contradicts its weekday")
            continue
        if prefix:
            delta = weekday_index - ref.weekday() + {"上": -7, "下": 7, "本": 0, "这": 0}[prefix]
        else:
            delta = (weekday_index - ref.weekday()) % 7
        days.append(ref + timedelta(days=delta))
    if len(set(days)) > 1 or re.search(r"次日|翌日|跨天|通宵", text):
        raise ValueError("Classroom queries require one calendar day")
    return days[0] if days else ref


def _classroom_number(value: str) -> int:
    if value.isdigit():
        return int(value)
    digits = dict(zip("零〇一二两三四五六七八九", [0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9]))
    if "十" in value:
        parts = value.split("十")
        if len(parts) != 2 or any(part and part not in digits for part in parts):
            raise ValueError("Invalid classroom numeral")
        return digits.get(parts[0], 1) * 10 + digits.get(parts[1], 0)
    if value not in digits:
        raise ValueError("Invalid classroom numeral")
    return digits[value]


def _classroom_clock_text(text: str) -> str:
    # Normalize numerals only inside clocks, never in building names or weekdays.
    text = re.sub(rf"({_CLASSROOM_NUMBER})(?=\s*[点时])",
                  lambda match: str(_classroom_number(match[0])), text)
    text = re.sub(rf"([点时])\s*({_CLASSROOM_NUMBER})",
                  lambda match: match[1] + str(_classroom_number(match[2])), text)
    return re.sub(rf"({_CLASSROOM_NUMBER})(?=\s*(?:到|至|[-~～—–])\s*(?:凌晨|早上|上午|中午|下午|傍晚|晚上|今晚|夜里)?\s*\d{{1,2}}[:点时])",
                  lambda match: str(_classroom_number(match[0])), text)


def _classroom_clock_minutes(match: re.Match, inherited_period=None, *, is_end: bool = False) -> int:
    hour = int(match.group("hour"))
    minute = 30 if match.group("half") else int(match.group("colon_minute") or match.group("cn_minute") or 0)
    explicit_period = match.group("period")
    if hour == 24 and minute == 0 and is_end and not explicit_period:
        return 24 * 60
    if hour > 23 or minute > 59:
        raise ValueError("Invalid classroom clock")
    period = explicit_period or inherited_period
    if hour == 0 and period in ("下午", "傍晚", "晚上", "今晚", "夜里"):
        raise ValueError("Midnight needs an explicit date and morning period")
    if hour == 12 and period in ("晚上", "今晚", "夜里"):
        if is_end and minute == 0:
            return 24 * 60
        raise ValueError("Classroom range crosses midnight")
    if hour > 12 and explicit_period in ("凌晨", "早上", "上午"):
        raise ValueError("Clock contradicts its period")
    if hour <= 12:
        if period == "凌晨":
            hour = 0 if hour == 12 else hour
        elif period == "中午" and hour < 11:
            hour += 12
        elif period in ("下午", "傍晚", "晚上", "今晚", "夜里") and hour < 12:
            hour += 12
    return hour * 60 + minute


def _classroom_range(parsed: dict, period: str, start: int, end: int) -> dict:
    if end <= start or end > 24 * 60:
        raise ValueError("Classroom range must end later on the same day")
    return {**parsed, "period": period, "period_start": f"{start // 60:02}:{start % 60:02}",
            "period_end": f"{end // 60:02}:{end % 60:02}"}


def _classroom_relative_range(text: str, parsed: dict, now: datetime) -> dict:
    if parsed["date"] != now.date():
        raise ValueError("Classroom queries require one calendar day")
    start = now.hour * 60 + now.minute
    if re.fullmatch(_CLASSROOM_NOW, text):
        if start >= _CLASSROOM_TEACHING_END:
            raise ClassroomTeachingWindowError(
                f"当前已到或超过当日日间教学时段结束时间（{CLASSROOM_DAY_END}），请指定其他时段或日期查询。")
        period, end = "当前起2小时", min(start + 120, _CLASSROOM_TEACHING_END)
        start = max(start, _CLASSROOM_TEACHING_START)
        if end <= start:
            raise ClassroomTeachingWindowError(
                f"当前查询时段在当日日间教学开始时间（{CLASSROOM_DAY_START}）之前，请指定更晚的时段。")
    elif duration := re.fullmatch(rf"(?:接下来|未来)\s*({_CLASSROOM_NUMBER})\s*(?:个\s*)?小时", text):
        hours = _classroom_number(duration[1])
        period, end = f"当前起{hours}小时", start + hours * 60
    elif endpoint := re.fullmatch(rf"(?:{_CLASSROOM_NOW}){_CLASSROOM_SEPARATOR}{_CLOCK_RE.pattern}", text):
        period, end = "当前到指定时刻", _classroom_clock_minutes(endpoint, is_end=True)
    else:
        raise ValueError("Invalid relative classroom window")
    return _classroom_range({**parsed, "resolved_from_now": True}, period, start, end)


def parse_classroom_time_range(text: str, reference_date: date | None = None,
                               reference_now: datetime | None = None) -> dict:
    """A complete same-day classroom window; never invent a single-clock end.

    Returns date/period/period_start/period_end like parse_natural_time, plus mode.
    A bare date or 全天 requests a day_overview. An explicit continuously-free
    requirement remains a range. Relative windows use the campus time clock.
    Event creation keeps its separate one-hour default in parse_event_time_range.
    """
    text = _classroom_clock_text((text or "").replace("：", ":"))
    period_words = "凌晨|早上|上午|中午|下午|傍晚|晚上|今晚|夜里"
    text = re.sub(rf"({period_words})\s+(?=\d)", r"\1", text)
    # A unit can be shared by both ends: 晚上8到10点 -> 晚上8点到10点.
    text = re.sub(
        rf"(?<![\d:点时])(\d{{1,2}})(?=\s*(?:到|至|[-~～—–])\s*(?:(?:{period_words})\s*)?\d{{1,2}}[:点时])",
        r"\1点", text)
    relative = re.search(rf"{_CLASSROOM_NOW}|接下来|未来", text)
    now = reference_now or (semester_now() if relative else None)
    if now is not None and now.utcoffset() is not None:
        now = now.astimezone(timezone(timedelta(hours=tz_offset_hours())))
    ref = reference_date or (now.date() if now is not None else semester_today())
    target_date = _classroom_date(text, ref)
    parsed = parse_natural_time(text, ref)
    parsed.update(date=target_date, day_of_week=_weekday_to_chinese(target_date.weekday()), mode="range")
    without_date = _CLASSROOM_WEEKDAY.sub("", _CLASSROOM_DATE_RE.sub("", text))
    without_date = re.sub(r"第\d+周|今天|今日|明天|明日|后天|昨天", "", without_date).strip()
    if relative:
        return _classroom_relative_range(without_date, parsed, now)
    clocks = list(re.finditer(r"(?<!\d)" + _CLOCK_RE.pattern, text))
    sections = list(re.finditer(
        rf"第?\s*({_CLASSROOM_NUMBER})\s*(?:(?:到|至|[-~～—–])\s*第?\s*({_CLASSROOM_NUMBER}))?\s*节", text))
    if sections:
        from utils.course_periods import PERIOD_TIMES
        if len(sections) != 1 or clocks:
            raise ValueError("Classroom queries require exactly one complete time range")
        if re.search(r"[0-9零〇一二两三四五六七八九十、，,到至~～—–-]\s*$", text[:sections[0].start()]):
            raise ValueError("Invalid classroom section range")
        first = _classroom_number(sections[0][1])
        last = _classroom_number(sections[0][2]) if sections[0][2] else first
        if first not in PERIOD_TIMES or last not in PERIOD_TIMES or first > last:
            raise ValueError("Invalid classroom section range")
        label = f"第{first}节" if first == last else f"第{first}-{last}节"
        return {**parsed, "period": label, "sections": label,
                "period_start": PERIOD_TIMES[first][0], "period_end": PERIOD_TIMES[last][1]}
    if not clocks:
        if re.search(r"\d\s*[:点时]", text):
            raise ValueError("Invalid classroom clock")
        if re.search(r"全天|整天", text):
            continuous = re.search(
                r"(?:全天|一整天|整天)(?:都|全部|一直|完全)?(?:空闲|空的|空着|没有课|没课|无课|可用)|"
                r"(?:全天|一整天|整天)(?:都|全部|一直|完全)(?:有)?空|"
                r"(?:连续|全程|整段)(?:一整天|全天|整天)", text)
            return {**parsed, "period": "全天", "period_start": "00:00", "period_end": "24:00",
                    "mode": "range" if continuous else "day_overview"}
        periods = list(re.finditer(period_words, text))
        if len(periods) > 1:
            bounds = {
                name: (
                    CLASSROOM_DAY_START if name in {"早上", "上午"} else start,
                    CLASSROOM_DAY_END if name in {"傍晚", "晚上", "今晚", "夜里"} else end,
                )
                for names, start, end in _PERIOD_RANGES for name in names
            }
            first, last = periods[0][0], periods[-1][0]
            if (len(periods) != 2 or bounds[first][0] >= bounds[last][0]
                    or not re.fullmatch(_CLASSROOM_SEPARATOR, text[periods[0].end():periods[-1].start()])):
                raise ValueError("Classroom queries require one forward time range")
            return {**parsed, "period": f"{first}到{last}", "period_start": bounds[first][0],
                    "period_end": bounds[last][1]}
        if parsed["period"] is None:
            if text.strip() and not without_date:
                return {**parsed, "period": "全天", "period_start": "00:00", "period_end": "24:00",
                        "mode": "day_overview"}
            raise ValueError("Classroom end time is required")
        return parsed
    if len(clocks) != 2:
        raise ValueError("Classroom queries require exactly one complete time range")
    between = text[clocks[0].end():clocks[1].start()]
    # Repeated explicit dates are allowed only when both endpoints declare the
    # same date. A date attached only to the end must not move the start too.
    if _CLASSROOM_DATE_RE.search(text[:clocks[0].start()]):
        between = _CLASSROOM_DATE_RE.sub("", between)
    if not re.fullmatch(_CLASSROOM_SEPARATOR, between):
        raise ValueError("Classroom queries require exactly one complete time range")
    start = _classroom_clock_minutes(clocks[0])
    end = _classroom_clock_minutes(clocks[1], clocks[0].group("period"), is_end=True)
    return _classroom_range(parsed, "指定时段", start, end)


def is_iso_datetime(value) -> bool:
    """判断值是否为 datetime.fromisoformat 可接受的字符串。"""
    try:
        datetime.fromisoformat(str(value))
        return True
    except (TypeError, ValueError):
        return False


def enrich_event_time_args(args: dict, text: str, reference_date: date = None) -> bool:
    """只补齐 args 中缺失或非法的事件时间，返回是否发生修改。"""
    start_bad = not is_iso_datetime(args.get("start_time"))
    end_bad = not is_iso_datetime(args.get("end_time"))
    if not (start_bad or end_bad):
        return False

    start, end = parse_event_time_range(text, reference_date=reference_date)
    if start_bad:
        args["start_time"] = start.isoformat()
    if end_bad:
        args["end_time"] = end.isoformat()
    return True


def _weekday_to_chinese(wd: int) -> str:
    names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    return names[wd] if 0 <= wd <= 6 else "未知"


def iso_format(d: date, time_str: str = "08:00") -> str:
    """生成 ISO 格式日期时间字符串"""
    return f"{d.isoformat()}T{time_str}:00"


def format_date_cn(d: date) -> str:
    """格式化为中文日期，如 '7月25日 周三'"""
    wd = _weekday_to_chinese(d.weekday())
    return f"{d.month}月{d.day}日 {wd}"
