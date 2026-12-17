"""31-Mar-2026: BB's OMO release was never read, and its press list no longer reaches back that far. BB files releases as
pr<number>_<date>.pdf in order, so the missing one is between its neighbours' numbers - and only the file itself may say so."""
import datetime
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import calendar_utils
import db as dbmod
from db import DataAbsence, DataChange, HolidayCalendar, OMOTransaction
from engines import omo_holes as H

D = datetime.date
NOW = datetime.datetime(2026, 12, 17, 4, 0)
HOLE = D(2026, 3, 31)


class Resp:
    def __init__(self, status=200, content=b"%PDF-1.7"):
        self.status_code, self.content = status, content


def _omo(d, pdf):
    return OMOTransaction(transaction_date=d, maturity_date=d, instrument="SDF", tenor_label="1D", tenor_days=1, accepted_bdt_crore=1.0,
                          rate_pct=8.0, direction="ABSORPTION", source_pdf=pdf, ingested_utc=NOW)


@pytest.fixture
def s():
    calendar_utils.load_calendar_rows([HolidayCalendar(calendar_date=D(2026, 12, 16), holiday_name="Victory Day", holiday_type="GAZETTED")])
    eng = create_engine("sqlite:///:memory:"); dbmod.Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    s.add(_omo(D(2026, 3, 30), H.BASE + "pr14001_20260331.pdf")); s.add(_omo(D(2026, 4, 1), H.BASE + "pr14006_20260402.pdf"))
    for d in (D(2026, 3, 30), HOLE, D(2026, 4, 1)):
        s.add(dbmod.CallMoneyRate(trade_date=d, product="Overnight", maturity_days=1, amount_crore=1.0, ingested_utc=NOW))
    s.commit()
    return s


def _run(s, answer, now=NOW, parse=None, machine="pc"):
    asked, stored = [], []
    out = H.heal_omo_holes(s, now, get=lambda u: asked.append(u) or answer(u), pause=0, machine=machine,
                           parse=parse or (lambda b, hint, url: [{"transaction_date": HOLE}] if "pr14004_20260401" in url else []),
                           store=lambda sess, rows, n: stored.extend(rows))
    s.commit()
    return out, [u.rsplit("/", 1)[1] for u in asked], stored


def test_the_release_is_found_under_bbs_own_number_and_stored(s):
    out, asked, stored = _run(s, lambda u: Resp())
    assert asked == ["pr14002_20260401.pdf", "pr14003_20260401.pdf", "pr14004_20260401.pdf"], "stops at the release"
    assert stored == [{"transaction_date": HOLE}] and "stored" in out[0]
    assert H.found_days(s) == {HOLE} and s.query(DataAbsence).count() == 0


def test_a_file_counts_only_for_the_day_printed_in_it(s):
    _, _, stored = _run(s, lambda u: Resp(), parse=lambda b, hint, url: [{"transaction_date": D(2026, 4, 1)}] if "14004" in url else [])
    assert stored == [], "a neighbour's release must never be stored as the missing day's"


def test_every_number_answered_and_none_is_it_is_bbs_omission_with_the_evidence(s):
    out, asked, stored = _run(s, lambda u: Resp(404) if "0402" in u else Resp(), parse=lambda *a: [])
    assert len(asked) == 8 and not stored                       # 4 numbers x the two days it could have been published
    a = s.query(DataAbsence).one()
    assert (a.dataset, a.absent_date, a.kind) == ("omo", HOLE, "bb_omission")
    assert "pr14001 and pr14006" in a.reason and "pr14002_20260401.pdf: another document" in a.reason and "no such file" in a.reason
    assert _run(s, lambda u: pytest.fail("asked again"), now=NOW + datetime.timedelta(days=5))[0] == [], "a settled day is settled"


@pytest.mark.parametrize("answer", [lambda u: Resp(403, b"<html>maintenance"), lambda u: Resp(200, b"<html>Please enable JavaScript"),
                                    lambda u: (_ for _ in ()).throw(TimeoutError())])
def test_a_request_bb_did_not_answer_proves_nothing(s, answer):
    out, asked, stored = _run(s, answer)
    assert len(asked) == 1 and not stored and s.query(DataAbsence).count() == 0
    assert json.loads(s.query(DataChange).one().detail)["conclusive"] is False
    assert _run(s, lambda u: pytest.fail("hammered"), now=NOW + datetime.timedelta(hours=1))[0] == []
    assert _run(s, lambda u: Resp(), now=NOW + datetime.timedelta(days=4))[2], "tried again some days later"


def test_the_clouds_no_answer_does_not_cancel_the_pcs_try(s):
    # 17-Dec-2026: GitHub, which BB challenges, asked first at 04 UTC, got no answer, and the PC would have waited three days.
    _run(s, lambda u: Resp(200, b"<html>Please enable JavaScript"), machine="github")
    assert _run(s, lambda u: pytest.fail("hammered"), now=NOW + datetime.timedelta(hours=7), machine="github")[0] == []
    assert _run(s, lambda u: Resp(), now=NOW + datetime.timedelta(hours=2), machine="pc")[2], "the PC asks for itself"


def test_a_gap_too_wide_to_ask_for_is_left_alone(s):
    s.query(OMOTransaction).filter_by(transaction_date=D(2026, 4, 1)).one().source_pdf = H.BASE + "pr14031_20260402.pdf"; s.commit()
    assert _run(s, lambda u: pytest.fail("30 numbers"))[0] == []


def test_a_recent_day_is_left_to_the_hourly_listing(s):
    assert H.missing_days(s, D(2026, 4, 5)) == [] and H.missing_days(s, D(2026, 12, 17)) == [HOLE]


def test_a_day_recorded_from_the_press_list_is_looked_for_too_and_retired_when_found(s, tmp_path):
    from engines import absences
    s.add(DataAbsence(dataset="omo", absent_date=HOLE, kind="bb_omission", reason="not in the press list", checks=1)); s.commit()
    H.heal_omo_holes(s, NOW, get=lambda u: Resp(), pause=0, parse=lambda b, h, u: [{"transaction_date": HOLE}] if "14004" in u else [],
                     store=lambda sess, rows, n: sess.add(_omo(HOLE, H.BASE + "pr14004_20260401.pdf"))); s.commit()
    assert s.query(DataAbsence).count() == 0
    f = tmp_path / "k.yaml"
    f.write_text("absences:\n  - {dataset: omo, date: 2026-03-31, kind: bb_omission, source: x, reason: not in the press list}\n", encoding="utf-8")
    assert absences.sync_known_absences(s, str(f)) == {"recorded": [], "errors": []}, "the hand-written note is out of date, not an error"


def test_the_guardian_says_what_was_done():
    import pathlib, sys
    sys.path.append(str(pathlib.Path(__file__).resolve().parent.parent / "api" / "routers"))
    from doctor_logic import doctor_sentence
    say = lambda **d: doctor_sentence(H.CLASS, json.dumps({"day": "2026-03-31", "answers": {"a": "x"}, **d}), 1)
    assert "stored" in say(found="u", conclusive=True) and "BB issued none" in say(found=None, conclusive=True)
    assert "tried again" in say(found=None, conclusive=False)


def test_a_declared_working_saturday_keeps_its_own_date(monkeypatch):
    """The parser moved every Saturday date to the URL's date; 17-Oct-2026 was a declared working day."""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parent.parent / "fetchers" / "omo.py").read_text(encoding="utf-8")
    assert "if txn_date.weekday() in (4, 5) and not is_working_day(txn_date):" in src
