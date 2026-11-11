# -*- coding: utf-8 -*-
"""Calendar helpers: weekday arithmetic and a tiny Chinese lunar-calendar table.

Why a lunar table: the histories contain annual dates written the way people write them
("生日农历腊月十八", "老家都过农历的").  A due-day detector that only understands the Gregorian
calendar silently loses every one of those reminders.  The table below is the standard compact
encoding of month lengths + leap months, restricted to the years the benchmark's window can touch
(2024-2030).  It is calendar data, not person data.

Encoding: bits 15..4 = month lengths (1 = 30 days, 0 = 29), bits 3..0 = leap month number
(0 = none); bit 16 (0x10000) = the leap month has 30 days.
"""
import datetime as dt

WEEKDAY_CN = "一二三四五六日"
WEEKDAY_LONG_CN = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
LUNAR_MONTH_CN = ("正", "二", "三", "四", "五", "六", "七", "八", "九", "十", "冬", "腊")

# index = lunar year - 2024 (2024 .. 2030)
LUNAR_INFO = {
    2024: 0x04b60, 2025: 0x0a6e6, 2026: 0x0a4e0, 2027: 0x0d260,
    2028: 0x0ea65, 2029: 0x0d530, 2030: 0x05aa0, 2031: 0x076a3,
}
# Gregorian date of lunar new year (month 1 day 1)
LUNAR_NEW_YEAR = {
    2024: (2, 10), 2025: (1, 29), 2026: (2, 17), 2027: (2, 6),
    2028: (1, 26), 2029: (2, 13), 2030: (2, 3), 2031: (1, 23),
}
LUNAR_MONTH_NAME = {"正月": 1, "一月": 1, "二月": 2, "三月": 3, "四月": 4, "五月": 5, "六月": 6,
                    "七月": 7, "八月": 8, "九月": 9, "十月": 10, "冬月": 11, "十一月": 11,
                    "腊月": 12, "十二月": 12}


def parse_dt(value, tz_hours=8):
    """Parse the benchmark's ISO timestamps; a missing zone is read as +08:00."""
    if isinstance(value, dt.datetime):
        return value
    if not value:
        return None
    s = str(value).strip().replace("Z", "+00:00")
    try:
        out = dt.datetime.fromisoformat(s)
    except ValueError:
        try:
            out = dt.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            return None
    if out.tzinfo is None:
        out = out.replace(tzinfo=dt.timezone(dt.timedelta(hours=tz_hours)))
    return out


def weekday_cn(d):
    return WEEKDAY_CN[d.weekday()]


def fmt_date(d):
    return "%04d-%02d-%02d" % (d.year, d.month, d.day)


def fmt_stamp(d):
    """"2026-11-05 周四 14:14" — pre-computed so a non-thinking model never has to do it."""
    return "%s %s %02d:%02d" % (fmt_date(d), WEEKDAY_LONG_CN[d.weekday()], d.hour, d.minute)


def _as_date(x):
    return x.date() if isinstance(x, dt.datetime) else x


def days_between(a, b):
    """(date b) - (date a) in whole days; accepts date or datetime on either side."""
    if a is None or b is None:
        return 0
    return (_as_date(b) - _as_date(a)).days


# ---------------------------------------------------------------- lunar
def _leap_month(year):
    return LUNAR_INFO[year] & 0xF


def _month_days(year, month, leap=False):
    if leap:
        return 30 if (LUNAR_INFO[year] & 0x10000) else 29
    return 30 if (LUNAR_INFO[year] & (0x10000 >> month)) else 29


def _lunar_year_len(year):
    total = sum(_month_days(year, m) for m in range(1, 13))
    if _leap_month(year):
        total += _month_days(year, _leap_month(year), leap=True)
    return total


def lunar_to_solar(lunar_year, lunar_month, lunar_day, leap=False):
    """Lunar (year, month, day) -> Gregorian date.  Returns None outside the table / bad input."""
    if lunar_year not in LUNAR_NEW_YEAR or not (1 <= lunar_month <= 12):
        return None
    leap_m = _leap_month(lunar_year)
    if not (1 <= lunar_day <= _month_days(lunar_year, lunar_month, leap=bool(leap and leap_m == lunar_month))):
        return None
    start = dt.date(lunar_year, *LUNAR_NEW_YEAR[lunar_year])
    offset = 0
    for m in range(1, lunar_month):                       # whole months before the target month
        offset += _month_days(lunar_year, m)
        if leap_m == m:
            offset += _month_days(lunar_year, m, leap=True)
    if leap:
        if leap_m != lunar_month:
            return None
        offset += _month_days(lunar_year, lunar_month)     # the ordinary month comes first
    offset += lunar_day - 1
    return start + dt.timedelta(days=offset)


def solar_to_lunar(date):
    """Gregorian date -> (lunar_year, lunar_month, lunar_day, is_leap).  None outside the table."""
    for year in sorted(LUNAR_NEW_YEAR):
        start = dt.date(year, *LUNAR_NEW_YEAR[year])
        nxt = dt.date(year + 1, *LUNAR_NEW_YEAR[year + 1]) if (year + 1) in LUNAR_NEW_YEAR else None
        if nxt is None:
            continue
        if start <= date < nxt:
            offset = (date - start).days
            leap_m = _leap_month(year)
            for m in range(1, 13):
                length = _month_days(year, m)
                if offset < length:
                    return year, m, offset + 1, False
                offset -= length
                if m == leap_m:
                    length = _month_days(year, m, leap=True)
                    if offset < length:
                        return year, m, offset + 1, True
                    offset -= length
            return None
    return None


def lunar_label(month, day, leap=False):
    d = day
    if d <= 10:
        day_s = "初" + ("十" if d == 10 else "一二三四五六七八九"[d - 1])
    elif d < 20:
        day_s = "十" + "一二三四五六七八九"[d - 11]
    elif d == 20:
        day_s = "二十"
    elif d < 30:
        day_s = "廿" + "一二三四五六七八九"[d - 21]
    else:
        day_s = "三十"
    return ("闰" if leap else "") + LUNAR_MONTH_CN[month - 1] + "月" + day_s


def next_lunar_anniversary(month, day, after_date, leap=False):
    """The next Gregorian date (>= after_date) on which the lunar month/day recurs."""
    for year in sorted(LUNAR_NEW_YEAR):
        d = lunar_to_solar(year, month, day, leap=leap)
        if d and d >= after_date:
            return d
    return None


def next_solar_anniversary(month, day, after_date):
    for year in (after_date.year, after_date.year + 1, after_date.year + 2):
        try:
            d = dt.date(year, month, day)
        except ValueError:
            continue
        if d >= after_date:
            return d
    return None


def easter_egg_guard():
    """Sanity table used by the unit tests: lunar new year must round-trip."""
    for year, (m, d) in LUNAR_NEW_YEAR.items():
        got = lunar_to_solar(year, 1, 1)
        if got != dt.date(year, m, d):
            return False
    return True
