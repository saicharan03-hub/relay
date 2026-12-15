"""A small cron parser: the 5-field syntax (minute hour day-of-month month day-of-week) in UTC.

Supported per field: `*`, a number, a range `a-b`, a list `a,b,c`, and steps `*/n` or `a-b/n`.
Day-of-week is 0-6 (0 = Sunday; 7 is accepted as Sunday too). As in Vixie cron, when BOTH day-of-month and
day-of-week are restricted, a day matches if EITHER one matches.

`next_after(expr, t)` jumps field by field (month, then day, then hour, then minute) instead of testing every
minute, so even "29 Feb" style expressions resolve quickly.
"""
from __future__ import annotations

from datetime import datetime, timedelta

_RANGES = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]
_NAMES = ["minute", "hour", "day-of-month", "month", "day-of-week"]


class CronError(ValueError):
    pass


def _parse_field(text: str, lo: int, hi: int, name: str) -> set[int]:
    values: set[int] = set()
    for part in text.split(","):
        if not part:
            raise CronError(f"empty item in {name}")
        step = 1
        if "/" in part:
            part, _, step_s = part.partition("/")
            if not step_s.isdigit() or int(step_s) < 1:
                raise CronError(f"bad step in {name}")
            step = int(step_s)
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            x, _, y = part.partition("-")
            if not (x.isdigit() and y.isdigit()):
                raise CronError(f"bad range in {name}")
            a, b = int(x), int(y)
        elif part.isdigit():
            a = int(part)
            b = hi if step > 1 else a            # "5/15" means "from 5, every 15"
        else:
            raise CronError(f"cannot read '{part}' in {name}")
        if a < lo or b > hi or a > b:
            raise CronError(f"{name} must be between {lo} and {hi}")
        values.update(range(a, b + 1, step))
    return values


def parse(expr: str):
    fields = expr.split()
    if len(fields) != 5:
        raise CronError("cron needs 5 fields: minute hour day-of-month month day-of-week")
    sets = [_parse_field(f, lo, hi, n) for f, (lo, hi), n in zip(fields, _RANGES, _NAMES)]
    sets[4] = {0 if d == 7 else d for d in sets[4]}
    dom_any, dow_any = fields[2].startswith("*"), fields[4].startswith("*")
    return sets, dom_any, dow_any


def _day_matches(dt: datetime, dom: set[int], dow: set[int], dom_any: bool, dow_any: bool) -> bool:
    dom_ok = dt.day in dom
    dow_ok = ((dt.weekday() + 1) % 7) in dow          # Python: Monday=0; cron: Sunday=0
    if dom_any and dow_any:
        return True
    if dom_any:
        return dow_ok
    if dow_any:
        return dom_ok
    return dom_ok or dow_ok


def next_after(expr: str, after: datetime) -> datetime:
    """The first matching minute strictly after `after`. Raises CronError if there is none within ~5 years."""
    (minutes, hours, dom, months, dow), dom_any, dow_any = parse(expr)
    t = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    limit = after + timedelta(days=366 * 5)
    while t <= limit:
        if t.month not in months:
            t = (t.replace(day=1, hour=0, minute=0) + timedelta(days=32)).replace(day=1)
            continue
        if not _day_matches(t, dom, dow, dom_any, dow_any):
            t = t.replace(hour=0, minute=0) + timedelta(days=1)
            continue
        if t.hour not in hours:
            t = t.replace(minute=0) + timedelta(hours=1)
            continue
        if t.minute not in minutes:
            t += timedelta(minutes=1)
            continue
        return t
    raise CronError("this expression never matches")


def validate(expr: str) -> None:
    parse(expr)
    next_after(expr, datetime(2026, 1, 1))
