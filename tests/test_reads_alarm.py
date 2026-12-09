"""A BB page that NO machine can read must raise the alarm within hours, not a day later.

08-Dec-2026: BB changed its pages at ~09:30 UTC and every read on both machines came back empty. The PC was off, so GitHub was
the only reader - and three rules written when BB's firewall always blocked GitHub kept the alarm silent for 29 hours:
  1. the step ledger ignored GitHub's empty reads, so open_failures stayed [] through 43 empty call-money reads;
  2. only the freshness rule could fire, and it needs a whole working day missing (it fired 14:38 UTC on 09-Dec);
  3. pc_covered() counted only 'failed' rows, so a PC run that read NOTHING ('empty') would still let GitHub skip its read.
GitHub has read BB itself since bb_request, so its empty read now counts once it has PROVEN it can read the step.
"""
import datetime
import types

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import db as dbmod
import fetchers.bb_proxy as P
import validate as V
from engines import failures as F
from engines.step_ledger import current_streak, step_health, GITHUB_PROVEN_DAYS

BREAK = datetime.datetime(2026, 12, 8, 9, 36)


def _row(minutes_after_break, machine, status, fetched=None, step="callmoney"):
    return types.SimpleNamespace(run_utc=BREAK + datetime.timedelta(minutes=minutes_after_break), machine=machine,
                                 status=status, rows_fetched=fetched, step=step, error_class=None, error=None)


GOOD_GITHUB = _row(-66, "github", "ok", fetched=97)             # 08:30 UTC: GitHub read 97 rows
EMPTIES = [_row(60 * i, "github", "empty", fetched=0) for i in range(3)]


# ── 1. the ledger ──────────────────────────────────────────────────────────────

def test_github_empty_reads_after_github_proved_it_can_read_are_a_failure_streak():
    st = current_streak([GOOD_GITHUB] + EMPTIES, BREAK + datetime.timedelta(hours=2))
    assert st is not None and st["attempts"] == 3 and st["class"] == F.EMPTY


def test_github_empty_reads_without_proof_say_nothing_against_the_step():
    """BB still firewalls some pages on GitHub's runner: those empties are the firewall, not a broken page."""
    assert current_streak(EMPTIES, BREAK + datetime.timedelta(hours=2)) is None
    old_proof = _row(-60 * 24 * (GITHUB_PROVEN_DAYS + 1), "github", "ok", fetched=97)
    assert current_streak([old_proof] + EMPTIES, BREAK + datetime.timedelta(hours=2)) is None


def test_a_proven_streak_keeps_counting_past_the_proof_window():
    """Otherwise a week-long outage would close its own alarm when the last good read ages out."""
    later = [_row(60 * 24 * (GITHUB_PROVEN_DAYS + 2), "github", "empty", fetched=0)]
    st = current_streak([GOOD_GITHUB] + EMPTIES + later, later[0].run_utc)
    assert st["attempts"] == 4


def test_a_good_read_ends_the_streak():
    ok = _row(200, "github", "ok", fetched=11)
    assert current_streak([GOOD_GITHUB] + EMPTIES + [ok], ok.run_utc) is None


def _session(rows):
    eng = create_engine("sqlite:///:memory:")
    dbmod.Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    for r in rows:
        s.add(dbmod.StepRun(run_utc=r.run_utc, machine=r.machine, step=r.step, status=r.status, rows_fetched=r.rows_fetched))
    s.commit()
    return s


def test_step_health_is_not_healthy_when_github_read_nothing_after_its_last_good_read():
    s = _session([GOOD_GITHUB] + EMPTIES)
    known, healthy, bad = step_health(s, "callmoney", BREAK + datetime.timedelta(hours=2, minutes=5))
    assert known and not healthy and bad.machine == "github"


# ── 2. the verdict ─────────────────────────────────────────────────────────────

def _failure(attempts, cls=F.EMPTY, step="callmoney"):
    return {"step": step, "class": cls, "machine": "github", "first_failed_utc": "2026-12-08 09:36:02",
            "attempts": attempts, "last_error": None}


def test_three_runs_reading_nothing_is_a_defect():
    msgs = V.reads_failing([_failure(3)], outage=None)
    assert len(msgs) == 1 and msgs[0].startswith("callmoney: nothing read from Bangladesh Bank since 2026-12-08 09:36")


def test_fewer_runs_bb_outage_and_non_daily_steps_are_not_this_rules():
    assert V.reads_failing([_failure(V.READS_FAILING_RUNS - 1)], outage=None) == []
    assert V.reads_failing([_failure(9)], outage={"state": "maintenance"}) == []
    assert V.reads_failing([_failure(9, cls=F.BB_DOWN)], outage=None) == []
    assert V.reads_failing([_failure(9, step="sukuk")], outage=None) == []


def test_integrity_check_reports_it():
    src = (V.__file__ and open(V.__file__, encoding="utf-8").read())
    assert 'for msg in reads_failing(open_failures, _outage):' in src and 'add("reads", msg)' in src


# ── 3. GitHub must not skip because the PC "covered" an hour in which it read nothing ──

NOW = datetime.datetime(2026, 12, 9, 15, 30)


def _ledger(monkeypatch, rows):
    eng = create_engine("sqlite:///:memory:")
    dbmod.Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    for step, status in rows:
        s.add(dbmod.StepRun(run_utc=NOW - datetime.timedelta(minutes=20), machine="pc", step=step, status=status))
    s.commit()
    monkeypatch.setattr(dbmod, "get_session", lambda: sessionmaker(bind=eng)())


def test_a_pc_run_that_read_nothing_from_a_daily_page_is_not_cover(monkeypatch):
    _ledger(monkeypatch, [("callmoney", "empty"), ("omo", "ok")])
    assert P.pc_covered(NOW) is False


def test_an_empty_non_daily_step_does_not_cancel_cover(monkeypatch):
    _ledger(monkeypatch, [("callmoney", "ok"), ("bgiib", "empty")])
    assert P.pc_covered(NOW) is True
