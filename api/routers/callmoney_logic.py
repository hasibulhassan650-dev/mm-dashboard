"""Is a day's call-money figure final? Decided by when we last READ it, not by whether the calendar has moved on.

BB's call-money page is a running table: the day's amounts and the weighted average keep moving until the day closes, and BB prints no
"final" mark. The old rule called a day final the moment Dhaka passed midnight, so a table last read at 15:30 was shown as the final
figure from 00:00 on, although nothing had looked at it since. A day is final here when a read made on a LATER Dhaka day brought BB's
table again (replace-by-date stores whatever it then says). Until that read happens the figure is provisional, with the time it was read.

`ingested_utc` cannot answer this alone: it moves only when a value CHANGES, so a day confirmed unchanged by twenty later reads still
carries the hour of its last change. The step ledger records every read; `ingested_utc` is the fallback when the ledger has none.
"""
import datetime
from typing import Optional

from sqlalchemy import text

_DHAKA = datetime.timedelta(hours=6)


def _ts(v) -> Optional[datetime.datetime]:
    if v is None or isinstance(v, datetime.datetime):
        return v
    return datetime.datetime.fromisoformat(str(v))


def day_status(session, day: Optional[datetime.date]) -> dict:
    """{"provisional": bool, "read_utc": datetime | None} for one trade date. `read_utc` is the last time the figures were read from BB."""
    if day is None:
        return {"provisional": False, "read_utc": None}
    reads = [_ts(session.execute(text("SELECT MAX(ingested_utc) FROM call_money_rates WHERE trade_date = :d"), {"d": str(day)}).scalar())]
    try:
        reads.append(_ts(session.execute(text(
            "SELECT MAX(run_utc) FROM step_runs WHERE step = 'callmoney' AND status = 'ok' AND rows_fetched > 0")).scalar()))
    except Exception:            # no ledger: the stored row's own stamp still answers, on the cautious side
        session.rollback()
    reads = [r for r in reads if r is not None]
    last = max(reads) if reads else None
    return {"provisional": last is None or (last + _DHAKA).date() <= day, "read_utc": last}
