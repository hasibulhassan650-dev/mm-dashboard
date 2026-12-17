"""A day's call-money figure is final when BB's table was read again on a later day - not because midnight has passed (audit A1-03).

BB's page is a running table with no "final" mark. On 10-Dec-2026 the table was read at 15:37 and again at 17:37 with other figures; had
the 17:37 read not happened, the 15:37 figures would have stood from 00:00 on as the day's final rate, with no word that they were not.
"""
import datetime
import os
import sys

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.append(os.path.join(_ROOT, "api", "routers"))

import callmoney_logic as C          # noqa: E402
import db as dbmod                   # noqa: E402
import insights_logic as I           # noqa: E402

DAY = datetime.date(2026, 12, 10)                         # a Thursday


def dhaka(day, hour, minute=0):
    return datetime.datetime(2026, 12, day, hour, minute) - datetime.timedelta(hours=6)


@pytest.fixture
def s():
    eng = create_engine("sqlite:///:memory:")
    dbmod.Base.metadata.create_all(eng)
    ses = sessionmaker(bind=eng)()
    ses.add(dbmod.CallMoneyRate(trade_date=DAY, product="Overnight", maturity_days=1, amount_crore=4000.0, average_rate_pct=9.3,
                                num_deals=60, ingested_utc=dhaka(10, 15, 37)))
    ses.commit()
    return ses


def read(ses, when, status="ok", rows=90):
    ses.add(dbmod.StepRun(run_utc=when, machine="pc", step="callmoney", status=status, rows_fetched=rows))
    ses.commit()


def test_midnight_alone_does_not_make_a_figure_final(s):
    read(s, dhaka(10, 15, 37))
    st = C.day_status(s, DAY)
    assert st["provisional"] is True and st["read_utc"] == dhaka(10, 15, 37)


def test_a_read_on_a_later_dhaka_day_makes_it_final_even_when_no_value_changed(s):
    """replace-by-date leaves ingested_utc alone when nothing changed; the read itself is the proof."""
    read(s, dhaka(10, 15, 37))
    read(s, dhaka(11, 0, 36))                              # 18:36 UTC, still the 10th in UTC: the Dhaka day decides
    assert C.day_status(s, DAY)["provisional"] is False


@pytest.mark.parametrize("status,rows", [("failed", None), ("empty", 0), ("blocked", 0), ("ok", 0)])
def test_a_later_read_that_brought_no_table_proves_nothing(s, status, rows):
    read(s, dhaka(10, 15, 37))
    read(s, dhaka(11, 9), status=status, rows=rows)
    assert C.day_status(s, DAY)["provisional"] is True


def test_without_a_ledger_the_rows_own_stamp_answers_cautiously(s):
    s.execute(text("DROP TABLE step_runs"))
    s.commit()
    assert C.day_status(s, DAY) == {"provisional": True, "read_utc": dhaka(10, 15, 37)}


def test_no_day_is_not_a_provisional_day(s):
    assert C.day_status(s, None) == {"provisional": False, "read_utc": None}


def test_the_liquidity_verdict_uses_the_same_rule(s):
    """The Call Money page and the liquidity brief must not disagree on whether the same rate is final."""
    read(s, dhaka(10, 15, 37))
    late = datetime.date(2026, 12, 12)
    assert I.insights_block(s, today=late)["regime"]["inputs"]["call"]["provisional"] is True
    read(s, dhaka(11, 0, 36))
    assert I.insights_block(s, today=late)["regime"]["inputs"]["call"]["provisional"] is False


def test_the_route_serves_the_verdict_and_the_read_time():
    src = open(os.path.join(_ROOT, "api", "routers", "callmoney.py"), encoding="utf-8").read()
    assert '"latest_is_provisional": status["provisional"]' in src and '"latest_read_utc"' in src
    page = open(os.path.join(_ROOT, "frontend", "app", "callmoney", "page.tsx"), encoding="utf-8").read()
    assert "fmtTime(data.latest_read_utc)" in page, "a provisional figure says when it was read"
