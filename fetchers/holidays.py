"""Bangladesh Bank's published holiday list, read from BB's own page.

Nothing in this project has ever read it. `BB_HOLIDAY_URL` sat in config.py
unused, and `holiday_calendar` held 33 rows ending 26-Aug-2026 — the recent
ones marked INFERRED_CLOSURE, meaning "we noticed the whole money market went
silent and guessed a holiday". Guessing backwards works for the past and not at
all for the future, so on 15-Oct-2026 the system did not know that 20 and 21
October are Durga Puja: a Tuesday and a Wednesday, both bank holidays, five
days away. Every settlement date, maturity roll, auction date and working-day
age that crosses them was wrong.

BB states each holiday three times over, which is what makes this parseable
without guessing:

    Holiday                              Date                          Day                   No of Holidays
    Durga Puja (Nabami & Bijoya Dashami) 20 & 21 October 2026          Tuesday & Wednesday   2 Days
    *Eid-ul-Azha                         26, 27, 28, 29, 30 & 31 May.. Tuesday, Wednesday..  6 Days

The dates, the weekday names and the count must all agree. When they do, the
row is a fact; when they do not, the row is REFUSED and counted — never
half-parsed into a closure, because a wrong holiday is worse than a missing
one: it moves real settlement dates off real days.

Dates carry `holiday_type = 'GAZETTED'` to distinguish them from the inferred
closures already in the table and from declared working weekends
(`WORKING_DAY`), which BB announces separately and which this never touches.
"""
import datetime
import logging
import re
from typing import Dict, List, Optional, Tuple

log = logging.getLogger("holidays")

BB_HOLIDAY_URL = "https://www.bb.org.bd/en/index.php/mediaroom/holiday"

