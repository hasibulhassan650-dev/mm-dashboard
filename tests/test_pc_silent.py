"""The desk PC is the only machine BB lets in; GitHub's blocked runs keep the refresh timestamp fresh. A silent PC must be
its own alarm, judged on the PC's own rows and in WORKING days (a weekend off is not an outage)."""
import datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import db as dbmod
import validate


def _run(monkeypatch, pc_hours_ago, github_hours_ago=0.5):
    eng = create_engine("sqlite:///:memory:")
    dbmod.Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    now = datetime.datetime.utcnow()
    if pc_hours_ago is not None:
        s.add(dbmod.StepRun(run_utc=now - datetime.timedelta(hours=pc_hours_ago), machine="pc", step="callmoney", status="ok"))
    s.add(dbmod.StepRun(run_utc=now - datetime.timedelta(hours=github_hours_ago), machine="github", step="callmoney", status="blocked"))
    s.commit()
    monkeypatch.setattr(validate, "get_session", lambda: s)
    v = validate.integrity_check()
    return v


def test_a_recent_pc_row_is_quiet_even_when_github_is_blocked(monkeypatch):
    v = _run(monkeypatch, 1)
    assert not [x for x in v["issues"] + v["notices"] if x.startswith("pc-silent")]


def test_a_pc_silent_for_days_is_loud_though_github_keeps_running(monkeypatch):
    v = _run(monkeypatch, 24 * 6)               # six days: at least two working days whatever today is
    assert any(x.startswith("pc-silent") for x in v["issues"]), "GitHub's hourly runs must not hide a silent PC"


def test_a_pc_that_never_reported_is_noticed(monkeypatch):
    v = _run(monkeypatch, None)
    assert any(x.startswith("pc-silent") for x in v["notices"])


# ── the early alarm (pc_silent_verdict) ─────────────────────────────────────────────────────────────────────────────
# 1-2 Dec 2026: the PC did not run for two working days and the old rule (a notice until 2 working days) emailed nothing,
# while repo and FX rates - pages that keep only the latest day - lost both days for good. A silent PC during BB's hours
# on a working day must be a defect within hours, unless the Bangladesh proxy is reading BB in its place.
_U = datetime.datetime


def test_three_hours_silent_on_a_working_afternoon_is_a_defect():
    # Wed 2-Dec-2026 14:00 Dhaka = 08:00 UTC; PC last seen 4h earlier
    v = validate.pc_silent_verdict(_U(2026, 12, 2, 4), None, _U(2026, 12, 2, 8), set())
    assert v and v[0] == "defect"


def test_a_proxy_reading_bb_meanwhile_holds_the_alarm():
    v = validate.pc_silent_verdict(_U(2026, 12, 2, 4), _U(2026, 12, 2, 7), _U(2026, 12, 2, 8), set())
    assert v is None


def test_a_stale_proxy_run_does_not_hold_it():
    v = validate.pc_silent_verdict(_U(2026, 12, 2, 0), _U(2026, 12, 2, 1), _U(2026, 12, 2, 8), set())
    assert v and v[0] == "defect"


def test_the_weekend_is_not_an_outage():
    # Fri 4-Dec-2026 14:00 Dhaka, PC off since Thursday evening
    v = validate.pc_silent_verdict(_U(2026, 12, 3, 13), None, _U(2026, 12, 4, 8), set())
    assert v is None


def test_a_gazetted_holiday_is_not_an_outage():
    v = validate.pc_silent_verdict(_U(2026, 12, 15, 22), None, _U(2026, 12, 16, 8), {datetime.date(2026, 12, 16)})
    assert v is None


def test_the_night_is_not_an_outage():
    # Wed 2-Dec-2026 02:00 Dhaka (20:00 UTC on the 1st), PC off since 21:00 Dhaka
    v = validate.pc_silent_verdict(_U(2026, 12, 1, 15), None, _U(2026, 12, 1, 20), set())
    assert v is None


def test_two_working_days_silent_is_a_defect_even_with_a_proxy():
    """The proxy is the backup, not the plan: a PC gone for two working days is still the owner's to fix."""
    v = validate.pc_silent_verdict(_U(2026, 11, 30, 4), _U(2026, 12, 2, 7), _U(2026, 12, 2, 8), set())
    assert v and v[0] == "defect"
