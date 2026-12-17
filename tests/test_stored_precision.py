"""A figure BB printed must come back from the database as BB printed it, in BB's own unit (found 17-Dec-2026).

Three ways it did not:
  * twelve columns added by ALTER TABLE were REAL (six digits): BB's 19,822.71 cr of repo bids on 08-Dec was shown and exported as 19,822.7;
  * a handful of auction rows carry BB's sale value in another unit, or its average YIELD in the price column;
  * the auction rows were re-stamped on every hourly read although nothing had changed, so "Updated" meant nothing.
"""
import datetime
import os
import re
import sys

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

import calendar_utils                                        # noqa: E402
import db as dbmod                                          # noqa: E402
from db import PrimaryYieldSnapshot as P                    # noqa: E402
from engines.auction_figures import settle                  # noqa: E402
from engines.pipeline import upsert_primary_yield           # noqa: E402
from engines.repair import self_heal                        # noqa: E402

D = datetime.date


@pytest.fixture(autouse=True)
def _calendar(monkeypatch):
    """Working-day rules with no holiday on record, put back afterwards so no other test sees it."""
    for name in ("_holiday_set", "_working_weekend_set"):
        monkeypatch.setattr(calendar_utils, name, set(), raising=False)


@pytest.fixture
def s():
    eng = create_engine("sqlite:///:memory:")
    dbmod.Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)()


def row(**kw):
    return {"snapshot_date": D(2026, 12, 14), "auction_date": D(2026, 12, 13), "issue_date": D(2026, 12, 14), "security_type": "T_BILL",
            "tenor_label": "91D", "tenor_years": 91 / 365.25, "cutoff_yield_pct": 9.0998, "offered_bdt_crore": 7515.24,
            "accepted_bdt_crore": 3000.0, "sale_value_bdt_crore": 2936.83, "weighted_avg_price": 97.8944, "isin": "BD0909125272", **kw}


class TestNoColumnIsSinglePrecision:
    def test_no_migration_adds_a_real_column(self):
        src = open(os.path.join(_ROOT, "db.py"), encoding="utf-8").read()
        assert not re.findall(r"ADD COLUMN[^\"]*\bREAL\b", src), "REAL is sent as six digits; use DOUBLE PRECISION"

    def test_a_real_column_of_ours_is_widened_and_nobody_elses_is(self, monkeypatch):
        """Asked of the database on every start, so a column that slips in later heals too. (The statements fail on SQLite, which is
        how the test sees which ones were sent.)"""
        eng = create_engine("sqlite:///:memory:")
        monkeypatch.setattr(dbmod, "get_engine", lambda: eng)
        monkeypatch.setattr(dbmod, "_already_applied", lambda ddl, *a: "ALTER COLUMN" not in ddl)
        monkeypatch.setattr(dbmod, "_postgres_schema_facts", lambda e: (
            set(), {}, set(), {("omo_transactions", "offered_bdt_crore"), ("omo_transactions", "gone_from_the_model"), ("not_ours", "x")}))
        dbmod.init_db()
        sent = [m for m in dbmod.MIGRATION_ERRORS if "ALTER COLUMN" in m]
        assert len(sent) == 1 and sent[0].startswith("ALTER TABLE omo_transactions ALTER COLUMN offered_bdt_crore TYPE"), sent
        dbmod.MIGRATION_ERRORS.clear()

    def test_widening_prefers_the_figure_bb_printed_and_checks_it_against_the_stored_bits(self):
        sql = dbmod._widen("t", "c")
        assert sql.index("numeric, 2)::float4 = c") < sql.index("numeric, 4)::float4 = c") < sql.index("ELSE c::float8")


