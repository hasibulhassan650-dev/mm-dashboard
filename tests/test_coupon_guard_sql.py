"""The coupon guard (validate.py, 'coupon amounts') now lets the database pick out the suspect coupons so the ~6,700 good
ones are not sent over the network every hour (Supabase free-plan egress). The rule must not loosen: a coupon that does not
equal face x rate / payments-per-year is still a defect - the 4608 vs 4621 day-count bug is the case it exists for -
and a correct one is still silent."""
import datetime
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import db as dbmod


def _coupons(monkeypatch, rows):
    import validate
    eng = create_engine("sqlite:///:memory:")
    dbmod.Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    for isin, amount, method in rows:
        s.add(dbmod.CouponEvent(isin=isin, scheduled_date=datetime.date(2027, 3, 1), payment_date=datetime.date(2027, 3, 1),
                                amount_bdt_mill=amount, coupon_rate_used_pct=12.0, outstanding_used_bdt_mill=76800.0,
                                calc_method=method))
    s.commit()
    monkeypatch.setattr(validate, "get_session", lambda: s)
    return [i for i in validate.integrity_check()["issues"] if i.startswith("coupons")]


def test_a_day_count_coupon_is_still_flagged_and_a_correct_one_is_not(monkeypatch):
    # 76,800 x 12% / 2 = 4,608 (half-yearly); /4 = 2,304 (quarterly)
    found = _coupons(monkeypatch, [("BD0000000001", 4608.0, "APPROX_HFLY"),     # correct
                                   ("BD0000000002", 4621.0, "APPROX_HFLY"),     # the day-count bug
                                   ("BD0000000003", 2304.0, "APPROX_QTLY"),     # correct, quarterly
                                   ("BD0000000004", 4608.0, "APPROX_QTLY")])    # half-yearly amount on a quarterly bond
    assert any("BD0000000002" in f for f in found) and any("BD0000000004" in f for f in found), found
    assert not any("BD0000000001" in f or "BD0000000003" in f for f in found), found


def test_the_tolerance_is_unchanged_at_its_edge(monkeypatch):
    # tolerance = max(0.5, 0.1% of 4,608 = 4.608): 4.6 off passes, 4.7 off is a defect
    found = _coupons(monkeypatch, [("BD0000000005", 4608.0 + 4.6, "APPROX_HFLY"),
                                   ("BD0000000006", 4608.0 + 4.7, "APPROX_HFLY")])
    assert any("BD0000000006" in f for f in found) and not any("BD0000000005" in f for f in found), found
