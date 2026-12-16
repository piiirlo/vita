"""When a schedule is due next (Part 19). Pure: no database.

Times are kept in the schedule's own timezone (a local "08:00" stays 08:00 across daylight
saving changes) and returned in UTC. `next_run(spec, after)` is the first run strictly after
`after`: claiming a due schedule sets its next run after *now*, so runs missed while the
scheduler was stopped become one run, not many.
"""

import calendar
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

FREQUENCIES = ("every", "daily", "weekly", "monthly")
MIN_EVERY_MINUTES = 5


@dataclass
class TimingSpec:
    frequency: str
    timezone: str
    time_of_day: str = "08:00"
    weekdays: list[int] = field(default_factory=list)  # 1 = Monday ... 7 = Sunday
    day_of_month: int | None = None
    every_minutes: int | None = None


def valid_timezone(name: str) -> bool:
    if name not in available_timezones() and name != "UTC":
        return False
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def parse_time(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def _local(day: date, at: time, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, at, tzinfo=zone)


def _runs_on(spec: TimingSpec, day: date) -> bool:
    if spec.frequency == "daily":
        return True
    if spec.frequency == "weekly":
        return day.isoweekday() in spec.weekdays
    if spec.frequency == "monthly":
        wanted = spec.day_of_month or 1
        last = calendar.monthrange(day.year, day.month)[1]
        return day.day == min(wanted, last)
    raise ValueError(f"Unknown frequency {spec.frequency}")


def next_run(spec: TimingSpec, after: datetime) -> datetime:
    """The first run strictly after `after` (aware), in UTC."""
    if spec.frequency == "every":
        minutes = max(spec.every_minutes or 60, MIN_EVERY_MINUTES)
        return (after + timedelta(minutes=minutes)).astimezone(UTC)
    zone = ZoneInfo(spec.timezone)
    at = parse_time(spec.time_of_day)
    day = after.astimezone(zone).date()
    for _ in range(400):  # a monthly or weekly run is always within ~1 year
        if _runs_on(spec, day):
            candidate = _local(day, at, zone)
            if candidate > after:
                return candidate.astimezone(UTC)
        day += timedelta(days=1)
    raise ValueError("No run date found")  # a weekly schedule without days (refused on save)


def describe(spec: TimingSpec) -> str:
    """ "Every Monday and Friday at 08:00 (Africa/Casablanca)"."""
    if spec.frequency == "every":
        minutes = spec.every_minutes or 60
        if minutes % 60 == 0:
            hours = minutes // 60
            return "Every hour" if hours == 1 else f"Every {hours} hours"
        return f"Every {minutes} minutes"
    when = f"at {spec.time_of_day} ({spec.timezone})"
    if spec.frequency == "daily":
        return f"Every day {when}"
    if spec.frequency == "weekly":
        names = [calendar.day_name[d - 1] for d in sorted(spec.weekdays)]
        listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        return f"Every {listed} {when}"
    day = spec.day_of_month or 1
    return f"Monthly on day {day} {when}"
