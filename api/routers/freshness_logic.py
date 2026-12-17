"""When is a daily series 'current'?  One definition, shared by the status endpoint (and so by the sentinel and the site banner).

Bangladesh Bank publishes call money, reference rates, GSOM and the cash-flow ladder for the day itself, but the interbank FX, the exchange
rates and the interbank repo pages describe the PREVIOUS business day and are posted on the next one. Measured from first-ingest history:
Wed 18-Nov is first stored Thu 19-Nov; Thu 12-Nov is first stored Sun 15-Nov (Friday and Saturday carry nothing). So on the Friday after a
Thursday, the Thursday figure CANNOT exist yet and "behind the last working day" there is BB's cadence, not a fault. Judging it so opened a
fresh uptime alert every weekend and every morning.
"""
import datetime

# Datasets whose pages are posted one working day after the day they describe (see module docstring).
# OMO too: its release for 'as on 18 November' (pr14397) is posted on 19 November, so the newest operation we can hold is always the
# previous working day's.
PUBLISHED_NEXT_WORKING_DAY = frozenset({"fxmarket", "fxrates", "repo", "omo"})


# Every daily series the freshness rules judge by `required_date` (validate.py and the status endpoint use this one list).
DAILY_KEYS = frozenset({"callmoney", "refrate", "secondary", "fxmarket", "fxrates", "repo", "omo"})


# Mirrors calendar_utils.CLOSURE_SQL (the api/ deploy boundary forbids importing it): REGIONAL_HOLIDAY is not a closure,
# WORKING_DAY is a declared working weekend day.
_CALENDAR_SQL = "SELECT calendar_date, holiday_type FROM holiday_calendar"


def load_calendar(session):
    """(closed, open_days) from holiday_calendar: gazetted/circular closures, and declared working Fridays/Saturdays.
    Without it, the day after Victory Day judged call money 'Behind' for not holding the holiday (audit A1-07)."""
    from sqlalchemy import text
    closed, open_days = set(), set()
    for d, t in session.execute(text(_CALENDAR_SQL)).fetchall():
        d = d if isinstance(d, datetime.date) else datetime.date.fromisoformat(str(d)[:10])
        if t == "WORKING_DAY":
            open_days.add(d)
        elif t != "REGIONAL_HOLIDAY":
            closed.add(d)
    return frozenset(closed), frozenset(open_days)


def dhaka_today(now_utc: datetime.datetime | None = None) -> datetime.date:
    """Bangladesh's date (UTC+6, no DST). The server runs in UTC, which is yesterday from 00:00 to 06:00 Dhaka."""
    now = now_utc or datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    return (now + datetime.timedelta(hours=6)).date()


def previous_working_day(day: datetime.date, closed=frozenset(), open_days=frozenset()) -> datetime.date:
    """Most recent Bangladesh working day strictly before `day`: not a Friday/Saturday unless declared working, and not
    a closure in holiday_calendar."""
    d = day - datetime.timedelta(days=1)
    while (d.weekday() in (4, 5) and d not in open_days) or d in closed:
        d -= datetime.timedelta(days=1)
    return d


def next_working_day(day: datetime.date, closed=frozenset(), open_days=frozenset()) -> datetime.date:
    """The first Bangladesh working day strictly after `day`, by the same calendar."""
    d = day + datetime.timedelta(days=1)
    while (d.weekday() in (4, 5) and d not in open_days) or d in closed:
        d += datetime.timedelta(days=1)
    return d


def required_date(key: str, today: datetime.date, closed=frozenset(), open_days=frozenset()) -> datetime.date:
    """The newest data date a daily series must hold to count as current today."""
    lwd = previous_working_day(today, closed, open_days)
    return previous_working_day(lwd, closed, open_days) if key in PUBLISHED_NEXT_WORKING_DAY else lwd
