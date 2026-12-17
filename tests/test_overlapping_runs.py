"""The PC's refresh and GitHub's overlap routinely, and both regenerate the same coupon, maturity and ladder rows.

Every run used to delete and re-insert all ~430 maturities and look up ~6,700 coupons one at a time inside ONE transaction, so an
overlapping run waited on the deleted rows past the database's 2-minute limit (15-Dec) and burned ids fast enough to make the
sequence race certain (08, 10, 16-Dec). Each time a whole pipeline step was lost."""
import datetime
import inspect

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import db
import engines.pipeline as pipeline

D = datetime.date
TODAY = datetime.date.today()


def _gsom_row(isin, outstanding):
    return {"isin": isin, "security_name_raw": "BGTB", "security_name_norm": "BGTB", "security_type": "BGTB",
            "issue_date": TODAY - datetime.timedelta(days=700), "maturity_date": TODAY + datetime.timedelta(days=1100),
            "coupon_rate_pct": 10.0, "coupon_frequency": "HFLY", "issue_price": 100.0, "outstanding_bdt_mill": outstanding,
            "settlement_date": TODAY, "market_yield_pct": 10.1, "market_price": 99.0, "data_quality": "OK"}


@pytest.fixture
def runs(monkeypatch):
    """run(page) -> (summary, SQL verbs sent); the session factory is returned for reading back."""
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=__import__("sqlalchemy.pool", fromlist=["StaticPool"]).StaticPool)
    db.Base.metadata.create_all(eng)
    make = sessionmaker(bind=eng)
    monkeypatch.setattr(pipeline, "get_session", make)
    monkeypatch.setattr(pipeline, "init_db", lambda: None)
    monkeypatch.setattr(pipeline, "fetch_auction_rows", lambda a, b: [])
    sent = []
    event.listen(eng, "before_cursor_execute", lambda c, cur, stmt, p, ctx, many: sent.append(stmt))

    def run(page):
        sent.clear()
        monkeypatch.setattr(pipeline, "_fetch_all_gsom_pages", lambda: [dict(r) for r in page])
        summary = pipeline.run_pipeline()
        assert summary["errors"] == []
        return summary, list(sent)
    return run, make


def test_a_maturity_that_did_not_change_is_neither_deleted_nor_given_a_new_id(runs):
    run, make = runs
    page = [_gsom_row(f"BD000000000{i}", 1000.0 * i) for i in range(1, 6)]
    run(page)
    before = {m.isin: (m.id, m.principal_bdt_mill) for m in make().query(db.MaturityEvent)}
    page[0]["outstanding_bdt_mill"] = 9000.0                       # one bond is re-opened
    _, sent = run(page)
    after = {m.isin: (m.id, m.principal_bdt_mill) for m in make().query(db.MaturityEvent)}
    assert after == {**before, "BD0000000001": (before["BD0000000001"][0], 9000.0)}
    assert not [s for s in sent if s.startswith("DELETE FROM maturity_events")]


def test_the_regeneration_does_not_ask_the_database_once_per_row(runs):
    run, _ = runs
    few = len(run([_gsom_row("BD0000000001", 1000.0)])[1])
    many = [s for s in run([_gsom_row(f"BD{i:010d}", 1000.0) for i in range(1, 41)])[1] if s.startswith("SELECT")]
    assert len(many) <= few + 45, "only a NEW security may cost a query of its own; coupons and maturities are loaded once"


def test_each_rewrite_waits_its_turn_before_it_reads_what_it_will_replace():
    """Read first and lock second would rewrite from rows the other run has already replaced."""
    src = inspect.getsource(pipeline.run_pipeline)
    assert src.index('_one_writer(session, "securities")') < src.index("session.query(MtmSnapshot)")
    assert src.index('_one_writer(session, "events")') < src.index("session.query(MaturityEvent)")
    ladder = inspect.getsource(pipeline.rebuild_daily_flows)
    assert ladder.index('_one_writer(session, "ladder")') < ladder.index("session.query(CouponEvent)")


def test_the_turn_is_held_by_the_transaction_never_by_the_session():
    """The database is reached through a transaction pooler: a SESSION lock would stay with a connection handed to someone else."""
    sent = []

    class Bind:
        class dialect: name = "postgresql"

    class S:
        def get_bind(self): return Bind
        def execute(self, stmt, params=None): sent.append(str(stmt))
    pipeline._one_writer(S(), "ladder")
    assert sent == ["SELECT pg_advisory_xact_lock(hashtext(:w))"]
