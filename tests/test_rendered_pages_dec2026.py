"""Faults found by READING the rendered pages on 17-Dec-2026, not by checking the API behind them.

Every endpoint was healthy and every figure in the database was right; what was wrong was what the page said about them. Each
test names the sentence or number the desk saw.
"""
import datetime
import pathlib
import re
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
FRONT = ROOT / "frontend"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.append(str(ROOT / "api"))   # appended: api/db.py must not shadow the root db

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import db as dbmod
from fetchers.auction_notice import parse_auction_notice
from routers import meta, press

D = datetime.date
NOW = datetime.datetime.utcnow


# Raw SQL on SQLite returns a date-time as text; PostgreSQL returns a datetime, which is what the endpoints are written for.
sqlite3.register_converter("DATETIME", lambda b: datetime.datetime.fromisoformat(b.decode()))


def _mem(typed=False):
    eng = create_engine("sqlite:///:memory:", connect_args={"detect_types": sqlite3.PARSE_DECLTYPES} if typed else {})
    dbmod.Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)()


def _src(p):
    return (FRONT / p).read_text(encoding="utf-8")


# ---- press page: "Act on this: 3 Islamic-window release(s) have no stored auction figures" ----

def _release(s, serial, category, title, subject):
    s.add(dbmod.PressRelease(serial=serial, published_date=D.today(), subject_date=subject, title=title, url="u",
                             category=category, first_seen_utc=NOW(), last_seen_utc=NOW()))


def _follow_ups(monkeypatch, s):
    s.commit()
    monkeypatch.setattr(press, "get_session", lambda: s)
    return press.get_press(days=90, limit=100)["follow_ups"]


def test_a_sukuk_release_is_never_counted_as_a_missing_bgiib_week(monkeypatch):
    s = _mem()
    _release(s, "pr14422", "SUKUK", "Result of the Bangladesh Government Investment Sukuk auction", D(2026, 12, 2))
    assert _follow_ups(monkeypatch, s) == []


def test_bbs_own_gap_is_stated_but_not_something_to_act_on(monkeypatch):
    s = _mem()
    title = "Bangladesh Government Islami Investment Bond (BGIIB) Auction Result held on {}"
    _release(s, "pr14381", "BGIIB", title.format("10 November 2026"), D(2026, 11, 10))
    _release(s, "pr14395", "BGIIB", title.format("17 November 2026"), D(2026, 11, 17))
    s.add(dbmod.DataAbsence(dataset="bgiib", absent_date=D(2026, 11, 10), reason="BB never served the PDF"))
    got = {f["severity"]: f["text"] for f in _follow_ups(monkeypatch, s)}
    assert set(got) == {"gap", "defect"}
    assert "2026-11-10" in got["gap"] and "2026-11-10" not in got["defect"]
    assert got["defect"].startswith("1 BGIIB") and "2026-11-17" in got["defect"], "a week we could still store must stay loud"


# ---- guardian page: "Resolved 40", which was the size of the page, not the number resolved ----

def test_the_guardian_counts_everything_it_resolved_not_one_page(monkeypatch):
    s = _mem(typed=True)
    for i in range(45):
        s.add(dbmod.DataIssue(fingerprint=f"f{i}", table_name="t", severity="defect", message="m", first_seen=NOW(),
                              last_seen=NOW(), resolved_at=NOW(), occurrences=1))
        s.add(dbmod.DataChange(changed_utc=NOW(), change_class="c", detail="d"))
    s.commit()
    monkeypatch.setattr(meta, "get_session", lambda: s)
    monkeypatch.setattr(meta, "_hours_since", lambda ts: 1.0)
    g = meta.get_guardian(limit=40)
    assert len(g["resolved"]) == 40 and g["resolved_total"] == 45 and g["repairs_total"] == 45
    assert "total(g.resolved_total" in _src("app/guardian/page.tsx")


# ---- "auction-notice: the notice could not be read" for three days ----