_MONTHS = {m.lower(): i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], start=1)}
_WEEKDAYS = {d.lower(): i for i, d in enumerate(
    ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"])}

# "20 & 21 October 2026" / "19, 20, 21, 22 & 23 March 2026" / "14 April, 2026"
_SEGMENT = re.compile(
    r"(?P<days>\d{1,2}(?:\s*(?:,|&|and)\s*\d{1,2})*)\s*"
    r"(?P<month>" + "|".join(_MONTHS) + r")\s*,?\s*(?P<year>\d{4})?",
    re.I)
_COUNT = re.compile(r"(\d+)\s*day", re.I)


def parse_date_cell(text: str) -> Tuple[List[datetime.date], Optional[str]]:
    """Expand BB's date string into real dates.

    Returns (dates, error). A string that does not parse cleanly returns no
    dates and says why — the one thing it must never do is return some of the
    dates, because the count check downstream would then pass on a half-read
    row.
    """
    raw = (text or "").strip()
    if not raw:
        return [], "empty date cell"
    out: List[datetime.date] = []
    year_seen: Optional[int] = None
    segments = list(_SEGMENT.finditer(raw))
    if not segments:
        return [], f"no 'day(s) month year' pattern in {raw!r}"
    # BB sometimes prints the year only once, at the end of the last segment
    # ("30 & 31 March, 1 April 2026"). Read it backwards so every segment has
    # one, rather than defaulting to the current year — which would silently
    # file a holiday twelve months out of place.
    for seg in reversed(segments):
        if seg.group("year"):
            year_seen = int(seg.group("year"))
            break
    if year_seen is None:
        return [], f"no year anywhere in {raw!r}"
    for seg in segments:
        year = int(seg.group("year")) if seg.group("year") else year_seen
        month = _MONTHS[seg.group("month").lower()]
        for d in re.findall(r"\d{1,2}", seg.group("days")):
            try:
                out.append(datetime.date(year, month, int(d)))
            except ValueError:
                return [], f"{d} {seg.group('month')} {year} is not a real date"
    uniq = sorted(set(out))
    if len(uniq) != len(out):
        return [], f"the same date appears twice in {raw!r}"
    return uniq, None


def parse_page(html: str) -> dict:
    """Parse BB's holiday table. Returns rows, refusals and a fingerprint."""
    from bs4 import BeautifulSoup
    from fetchers import source_watch as SW

    soup = BeautifulSoup(html, "lxml")
    tables = soup.find_all("table")
    if not tables:
        return {"rows": [], "refused": {}, "meta": SW.fingerprint(
            "holidays", BB_HOLIDAY_URL, error="the page carries no table")}
    table = max(tables, key=lambda t: len(t.find_all("tr")))

    trs = table.find_all("tr")
    header_rows, data_rows = [], []
    for tr in trs:
        cells = tr.find_all(["th", "td"])
        if not cells:
            continue
        texts = [c.get_text(" ", strip=True) for c in cells]
        looks_header = any(_MONTHS.get(w.lower()) for w in " ".join(texts).split()) is False \
            and not data_rows and not any(ch.isdigit() for ch in " ".join(texts))
        if looks_header:
            header_rows.append(tr)
        else:
            data_rows.append(texts)

    headers = SW.header_columns(header_rows)
    spec = (
        SW.Column("name", ["holiday"], required=True),
        SW.Column("date", ["date"], required=True),
        SW.Column("day", ["day"], none_of=["holidays"]),
        SW.Column("count", ["no of holidays"], fallbacks=[["holidays"]]),
    )
    idx, notes = SW.map_columns(headers, spec, "holidays")   # raises if BB moves

    rows: List[Dict] = []
    refused: Dict[str, int] = {}

    def refuse(why: str):
        refused[why] = refused.get(why, 0) + 1

    for cells in data_rows:
        def cell(f):
            i = idx.get(f)
            return cells[i] if (i is not None and i < len(cells)) else ""

        name = cell("name").strip()
        dates, err = parse_date_cell(cell("date"))
        if err:
            refuse(f"unreadable date ({err})")
            continue
        if not name:
            refuse("a date with no holiday name")
            continue

        # BB's own count, stated in words. Two statements of one fact.
        stated = _COUNT.search(cell("count") or "")
        if stated and int(stated.group(1)) != len(dates):
            refuse(f"{name}: read {len(dates)} date(s) but BB says "
                   f"{stated.group(1)} — refusing rather than guessing which")
            continue

        # BB's own weekday names, as a third statement. Only the first is
        # checked: BB truncates long lists, and a first-day match is enough to
        # catch a day/month swap, which is the error that matters.
        day_cell = (cell("day") or "").lower()
        first_named = next((_WEEKDAYS[w] for w in re.split(r"[^a-z]+", day_cell)
                            if w in _WEEKDAYS), None)
        if first_named is not None and dates and first_named != dates[0].weekday():
            refuse(f"{name}: {dates[0]} is a "
                   f"{dates[0].strftime('%A')} but BB prints {day_cell.split(',')[0]!r}")
            continue

        # BB marks a part-of-the-country holiday in the name itself, e.g.
        # "Chaitra Sankranti (only applicable for Rangamati, Khagrachari &
        # Bandarban Hill District)". Those are kept, typed apart, and are NOT
        # closures: the money market traded normally on 13-Apr-2026.
        regional = bool(re.search(r"only\s+(applicable|for)\b", name, re.I))
        for d in dates:
            rows.append({"calendar_date": d, "holiday_name": name,
                         "holiday_type": "REGIONAL_HOLIDAY" if regional else "GAZETTED",
                         "source": BB_HOLIDAY_URL})

    meta = SW.fingerprint("holidays", BB_HOLIDAY_URL, selector="largest table",
                          headers=headers, rows_seen=len(data_rows),
                          rows_parsed=len(rows), skips=refused,
                          unmapped=notes.get("unmapped"), mapped=idx)
    if refused:
        log.warning("holidays: refused %d row(s): %s", sum(refused.values()), refused)
    return {"rows": rows, "refused": refused, "meta": meta}


def fetch_holidays() -> dict:
    """Read BB's holiday page. No browser: the page is plain HTML."""
    from curl_cffi import requests as cr
    try:
        r = cr.get(BB_HOLIDAY_URL, impersonate="chrome", timeout=30)
        html = r.text or ""
        # A non-200 is a TRANSPORT fact, not evidence about BB's page. Parsing
        # the body of an error response finds no table, and "the page carries
        # no table" would then be recorded as BB restructuring it - a false
        # structural alarm. What the body usually IS, since 22-Oct-2026, is BB's
        # own 759-byte maintenance page ("The Service is under Maintenance"),
        # served with a 403 to everyone. (This comment once said F5 was
        # throttling a client; that was a misreading of that page.) Only a 200
        # is a page worth parsing.
        if r.status_code != 200:
            from fetchers import source_watch as SW
            return {"rows": [], "refused": {},
                    "reason": f"HTTP {r.status_code} ({len(html)} bytes) — the page was not served",
                    "meta": SW.fingerprint(
                        "holidays", BB_HOLIDAY_URL,
                        transport_error=f"HTTP {r.status_code}: BB did not serve the page")}
    except Exception as exc:
        from fetchers import source_watch as SW
        return {"rows": [], "refused": {}, "reason": f"{type(exc).__name__} {exc}",
                "meta": SW.fingerprint("holidays", BB_HOLIDAY_URL,
                                       transport_error=f"{type(exc).__name__} {exc}")}
    # A 200 with no table and only a few kilobytes is a block or challenge page served to
    # this address, not BB reorganising its page - and recording it as the latter raised a
    # false "BB changed AND the parse got worse" alarm from the GitHub runner.
    from fetchers.bb_health import describe_page, looks_blocked_page
    if looks_blocked_page(html):
        # BB's F5 answers a datacenter address with a "Please enable JavaScript" challenge, not
        # the page. A real browser clears it; only if that also fails is it recorded as a block.
        try:
            from fetchers.bb_session import fetch_via_chrome
            html, _ = fetch_via_chrome(BB_HOLIDAY_URL)
        except Exception as exc:
            log.warning("holidays: Chrome fallback failed: %s", type(exc).__name__)
    if looks_blocked_page(html):
        from fetchers import source_watch as SW
        return {"rows": [], "refused": {}, "reason": f"block page - {describe_page(html)}",
                "meta": SW.fingerprint("holidays", BB_HOLIDAY_URL,
                                       transport_error=f"block page: {describe_page(html)}")}
    out = parse_page(html)
    if not out["rows"]:
        out["reason"] = (out["meta"].get("error")
                         or f"read {len(html):,} bytes and parsed no holiday rows")
    return out


# ── the yearly list as a circular ("List of Holidays for the Year 2027") ──────
_LIST_HEAD = re.compile(r"^.*Name of the Occasion.*$", re.I | re.M)
_LIST_TOTAL = re.compile(r"^\s*Total\s+(\d+)\s+Days?\b", re.I | re.M)
_SERIAL = re.compile(r"^\s*(\d{1,2})\.\s*")
_WEEKDAY_WORD = re.compile(r"\b(" + "|".join(_WEEKDAYS) + r")\b", re.I)
_WEEKDAY_RUN = re.compile(r"\b(?:" + "|".join(_WEEKDAYS) + r")\b\s*(?:,|&|\band\b)?\s*", re.I)


def parse_list_text(text: str, year: int) -> Tuple[List[Dict], Optional[str]]:
    """(rows, error) from the text of BB's yearly holiday circular. ALL of it or nothing.

    BB announces the next year's list by circular weeks before its holiday page carries it (letter 25 of 29-Nov-2026 for 2027), and
    until then every 2027 settlement rolled as though nothing closes. The PDF's table comes out as lines: an occasion's dates,
    weekdays and day count stand on one line, its name before and below it, the serial number somewhere beside. A misread row here
    cannot be refused alone, because its text may have been counted to its neighbour. So the list is taken only when every
    occasion's dates, weekday names and day count agree, the serials run 1..N with one per occasion, no bracket is torn between two
    occasions, and the days add up to the total BB prints. Any one failing means the table was not read as BB wrote it."""
    head, total = _LIST_HEAD.search(text or ""), _LIST_TOTAL.search(text or "")
    if not head or not total or total.start() < head.end():
        return [], "the table's heading or its 'Total N Days' line was not found"
    lines = [ln.strip() for ln in text[head.end():total.start()].splitlines() if ln.strip()]
    found: List[dict] = []
    serials: List[int] = []
    for ln in lines:
        m = _SERIAL.match(ln)
        if m:
            serials.append(int(m.group(1)))
            ln = ln[m.end():].strip()
        segs = list(_SEGMENT.finditer(ln))
        if segs:
            dates, err = parse_date_cell(ln[segs[0].start():segs[-1].end()])
            if err:
                return [], f"unreadable date in {ln!r}: {err}"
            rest = ln[segs[-1].end():]
            count = _COUNT.search(rest)
            found.append({"dates": dates, "count": int(count.group(1)) if count else None,
                          "days": _WEEKDAY_WORD.findall(rest), "name": [ln[:segs[0].start()]], "line": ln})
        elif found:
            found[-1]["days"] += _WEEKDAY_WORD.findall(ln)
            found[-1]["name"].append(_WEEKDAY_RUN.sub("", ln))
    if serials != list(range(1, len(found) + 1)):
        return [], f"{len(found)} occasions were read but BB numbers them {serials}"
    out: Dict[datetime.date, dict] = {}
    for f in found:
        name = " ".join(" ".join(f["name"]).split())
        if any(d.year != year for d in f["dates"]):
            return [], f"{f['line']!r} is not a date of {year}"
        if f["count"] != len(f["dates"]):
            return [], f"{name}: read {len(f['dates'])} date(s) but BB says {f['count']}"
        if [_WEEKDAYS[w.lower()] for w in f["days"]] != [d.weekday() for d in f["dates"]]:
            return [], f"{name}: BB's weekday names {f['days']} are not those of {[str(d) for d in f['dates']]}"
        if not name.strip("* ") or name.count("(") != name.count(")"):
            return [], f"the name of the occasion on {f['dates'][0]} was not read whole: {name!r}"
        regional = bool(re.search(r"only\s+(applicable|for)\b", name, re.I))
        for d in f["dates"]:
            held = out.get(d)
            if held and held["holiday_type"] == "GAZETTED" and regional:
                continue
            both = f"{held['holiday_name']}; {name}" if held and held["holiday_type"] == "GAZETTED" else name
            out[d] = {"calendar_date": d, "holiday_name": both,
                      "holiday_type": "REGIONAL_HOLIDAY" if regional else "GAZETTED"}
    days = sum(len(f["dates"]) for f in found)
    if days != int(total.group(1)):
        return [], f"the occasions add up to {days} days but BB's total is {total.group(1)}"
    return [out[d] for d in sorted(out)], None
