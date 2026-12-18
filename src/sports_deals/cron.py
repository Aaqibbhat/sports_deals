"""Five-field cron. The refresh job stores one of these, and Settings edits it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class CronError(ValueError):
    """Invalid cron expression or timezone."""


def validate_timezone(name: str) -> str:
    """Reject unknown IANA timezone names."""
    try:
        ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise CronError(f"Unknown timezone {name}.") from exc
    return name


def validate_cron(expression: str) -> str:
    """Parse and validate a five-field cron expression."""
    parts = expression.split()
    if len(parts) != 5:
        raise CronError("A cron expression has five fields: minute hour day month weekday.")
    ranges = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
    for part, (low, high) in zip(parts, ranges, strict=True):
        _field(part, low, high)
    return expression


def next_after(expression: str, after: datetime, timezone: str) -> datetime:
    """The next minute the expression matches, strictly after `after`, as UTC."""
    validate_cron(expression)
    zone = ZoneInfo(validate_timezone(timezone))
    if after.tzinfo is None:
        after = after.replace(tzinfo=UTC)
    local = after.astimezone(zone).replace(second=0, microsecond=0) + timedelta(minutes=1)
    for _ in range(366 * 24 * 60):
        if _matches(expression, local):
            return local.astimezone(UTC).replace(microsecond=0)
        local += timedelta(minutes=1)
    raise CronError(f"No occurrence of {expression} within a year.")


def stamp(moment: datetime) -> str:
    """Format a datetime as UTC ISO Z for storage."""
    return moment.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _matches(expression: str, local: datetime) -> bool:
    """Return whether a local minute matches the cron fields."""
    minute, hour, dom, month, dow = expression.split()
    if not _contains(_field(minute, 0, 59), local.minute):
        return False
    if not _contains(_field(hour, 0, 23), local.hour):
        return False
    if not _contains(_field(month, 1, 12), local.month):
        return False
    dom_values = _field(dom, 1, 31)
    dow_values = _field(dow, 0, 7)
    if dow_values is not None and 7 in dow_values:
        dow_values.add(0)
    cron_dow = (local.weekday() + 1) % 7
    dom_ok = _contains(dom_values, local.day)
    dow_ok = _contains(dow_values, cron_dow)
    if dom == "*" or dow == "*":
        return dom_ok and dow_ok
    return dom_ok or dow_ok


def _contains(values: set[int] | None, value: int) -> bool:
    """Wildcard or explicit set membership for cron values."""
    return values is None or value in values


def _field(part: str, low: int, high: int) -> set[int] | None:
    """Parse one cron field into allowed integers."""
    if part == "*":
        return None
    values: set[int] = set()
    for piece in part.split(","):
        step = 1
        base = piece
        if "/" in piece:
            base, raw_step = piece.split("/", 1)
            if not raw_step.isdigit() or int(raw_step) < 1:
                raise CronError(f"Bad step in {part}.")
            step = int(raw_step)
        if base in ("*", ""):
            start, end = low, high
        elif "-" in base:
            raw_start, raw_end = base.split("-", 1)
            start, end = _number(raw_start, low, high), _number(raw_end, low, high)
            if start > end:
                raise CronError(f"Bad range in {part}.")
        else:
            start = end = _number(base, low, high)
        values.update(range(start, end + 1, step))
    if not values:
        raise CronError(f"Empty cron field {part}.")
    return values


def _number(raw: str, low: int, high: int) -> int:
    """Parse a bounded integer cron token."""
    if not raw.isdigit():
        raise CronError(f"{raw} is not a number.")
    value = int(raw)
    if value < low or value > high:
        raise CronError(f"{value} is outside {low}-{high}.")
    return value
