"""User classroom windows must not silently widen or move to another date."""
from datetime import date, datetime

import pytest

from utils.time_parser import parse_classroom_time_range, parse_event_time_range


TODAY = date(2026, 11, 1)  # Sunday makes week rollover bugs visible.


@pytest.mark.parametrize(("text", "day"), [
    ("11月2日下午", date(2026, 11, 2)),
    ("11月2号下午", date(2026, 11, 2)),
    ("本周一下午", date(2026, 10, 26)),
    ("这周一下午", date(2026, 10, 26)),
    ("上周一下午", date(2026, 10, 19)),
    ("下周天下午", date(2026, 11, 8)),
    ("周天下午", TODAY),
    ("星期天下午", TODAY),
    ("下星期二下午", date(2026, 11, 3)),
    ("2026-11-09周一下午", date(2026, 11, 9)),
])
def test_date_words_preserve_requested_calendar_day(text, day):
    result = parse_classroom_time_range(text, TODAY)
    assert result["date"] == day
    assert result["day_of_week"] == "周" + "一二三四五六日"[day.weekday()]


@pytest.mark.parametrize(("text", "start", "end"), [
    ("明天3-4节", "09:45", "11:20"),
    ("今天上午第3到4节", "09:45", "11:20"),
    ("今天下午第六至九节", "14:00", "17:30"),
    ("今天第3节", "09:45", "10:30"),
    ("今天第十一到十三节", "19:30", "21:55"),
    ("下午一点到三点", "13:00", "15:00"),
    ("下午一到三点", "13:00", "15:00"),
    ("晚上八点半到十点十五分", "20:30", "22:15"),
    ("上午九点四十五到十一点二十分", "09:45", "11:20"),
    ("今天晚上22:00到24:00", "22:00", "24:00"),
    ("今天晚上十点到十二点", "22:00", "24:00"),
])
def test_exact_sections_and_chinese_clocks_are_not_coarse_periods(text, start, end):
    result = parse_classroom_time_range(text, TODAY)
    assert (result["period_start"], result["period_end"]) == (start, end)


@pytest.mark.parametrize("text", [
    "11月31日下午", "11月2日下午到11月3日下午", "今天到明天下午",
    "本周一到周二下午", "2026-11-09周二下午", "下午一点到明天三点",
    "晚上十一点到凌晨一点", "今天第14节", "今天上午第4到3节",
    "今天下午第6到14节", "今天下午第6节和第8节", "下午一点", "下午一点六十分到三点",
    "今天晚上十二点到凌晨两点", "今天晚上十点到十二点半", "今天下午第6、8节",
])
def test_invalid_or_multiple_windows_raise_instead_of_falling_back(text):
    with pytest.raises(ValueError):
        parse_classroom_time_range(text, TODAY)


def test_event_creation_keeps_existing_single_clock_duration():
    assert parse_event_time_range("今天10:00", TODAY) == (
        datetime(2026, 11, 1, 10), datetime(2026, 11, 1, 11))


@pytest.mark.parametrize("text", ["今天全天的时间", "今天一整天的", "明天整天", "二教全天空教室情况"])
def test_all_day_request_is_a_timetable_overview(text):
    assert parse_classroom_time_range(text, TODAY)["mode"] == "day_overview"


@pytest.mark.parametrize("text", ["今天全天都空的教室", "全天都空", "今天整天没课的教室", "连续一整天空闲", "下午14:00到16:00"])
def test_continuously_free_request_keeps_whole_range_semantics(text):
    assert parse_classroom_time_range(text, TODAY)["mode"] == "range"
@pytest.mark.parametrize('text', ['今天晚上零点到两点', '今天晚上0:00到2:00'])
def test_evening_zero_hour_does_not_turn_into_noon(text):
    with pytest.raises(ValueError):
        parse_classroom_time_range(text, date(2026, 11, 1))
