"""What the pages print: names a reader knows, BB's own figures, one date format (audit A3-09, A3-12, A4-14, R-10 to R-14)."""
import datetime
import pathlib
import re
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
FRONT = ROOT / "frontend"
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT / "api"))   # appended: api/db.py must not shadow the root db

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import db as dbmod
from routers import flows, insights_logic, press_logic
from tests.ts_run import run_ts

D = datetime.date


def _tsx():
    return [p for d in ("app", "components") for p in (FRONT / d).rglob("*.tsx")]


# ---- names ----

def test_a_reader_sees_names_not_database_codes():
    assert run_ts("lib/tenor", '["3Y_FRTB","10Y","91D"].map(T.tenorLabel)') == ["3Y FRTB", "10Y", "91D"]
    assert run_ts("lib/tenor", '["T_BILL","T_BOND","FRTB"].map(T.typeLabel)') == ["T-Bill", "T-Bond", "FRTB"]
    # "AR" means nothing to a reader; a facility BB introduces tomorrow still shows, under its own code
    assert run_ts("lib/terminal", '["CB_REPO","AR","NEW_LINE"].map(T.omoLabel)') == ["Repo", "Assured Repo", "NEW LINE"]


def test_no_page_prints_a_raw_type_tenor_or_facility_code():
    # The sites were fixed one by one (35 of them); a new table copied from an old snippet would bring "T_BILL" back.
    raw = re.compile(r">\s*\{[\w.!?]+\.(security_type|tenor_label|instrument)(\s*\?\?\s*\"—\")?\}")
    schemes = "liquidity-watch"                          # there `instrument` is the name of a refinance scheme, not an OMO code
    omo_tenor = re.compile(r"\{[ot]\.tenor_label")       # OMO tenors are plain ("7D", "1D")
    bad = [f"{p.relative_to(FRONT).as_posix()}: {m.group(0)}" for p in _tsx() if schemes not in p.as_posix()
           for m in raw.finditer(p.read_text(encoding="utf-8")) if not omo_tenor.search(m.group(0))]
    assert not bad, bad


def test_the_press_headline_and_the_insights_use_the_same_names():
    row = {"original_tenor_label": "3Y_FRTB", "tenor_label": "3Y_FRTB", "original_tenor_years": 3, "cutoff_yield_pct": 9.0,
           "accepted_bdt_crore": 1000, "sale_value_bdt_crore": None}
    assert press_logic.headline_auction([row])["headline"].startswith("3Y FRTB ")
    assert [insights_logic.OL.facility_name(k) for k in ("AR", "CB_REPO", "SLS")] == ["Assured Repo", "CB Repo", "SLS"]
    from engines import morning_brief
    assert morning_brief._name("AR") == "Assured Repo"


def test_a_page_outside_the_menu_is_not_headed_overview():
    got = run_ts("components/terminal/nav", '["/drilldown", "/nope", "/omo", "/"].map(T.navByPath).map((n) => [n.label, n.href])')
    assert got == [["Day Detail", "/cashflows"], ["Page not found", "/nope"], ["OMO", "/omo"], ["Overview", "/"]]


# ---- figures ----

def test_an_amount_is_never_rounded_to_a_crore_and_then_printed_with_two_decimals():
    # "129.00" is not what BB published; 128.94 is.
    bad = [p.relative_to(FRONT).as_posix() for p in _tsx() if re.search(r"Math\.round\([^()]*accepted_bdt_crore", p.read_text(encoding="utf-8"))]
    assert not bad, bad
    omo = (FRONT / "components/terminal/views/OmoView.tsx").read_text(encoding="utf-8")
    assert "Math.round(vals" not in omo and "cr2(vals[i] || 0)" in omo


def test_the_overview_lists_every_tenor_on_the_curve():
    # .slice(0, 6) kept the six shortest, so 5Y, 10Y, 15Y and 20Y auctions never appeared there
    page = (FRONT / "app/page.tsx").read_text(encoding="utf-8")
    block = page[page.index("const secAuctions"):page.index("const data: OverviewData")]
    assert ".slice(" not in block and "fmtDate(r.auction_date)" in block


def test_an_outflow_of_nothing_is_not_minus_zero():
    assert run_ts("lib/format", "[T.fmtNum(-0, 2), T.fmtNum(-0.001, 2), T.fmtNum(-0.01, 2), T.fmtNum(1357.2, 2)]") == ["0.00", "0.00", "-0.01", "1,357.20"]


def test_an_axis_tick_carries_no_binary_noise():
    assert run_ts("lib/format", "[11.209999999999999, 9, 0.30000000000000004].map(T.axisNum)") == ["11.21", "9", "0.3"]
    bare = re.compile(r"tickFormatter=\{\(?v\)? => `\$?\$\{v\}")
    assert not [p.name for p in _tsx() if bare.search(p.read_text(encoding="utf-8"))]
    assert not [p.name for p in _tsx() if 'tick={{ fill: "var(--border)"' in p.read_text(encoding="utf-8")]   # axis labels nobody can read