class TestTheUnitBbPrinted:
    def test_taka_and_ten_times_are_proven_by_bbs_own_price(self):
        assert settle(2940267776.0, 98.0089, 300.0, 343.0)[0] == pytest.approx(294.0268)
        assert settle(4215.693, 99.4267, 424.0, 784.0)[0] == pytest.approx(421.5693)

    def test_a_sale_larger_than_face_is_devolvement_not_an_error(self):
        """27-Feb-2022 182D: 126.32 cr accepted from bidders, 500 cr sold once the rest was devolved. Nothing to correct."""
        for sale, price, accepted, bids in ((493.455, 98.6885, 126.32, 900.0), (58.7241, 92.1803, 5.5, 5.5), (2936.83, 97.8944, 3000.0, 7515.24)):
            assert settle(sale, price, accepted, bids) == (sale, price, [])

    def test_a_tenfold_sale_inside_the_bids_is_left_alone(self):
        assert settle(990.0, 99.0, 100.0, 1500.0) == (990.0, 99.0, [])

    @pytest.mark.parametrize("price", [12.4218, 10.4756, 0.0])
    def test_a_yield_or_a_zero_in_the_price_column_is_not_a_price(self, price):
        sale, p, notes = settle(3426.02, price, 3500.0, 9000.0)
        assert p is None and sale == 3426.02 and len(notes) == 1

    def test_without_a_price_an_impossible_sale_is_unknown_not_guessed(self):
        """11-May-2009 15Y: 1,550.34 cr sold against 698 cr of bids and no price. Probably 155.03 - and 'probably' is not a figure."""
        assert settle(1550.335, None, 150.0, 698.0)[0] is None
        assert settle(402.835, None, 400.0, 1679.4)[0] == 402.835

    def test_the_parser_settles_what_it_reads(self):
        from fetchers.treasury import _parse_page
        from tests.test_treasury_parse import _FULL
        page = _FULL.replace("<td>105.4081</td>", "<td>8.8012</td>").replace("<td>2937.48</td>", "<td>29374800000</td>")
        got = {r["original_tenor_label"] or r["tenor_label"]: r for r in _parse_page(page, D(2026, 9, 28))}
        assert got["20Y"]["weighted_avg_price"] is None and got["20Y"]["sale_value_bdt_crore"] == 3689.28
        assert got["91D"]["sale_value_bdt_crore"] == pytest.approx(2937.48)

    def test_rows_stored_before_the_rule_are_settled_once_and_reported(self, s):
        for r in (row(), row(auction_date=D(2011, 10, 13), issue_date=D(2011, 10, 16), isin=None, accepted_bdt_crore=300.0,
                             offered_bdt_crore=343.0, sale_value_bdt_crore=2940267776.0, weighted_avg_price=98.0089),
                  row(auction_date=D(2025, 12, 2), issue_date=D(2025, 12, 3), tenor_label="2Y", isin="BD0927171027",
                      accepted_bdt_crore=3500.0, sale_value_bdt_crore=3477.05, weighted_avg_price=10.4756)):
            s.add(P(**r, ingested_utc=datetime.datetime(2026, 1, 1)))
        s.commit()
        out = self_heal(s)
        s.commit()
        assert out["repaired"].get("auction-figure") == 2 and any("2011-10-13" in c for c in out["changes"])
        got = {r.auction_date: r for r in s.query(P).all()}
        assert got[D(2011, 10, 13)].sale_value_bdt_crore == pytest.approx(294.0268)
        assert got[D(2025, 12, 2)].weighted_avg_price is None and got[D(2025, 12, 2)].sale_value_bdt_crore == 3477.05
        assert got[D(2026, 12, 13)].weighted_avg_price == 97.8944
        assert "auction-figure" not in self_heal(s)["repaired"], "a settled row is not settled again"


class TestUpdatedMeansNewData:
    def _as_postgres_returns_it(self, s):
        """Production sends doubles with 15 significant digits; SQLite sends all 17, which is why the old test never saw this."""
        s.execute(text("UPDATE primary_yield_snapshots SET tenor_years = :v"), {"v": float(f"{91 / 365.25:.15g}")})
        s.commit()
        s.expire_all()

    def test_the_next_days_read_of_the_same_figures_is_not_an_update(self, s):
        assert upsert_primary_yield(s, row()) is True
        s.commit()
        first = s.query(P).one().ingested_utc
        self._as_postgres_returns_it(s)
        assert upsert_primary_yield(s, row(snapshot_date=D(2026, 12, 17))) is False
        s.commit()
        assert s.query(P).one().ingested_utc == first

    def test_a_revised_figure_is(self, s):
        upsert_primary_yield(s, row())
        s.commit()
        first = s.query(P).one().ingested_utc
        self._as_postgres_returns_it(s)
        assert upsert_primary_yield(s, row(offered_bdt_crore=7515.25)) is True
        s.commit()
        assert s.query(P).one().ingested_utc > first

    def test_a_monthly_figure_is_stamped_when_bb_revises_it_and_only_then(self, s):
        from db import ReservesMonthly
        from engines.pipeline import apply_changes
        then, now = datetime.datetime(2026, 12, 1), datetime.datetime(2026, 12, 17)
        r = {"month": "2026-11", "gross_reserves_usd_mn": 34048.1, "net_reserves_bpm6_usd_mn": 29231.8}
        s.add(ReservesMonthly(ingested_utc=then, **r))
        s.commit()
        got = s.query(ReservesMonthly).one()
        assert apply_changes(got, r, now) is False and got.ingested_utc == then
        assert apply_changes(got, {**r, "gross_reserves_usd_mn": 34050.0}, now) is True
        assert got.gross_reserves_usd_mn == 34050.0 and got.ingested_utc == now

    def test_no_writer_stamps_a_row_it_did_not_change(self):
        src = open(os.path.join(_ROOT, "weekly_fetch.py"), encoding="utf-8").read()
        assert "existing.ingested_utc = now_utc" not in src, "use engines.pipeline.apply_changes"


class TestTheCorridorIsDrawnToScale:
    def test_every_rate_stands_at_its_own_height(self):
        """SDF at 7.50% was drawn at the bottom edge of a fixed 8-12% scale, so the call rate looked half a point nearer the floor."""
        sys.path.insert(0, os.path.join(_ROOT, "tests"))
        from ts_run import run_ts
        sdf, war, repo, slf = run_ts("lib/analytics", "(() => { const p = T.corridorScale([7.5, 9.5, 11, 9.41]); return [7.5, 9.41, 9.5, 11].map(p); })()")
        assert 0 < slf < repo < war < sdf < 100, "no rate is clamped to an edge"
        assert (sdf - war) / (sdf - slf) == pytest.approx((9.41 - 7.5) / (11 - 7.5)), "distances are proportional to the rates"