def test_both_ways_bb_writes_the_remaining_life_are_read():
    body = "1,500.00 †KvwU UvKvi AwfwnZ g~‡j¨i (Face Value) Kzcb nvi 7.98%, ISIN BD0937821157) wi-Bmy¨"
    for title in ("Auction Notice of 15 years BGTB (Remaining for 10.36 Years) (Re-Issue) to be held on 15 December 2026",
                  "Auction Notice of 15 years (Re-Issue for Remaining 10.36 Years) BGTB to be held on 15 December 2026"):
        n = parse_auction_notice(title, body)
        assert n and n["remaining_years"] == 10.36 and n["tenor_label"] == "10Y" and n["face_crore"] == 1500.0, title


# ---- React refused to key the rows of two tables ----

def test_rows_built_by_a_map_carry_their_key_on_the_outer_element():
    assert "<Fragment key={d.date}>" in _src("components/LadderTable.tsx")
    sched = _src("app/schedule/page.tsx")
    assert not re.search(r"\.map\(\(p\) => cell\(", sched), "cell() returns a <td> with no key"


# ---- "OMO roll-off -4,742 cr cr" ----

def test_fmtcrore_is_never_followed_by_a_second_unit():
    bad = [str(p.relative_to(FRONT)) for d in ("app", "components") for p in (FRONT / d).rglob("*.tsx")
           if re.search(r"fmtCrore\([^{}]*\)\}(</\w+>)?\s*cr\b", p.read_text(encoding="utf-8"))]
    assert not bad, bad


# ---- "28 of these 28days", "acceptedis what BB took": the source had the space, the compiled page did not ----

def test_a_space_beside_an_entity_is_written_so_the_compiler_keeps_it():
    """Next 16.2's compiler drops the leading space of a text run that contains an HTML entity (&apos; &ldquo; ...) when it
    follows an element or an expression. 32 sentences on the site ran two words together, and nothing in the source showed it.
    An explicit {" "} survives. Checked against the real compiler when this was written: 0 of 537 runs lose a space."""
    run = re.compile(r"(?<![=\-])[}>][ \t]+(?=[^\s<>{}])[^<>{}]*&(?:[a-z]+|#\d+);")
    bad = []
    for d in ("app", "components"):
        for p in (FRONT / d).rglob("*.tsx"):
            src = p.read_text(encoding="utf-8")
            for m in run.finditer(src):
                bad.append(f"{p.relative_to(FRONT)}:{src[:m.start()].count(chr(10)) + 1}")
    assert not bad, f'write {{" "}} between the element and the text: {bad}'


def test_a_line_break_beside_an_inline_tag_is_not_the_only_space():
    """JSX drops a line break and its indentation, so '<b>unknown, not zero</b>' + newline + 'and not' printed
    'zeroand not' in the one notice every page shows when the API is down."""
    glued = re.compile(r"</(?:b|strong|i|em|code|a|Link|Term)>[ \t]*\r?\n\s*(?=[A-Za-z0-9—–(])")
    bad = []
    for d in ("app", "components"):
        for p in (FRONT / d).rglob("*.tsx"):
            s = p.read_text(encoding="utf-8")
            bad += [f"{p.relative_to(FRONT)}:{s[:m.start()].count(chr(10)) + 1}" for m in glued.finditer(s)]
    assert not bad, f'write {{" "}} before the line break: {bad}'


def test_a_kpi_row_folds_on_a_phone_instead_of_cutting_its_figures():
    """18 rows on 17 pages fixed four columns in an inline style, which beats the media query: at 390 px the Schedule page
    showed '390,' for 390,644 cr and Call Money '11.0' for 11.00%."""
    for p in [*(FRONT / "app").rglob("*.tsx"), *(FRONT / "components").rglob("*.tsx")]:
        assert not re.search(r'className="kpi-strip[^"]*"[^>]*gridTemplateColumns: *"repeat\(\d', p.read_text(encoding="utf-8")), p.name
    css = _src("app/globals.css")
    phone = css[css.index("@media (max-width: 520px)"):]
    assert ".kpi-strip.cols4 { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }" in phone[:900]


# ---- Forecast: "Net on those days is a funding roll-off, not a liquidity net", then "position as a lender going in" ----

