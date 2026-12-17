"""An OMO release we do not hold, looked for where BB files it.

BB's press list reaches back a few months only, so a release missed while it was listed (31-Mar-2026) could never be read again
by the listing. But BB files every release as `pr<number>_<publication date>.pdf`, numbered in order: the release for 30-Mar is
pr14001_20260331 and the one for 1-Apr is pr14006_20260402, so the one for 31-Mar, if BB issued it, is one of pr14002..pr14005.
Those files are asked for, once, and the file itself decides:

  * it is BB's OMO release "as on" the missing day -> stored like any other release (same parser, same guards);
  * every number in the gap was answered, and none is that release -> BB issued none: recorded as BB's omission, with the evidence;
  * any request failed or was refused -> nothing is concluded; it is tried again on a later day.

Nothing is inferred from a number: a file counts only for what is printed in it. At most one day per run and MAX_FILES requests.
"""
import datetime
import json
import logging
import re
import time
from typing import Callable, Dict, List, Optional, Tuple

log = logging.getLogger("omo_holes")

MAX_FILES = 16                  # requests for one day: numbers in the gap x possible publication days
RETRY_DAYS = 3                  # an inconclusive search is repeated after this many days
MIN_AGE_DAYS = 7                # younger than this the hourly listing read is still the right way to get it
BASE = "https://www.bb.org.bd/mediaroom/press_release/press/"
_FILE = re.compile(r"/pr(\d+)_(\d{8})\.pdf$", re.I)
CLASS = "omo_release_search"


def _d(v) -> datetime.date:
    return v if isinstance(v, datetime.date) else datetime.date.fromisoformat(str(v)[:10])


def missing_days(session, today: datetime.date) -> List[datetime.date]:
    """Days the market traded, inside our OMO history, with no OMO row held; newest first. A day recorded as BB's omission
    from its press LIST is included: the list is not the file (17-Oct-2026)."""
    from sqlalchemy import text
    since, until = today - datetime.timedelta(days=270), today - datetime.timedelta(days=MIN_AGE_DAYS)
    traded = {_d(r[0]) for r in session.execute(text("SELECT DISTINCT trade_date FROM call_money_rates WHERE trade_date >= :s"), {"s": since})}
    held = {_d(r[0]) for r in session.execute(text("SELECT DISTINCT transaction_date FROM omo_transactions WHERE transaction_date >= :s"), {"s": since})}
    return sorted((d for d in traded if held and min(held) < d < until and d not in held), reverse=True)


def candidates(prev: Tuple[int, datetime.date], nxt: Tuple[int, datetime.date], day: datetime.date,
               is_workday: Callable[[datetime.date], bool]) -> List[str]:
    """The files that could be the release of `day`: every number between its neighbours', on every working day after `day` up
    to the next release's own publication day. Empty when the gap is too wide to ask for."""
    pub = [day + datetime.timedelta(days=i) for i in range(1, (nxt[1] - day).days + 1)]
    pub = [p for p in pub if is_workday(p) and p >= prev[1]]
    out = [f"{BASE}pr{n}_{p:%Y%m%d}.pdf" for p in pub for n in range(prev[0] + 1, nxt[0])]
    return out if len(out) <= MAX_FILES else []


def _neighbour(session, day, newer: bool) -> Optional[Tuple[int, datetime.date]]:
    from sqlalchemy import text
    op, order = (">", "ASC") if newer else ("<", "DESC")
    row = session.execute(text(f"SELECT source_pdf FROM omo_transactions WHERE transaction_date {op} :d AND source_pdf IS NOT NULL "
                               f"ORDER BY transaction_date {order} LIMIT 1"), {"d": day}).fetchone()
    m = _FILE.search(row[0]) if row else None
    return (int(m.group(1)), datetime.datetime.strptime(m.group(2), "%Y%m%d").date()) if m else None


