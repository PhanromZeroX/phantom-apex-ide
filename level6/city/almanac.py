"""Phantom City Almanac Office — the hub does calendar math, exactly.

System 2 of the 26: all calendar arithmetic is done here, by
deterministic date code, never in the brain's head. Phantom's part
is only to name the *kind* of question; the Office computes and
hands back a finished answer that echoes the full date
("Tuesday 9 June 2026"), because a bare weekday or a bare number
is exactly the shape a small brain garbles.

The question kinds (the trained slot forms):

  WEEKDAY(date)        -> the full echo of that date
  DAY_OF_YEAR(date)    -> which day of its year it is
  WEEK(date)           -> its ISO week number
  ADD(date, n, unit)   -> date arithmetic (unit: days/weeks/months/years)
  DIFF(a, b)           -> signed days from a to b
  UNTIL(date)          -> days from today to that date
  NEXT(weekday)        -> the next date with that weekday

Plain get_date (no question asked) is untouched: it still answers
today's date as YYYY-MM-DD, from the hub.
"""

import calendar
import re
from datetime import date, timedelta

_WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}

_UNITS = {
    "day": "days", "days": "days",
    "week": "weeks", "weeks": "weeks",
    "month": "months", "months": "months",
    "year": "years", "years": "years",
}

_DATE_FORMATS = ("%Y-%m-%d", "%d %B %Y", "%B %d, %Y")


def parse_date(text):
    """Parse a date in any accepted form; ValueError if none fits."""
    raw = str(text or "").strip()
    for fmt in _DATE_FORMATS:
        try:
            from datetime import datetime

            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"almanac cannot read a date in {raw!r}")


def full(day):
    """The echo form every Almanac answer carries: 'Tuesday 9 June 2026'."""
    return day.strftime("%A %d %B %Y").replace(" 0", " ")


def weekday_of(day):
    return full(day)


def day_of_year(day):
    return day.timetuple().tm_yday


def iso_week(day):
    return day.isocalendar()[1]


def add(day, n, unit):
    """Date arithmetic. Months/years clamp the day (Jan 31 + 1 month
    lands on Feb 28/29, never Mar 3): the Almanac moves the named
    unit, it does not spill into the next one."""
    kind = _UNITS.get(str(unit or "").strip().lower())
    if kind is None:
        raise ValueError(f"almanac does not know the unit {unit!r}")
    n = int(n)
    if kind == "days":
        return day + timedelta(days=n)
    if kind == "weeks":
        return day + timedelta(weeks=n)
    months = n if kind == "months" else 12 * n
    total = (day.year * 12 + (day.month - 1)) + months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last))


def diff(a, b):
    """Signed days from a to b (negative when b is the earlier date)."""
    return (b - a).days


def days_until(target, today):
    return diff(today, target)


def next_weekday(name, from_day):
    """The next date with the named weekday, strictly after from_day."""
    key = str(name or "").strip().lower()
    if key not in _WEEKDAYS:
        raise ValueError(f"almanac does not know the weekday {name!r}")
    delta = (_WEEKDAYS[key] - from_day.weekday()) % 7
    if delta == 0:
        delta = 7
    return from_day + timedelta(days=delta)


def _until_phrase(days):
    if days == 0:
        return "is today"
    if days == 1:
        return "is tomorrow, in 1 day"
    if days > 1:
        return f"is in {days} days"
    if days == -1:
        return "was yesterday, 1 day ago"
    return f"was {-days} days ago"


def answer(args, today):
    """Run one Almanac question. `today` is the hub's current date
    (in the call's timezone); `args` carries op + the op's fields.
    Returns a dict whose "answer" is the finished, echo-carrying
    sentence Phantom may repeat verbatim.
    """
    op = str(args.get("op") or "").strip().lower()
    if op in ("weekday", "day_of_year", "week", "add", "diff", "until", "next"):
        pass
    else:
        raise ValueError(f"almanac does not know the question kind {op!r}")

    if op == "next":
        found = next_weekday(args.get("weekday"), today)
        return {
            "op": op,
            "date": found.isoformat(),
            "answer": f"the next {found.strftime('%A')} after {full(today)} "
                      f"is {full(found)}",
        }

    if op == "diff":
        a = parse_date(args.get("a") or args.get("date"))
        b = parse_date(args.get("b"))
        days = diff(a, b)
        return {
            "op": op,
            "days": days,
            "answer": f"from {full(a)} to {full(b)} is {days} days",
        }

    day = parse_date(args.get("date")) if args.get("date") else today

    if op == "weekday":
        return {"op": op, "date": day.isoformat(), "answer": full(day)}
    if op == "day_of_year":
        n = day_of_year(day)
        return {
            "op": op,
            "date": day.isoformat(),
            "day_of_year": n,
            "answer": f"{full(day)} is day {n} of {day.year}",
        }
    if op == "week":
        n = iso_week(day)
        return {
            "op": op,
            "date": day.isoformat(),
            "week": n,
            "answer": f"{full(day)} is in ISO week {n} of {day.year}",
        }
    if op == "until":
        days = days_until(day, today)
        return {
            "op": op,
            "date": day.isoformat(),
            "days": days,
            "answer": f"{full(day)} {_until_phrase(days)}",
        }
    # op == "add"
    n = int(args.get("n"))
    unit = str(args.get("unit") or "days")
    landed = add(day, n, unit)
    return {
        "op": op,
        "date": landed.isoformat(),
        "answer": f"{full(day)} plus {n} {unit} is {full(landed)}",
    }


_FORM = re.compile(r"^\s*([A-Z_]+)\((.*)\)\s*$")


def args_string(args):
    """Render a get_date call's canonical ARGS-string (the slot form)
    for the contract check. Plain get_date renders empty, as before."""
    op = str(args.get("op") or "").strip().lower()
    if not op:
        return ""
    g = lambda k: str(args.get(k) or "")  # noqa: E731
    if op == "weekday":
        return f"WEEKDAY({g('date')})"
    if op == "day_of_year":
        return f"DAY_OF_YEAR({g('date')})"
    if op == "week":
        return f"WEEK({g('date')})"
    if op == "add":
        return f"ADD({g('date')}, {g('n')}, {g('unit')})"
    if op == "diff":
        return f"DIFF({g('a') or g('date')}, {g('b')})"
    if op == "until":
        return f"UNTIL({g('date')})"
    if op == "next":
        return f"NEXT({g('weekday')})"
    return ""


if __name__ == "__main__":
    today = date(2026, 12, 4)
    print(answer({"op": "weekday", "date": "2026-06-09"}, today))
    print(answer({"op": "day_of_year", "date": "2026-12-04"}, today))
    print(answer({"op": "add", "date": "2026-01-31", "n": 1, "unit": "months"}, today))
    print(answer({"op": "next", "weekday": "tuesday"}, today))
    print(answer({"op": "until", "date": "2026-12-25"}, today))