def test_the_forecast_gives_no_call_to_lend_or_borrow_from_a_roll_off():
    src = _src("app/forecast/page.tsx")
    advice = src[src.index("if (!isHistory) {"):src.index("return (\n    <>\n      <Unavailable what={t.failed} />")]
    assert not re.search(r"lender|cheap|borrowing window|lend into", advice), "a coming day's net is not a liquidity net"
    assert "lend into it" not in src and "cheap borrowing" not in src


def test_a_day_past_bbs_auction_calendar_sets_no_extreme_and_no_total():
    # 11-Jan-2027 was 'Flushest day +11,111 cr' only because nothing is known of the auctions that will settle that day.
    src = _src("app/forecast/page.tsx")
    assert "const usable = days.filter(d => isHistory ? d.omo_complete : horizon != null && d.date <= horizon);" in src
    for name in ("net7days", "biggestDrain", "biggestInject", "closingCum"):
        assert re.search(rf"const {name} = \[?\.*usable", src), name


def test_every_integrity_check_has_a_name_a_reader_knows():
    # The Guardian's Check column and the "on record" banner printed 'omo-ledger', 'fx-news', 'calendar-list'.
    from ts_run import run_ts
    used = set(re.findall(r'\badd\("([a-z-]+)"', (ROOT / "validate.py").read_text(encoding="utf-8")))
    assert len(used) > 30
    names = run_ts("lib/checks", f"{sorted(used)}.map((c) => [c, T.checkLabel(c)])")
    assert not [c for c, n in names if c == n]


def test_a_guardian_message_is_whole_dated_and_cites_its_source_as_a_link():
    # 'fx-news: the press reports BB selling $89m on 2026-12-10 (https://www.thedailystar.net/business/news/bb-sells-...' ran off the
    # right edge of the table: the check's name twice, a raw date, an address, and the sentence's end out of sight.
    from ts_run import run_ts
    m = "fx-news: the press reports BB selling $89m on 2026-12-10 (https://x.net/2026-12-10/a); BB's page last lists 2026-12-03"
    assert run_ts("lib/checks", f"T.checkParts({m!r})") == [
        {"text": "the press reports BB selling $89m on 10 Dec 26 ("}, {"text": "source", "href": "https://x.net/2026-12-10/a"},
        {"text": "); BB's page last lists 03 Dec 26"}]
    page = _src("app/guardian/page.tsx")
    assert ">{o.message}<" not in page and ".slice(0, 110)" not in page and page.count('className="txt"') == 4
    assert re.search(r"\.dt td\.txt \{[^}]*white-space: normal", _src("app/globals.css"))
    assert run_ts("lib/checks", '[T.sightings("cleared after 4d (1 sighting(s))"), T.sightings("cleared (9 sighting(s))")]') == [
        "cleared after 4d (1 sighting)", "cleared (9 sightings)"]


def test_stacked_blocks_never_touch():
    # Schedule's first panel touched the KPI row and OMO's three grids touched each other: each page had to remember a margin.
    css = _src("app/globals.css")
    assert re.search(r"\.content > \.panel, \.content > \.grid12, \.content > \.kpi-strip \{ margin-bottom: var\(--gap\)", css)


def test_the_liquidity_gauge_keeps_its_end_labels_inside_the_panel():
    # 'SDF 7.50' and 'SLF 11.00' were centred on the two ends of the bar, so half of each was cut off.
    src = _src("components/LiquidityInsights.tsx")
    shift = re.search(r"const shift = .*", src).group(0)
    assert "? 0 :" in shift and "? -100 : -50" in shift and src.count("transform: shift(") == 2
    assert 'need${flagged === 1 ? "s" : ""} attention' in src


def test_schedule_does_not_send_the_reader_to_a_horizon_that_is_no_better():
    # "Use the 1Y horizon ... where both sides cover the same window": BB publishes a few weeks of auctions, so 1Y had 1 of 12 months
    # and showed the same notice, with the same advice.
    src = _src("app/schedule/page.tsx")
    assert "Use the <b>1Y</b> horizon" not in src and "nets the days up to {fmtDate(cut)}" in src