def look_for(urls: List[str], day: datetime.date, get: Callable, parse: Callable, pause: float = 2.0) -> Dict:
    """{"rows", "url", "answers": {file: what it was}, "conclusive"}. Stops at the release, or at the first refused request."""
    answers: Dict[str, str] = {}
    for i, url in enumerate(urls):
        if i:
            time.sleep(pause)
        name = url.rsplit("/", 1)[1]
        try:
            r = get(url)
        except Exception as exc:
            answers[name] = f"not answered ({type(exc).__name__})"
            return {"rows": [], "url": None, "answers": answers, "conclusive": False}
        if r.status_code == 404:
            answers[name] = "no such file"
        elif r.status_code == 200 and r.content[:4] == b"%PDF":
            rows = parse(r.content, None, url)
            days = {_d(x["transaction_date"]) for x in rows}
            if rows and days == {day}:
                return {"rows": rows, "url": url, "answers": {**answers, name: f"the OMO release as on {day}"}, "conclusive": True}
            answers[name] = f"an OMO release as on {', '.join(map(str, sorted(days)))}" if rows else "another document"
        else:
            # A challenge page, a maintenance page or an error says nothing about the file.
            kind = (getattr(r, "headers", None) or {}).get("content-type", "unknown type")
            answers[name] = f"not answered (HTTP {r.status_code}, {len(r.content or b'')} bytes of {kind}, not a PDF)"
            return {"rows": [], "url": None, "answers": answers, "conclusive": False}
    return {"rows": [], "url": None, "answers": answers, "conclusive": True}


def _settled(session, day, now, machine) -> bool:
    """Already searched: to a conclusion, or by this machine too recently to repeat. BB challenges GitHub's address and not the desk
    PC's, so the cloud's "no answer" at 04 UTC says nothing about the PC's run at 06 and must not cancel it."""
    from db import DataChange
    for ch in session.query(DataChange).filter(DataChange.change_class == CLASS).all():
        d = json.loads(ch.detail)
        if d.get("day") == str(day) and (
                d.get("conclusive") or d.get("machine") == machine and now - ch.changed_utc < datetime.timedelta(days=RETRY_DAYS)):
            return True
    return False


def found_days(session) -> set:
    """Days whose release this search found: a hand-written absence for one of them is out of date, not wrong."""
    from db import DataChange
    out = set()
    for ch in session.query(DataChange).filter(DataChange.change_class == CLASS).all():
        d = json.loads(ch.detail)
        if d.get("found"):
            out.add(_d(d["day"]))
    return out


def heal_omo_holes(session, now: Optional[datetime.datetime] = None, get: Callable = None, parse: Callable = None,
                   store: Callable = None, pause: float = 2.0, machine: Optional[str] = None) -> List[str]:
    from db import DataAbsence, DataChange
    from calendar_utils import is_working_day
    now = now or datetime.datetime.utcnow()
    if machine is None:
        from fetchers.news import machine as _machine
        machine = _machine()
    for day in missing_days(session, now.date()):
        if _settled(session, day, now, machine):
            continue
        prev, nxt = _neighbour(session, day, False), _neighbour(session, day, True)
        urls = candidates(prev, nxt, day, is_working_day) if prev and nxt else []
        if not urls:
            continue
        if get is None:
            from fetchers.bb_session import bb_request
            get = lambda u: bb_request(u, timeout=60)
        if parse is None:
            from fetchers.omo import parse_omo_pdf as parse
        if store is None:
            from engines.pipeline import _store_omo_txns as store
        got = look_for(urls, day, get, parse, pause)
        session.add(DataChange(changed_utc=now, change_class=CLASS, detail=json.dumps(
            {"day": str(day), "machine": machine, "conclusive": got["conclusive"], "found": got["url"], "answers": got["answers"]})))
        known = session.query(DataAbsence).filter_by(dataset="omo", absent_date=day).one_or_none()
        if got["rows"]:
            store(session, got["rows"], now)
            if known is not None:
                session.delete(known)
            return [f"OMO {day}: release found at {got['url']} and stored ({len(got['rows'])} lines)"]
        if got["conclusive"] and known is None:
            session.add(DataAbsence(dataset="omo", absent_date=day, kind="bb_omission", source=BASE, verified_utc=now, checks=1, reason=(
                f"BB numbers its releases in order: the ones either side are pr{prev[0]} and pr{nxt[0]}, and none of the files between "
                f"them is an OMO release as on {day} ({'; '.join(f'{k}: {v}' for k, v in got['answers'].items())}).")))
            return [f"OMO {day}: BB issued no release (every file number in the gap was read); recorded as BB's omission"]
        return [f"OMO {day}: looked for BB's release, {'not found, BB omission already on record' if got['conclusive'] else 'BB did not answer; tried again later'}"]
    return []
