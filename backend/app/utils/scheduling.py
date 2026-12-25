"""Time-zone aware scheduling helpers."""

from datetime import date, datetime, time, timedelta

import pytz

DEFAULT_TIMEZONE = "Asia/Kolkata"
CALLING_HOURS = range(7, 24)
_INTERVAL_DAYS = {"daily": 1, "every_2_days": 2, "weekly": 7, "bi_weekly": 14, "monthly": 30}


DAY_STARTS_HOUR = 4  # a call before this belongs to the day before

def utc_now() -> datetime:
    return datetime.now(pytz.UTC)


def parse_iso(value: str | datetime | None) -> datetime | None:
    """Parse a database timestamp; naive values are treated as UTC."""
    if not value:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return value if value.tzinfo else value.replace(tzinfo=pytz.UTC)


def get_timezone(name: str | None):
    try:
        return pytz.timezone(name or DEFAULT_TIMEZONE)
    except pytz.UnknownTimeZoneError:
        return pytz.UTC


def to_local(moment: datetime, tz_name: str | None) -> datetime:
    return moment.astimezone(get_timezone(tz_name))


def localize(day: date, at: time, tz_name: str | None) -> datetime:
    """Wall-clock time on a given day; times skipped by a DST jump move forward."""
    tz = get_timezone(tz_name)
    return tz.normalize(tz.localize(datetime.combine(day, at), is_dst=False))


def local_day_start(tz_name: str | None, now: datetime | None = None) -> datetime:
    today = to_local(now or utc_now(), tz_name).date()
    return localize(today, time(0, 0), tz_name).astimezone(pytz.UTC)


def metrics_date(tz_name: str | None, now: datetime | None = None) -> str:
    """Calls before 4 AM count towards the previous day."""
    local = to_local(now or utc_now(), tz_name)
    return (local - timedelta(hours=DAY_STARTS_HOUR)).date().isoformat()


def within_calling_hours(tz_name: str | None, now: datetime | None = None) -> bool:
    return to_local(now or utc_now(), tz_name).hour in CALLING_HOURS


def calculate_next_call(
    interval: str,
    preferred_time: str | None,
    tz_name: str | None,
    now_utc: datetime | None = None,
    force_advance: bool = False,
) -> datetime | None:
    """Next call at the preferred local time. The current minute still counts as today."""
    try:
        hour, minute = map(int, (preferred_time or "")[:5].split(":"))
        at = time(hour, minute)
    except ValueError:
        return None

    now_local = to_local(now_utc or utc_now(), tz_name)
    target = localize(now_local.date(), at, tz_name)
    if force_advance or target.replace(second=59, microsecond=999999) < now_local:
        next_day = now_local.date() + timedelta(days=_INTERVAL_DAYS.get(interval, 1))
        target = localize(next_day, at, tz_name)
    return target