def test_a_curve_that_dips_is_not_called_upward():
    # 15-Dec: the long end stood above the short end, so the page said "Upward" of a curve whose 2Y was 75 bps under its 91D
    shape = lambda ys: run_ts("lib/terminal", f'T.curveShape(["14D","91D","2Y","3Y_FRTB","20Y"], {ys})')
    dip = shape([8.97, 9.10, 8.35, 9.00, 9.60])
    assert dip["text"] == "Upward with a dip: 2Y is 75 bps below 91D" and dip["tone"] == ""
    assert shape([8.0, 8.5, 9.0, 9.5, 10.0])["text"] == "Upward"
    assert shape([10.0, 9.5, 9.0, 8.5, 8.0])["text"] == "Inverted"
    assert shape([10.0, 9.0, 9.5, 8.5, 8.0])["text"] == "Inverted with a hump: 2Y is 50 bps above 91D"


# ---- the day drilldown ----

@pytest.fixture
def day(monkeypatch):
    eng = create_engine("sqlite:///:memory:")
    dbmod.Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()

    def get(date):
        s.commit()
        monkeypatch.setattr(flows, "get_session", lambda: s)
        return flows.get_drilldown(date=date, cum_from=None)
    return s, get


def test_prev_and_next_step_over_a_bank_holiday_and_onto_a_declared_working_saturday(day):
    s, get = day
    s.add(dbmod.HolidayCalendar(calendar_date=D(2026, 12, 16), holiday_name="Victory Day", holiday_type="GAZETTED"))
    s.add(dbmod.HolidayCalendar(calendar_date=D(2026, 12, 19), holiday_name="Working Saturday", holiday_type="WORKING_DAY"))
    s.add(dbmod.HolidayCalendar(calendar_date=D(2026, 12, 14), holiday_name="Hill districts", holiday_type="REGIONAL_HOLIDAY"))
    thu = get("2026-12-17")
    assert (thu["prev_workday"], thu["next_workday"], thu["closed_reason"]) == ("2026-12-15", "2026-12-19", None)
    assert get("2026-12-16")["closed_reason"] == "Victory Day"
    assert get("2026-12-18")["closed_reason"] == "weekend" and get("2026-12-19")["closed_reason"] is None
    assert get("2026-12-15")["prev_workday"] == "2026-12-14" and get("2026-12-14")["closed_reason"] is None   # regional: banks open
    page = (FRONT / "app/drilldown/page.tsx").read_text(encoding="utf-8")
    assert "data.prev_workday ??" in page and "data.next_workday ??" in page


def test_two_deals_at_different_rates_are_two_rows_not_the_lower_rate_for_both(day):
    s, get = day
    for rate, cr, dealt in ((9.5, 100.0, D(2026, 12, 8)), (10.25, 40.0, D(2026, 12, 9))):
        s.add(dbmod.OMOTransaction(transaction_date=dealt, maturity_date=D(2026, 12, 15), instrument="AR", direction="INJECTION",
                                   tenor_days=7, tenor_label="7D", rate_pct=rate, accepted_bdt_crore=cr, offered_bdt_crore=cr))
    got = {(r["rate_pct"], r["transacted_from"], r["crore"]) for r in get("2026-12-15")["omo"]}
    assert got == {(9.5, "2026-12-08", 100.0), (10.25, "2026-12-09", 40.0)}


def test_the_drilldown_speaks_one_unit():
    page = (FRONT / "app/drilldown/page.tsx").read_text(encoding="utf-8")
    assert "BDT million" not in page and "(mn)" not in page


def test_a_day_whose_operations_are_not_published_has_no_total_net():
    # 15-Dec showed "TOTAL NET -21,705.78": the maturities alone, before BB's operations of that day were known
    page = (FRONT / "app/drilldown/page.tsx").read_text(encoding="utf-8")
    assert 'liq.omo_complete ? "TOTAL NET" : "KNOWN SO FAR, NET"' in page and 'liq.omo_complete ? "OMO NET" : "OMO MATURING, NET"' in page


# ---- dates ----

def test_liquidity_today_says_which_day_its_call_rate_is_from():
    # 17-Dec, the day after Victory Day: the verdict under "Liquidity today" rested on 15-Dec's call money without saying so
    r = insights_logic.regime({"rate": 9.41, "date": "2026-12-15"}, {"repo": 9.5, "slf": 11.0, "sdf": 7.5},
                              {"date": "2026-12-13", "injection_crore": 5816, "sdf_crore": 3803})
    assert r["why"][0].startswith("overnight call money (15 Dec 26) 9.41%") and r["why"][1].startswith("on 13 Dec 26 ")


def test_a_news_line_is_never_cut_mid_word():
    summary = "Bangladesh Bank launched a Tk 5,000 crore revolving refinancing fund for CMSME working capital financing in July 2026."
    reg = insights_logic.regime(None, None, None)
    out = insights_logic.rank_insights(reg, {"movers": [], "fx": {}, "securities": {}}, [], {}, {"events": [{"id": 1, "summary": summary}]},
                                       None, None, None)
    assert [s["headline"] for s in out if s["id"] == "news_1"] == ["News: " + summary]


def test_no_table_prints_an_iso_date():
    bad = [p.relative_to(FRONT).as_posix() for p in _tsx() if re.search(r">\s*\{String\([\w.]+\)\.slice\(0, 10\)\}", p.read_text(encoding="utf-8"))]
    assert not bad, bad
