"""
Severity and the issue ledger.

Sep/Oct-2026: the integrity gate failed the build on ANY issue, so Bangladesh
Bank being late with two publications turned every refresh red — about 28 runs
a day for things nobody could act on. Meanwhile the daily digest, the one alarm
meant to be read, had died on its first run. A real failure would have been
indistinguishable from that wallpaper.

The fix is a distinction these tests pin down: stale data because BB has not
published (waiting — visible, aged, never red) versus stale data because OUR
fetch is broken (defect — always red). They are opposite problems that look
identical in the data, and the evidence that separates them is whether our own
fetch step ran without error.
"""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import db as dbmod
import validate
from db import InterbankRepo, PipelineRun, PrimaryYieldSnapshot, DataIssue
from engines.guardian import record, record_repairs, open_issues, fingerprint

D = datetime.date
NOW = datetime.datetime.utcnow


def _mem():
    eng = create_engine("sqlite:///:memory:")
    dbmod.Base.metadata.create_all(eng)
    return eng, sessionmaker(bind=eng)()


def _working_days_ago(age: int) -> datetime.date:
    """A date exactly `age` WORKING days before today.

    Counting calendar days here made these tests depend on the weekday they
    ran on: six calendar days is four working days from a Wednesday and five
    from a Thursday, which is either side of the escalation boundary. The suite
    passed on 10-Oct and failed on 15-Oct with nothing changed but the date,
    which is a test defect, not a code one — and precisely the sort that gets
    "fixed" by loosening the threshold it was meant to protect.
    """
    import engines.expectations as _EX
    d = D.today()
    while _EX.working_days_between(d, D.today(), set()) < age:
        d -= datetime.timedelta(days=1)
    return d


def _stale_repo(s, age=3):
    """A repo row stale enough to trip the freshness rule but still INSIDE the
    dataset's tolerance, so it is BB being late rather than us being broken.

    Working-day ages: the rule fires past 2 and escalates past 4, so 3 is
    unambiguously inside the waiting band on every weekday of the year.
    """
    s.add(InterbankRepo(trade_date=_working_days_ago(age),
                        num_deals=30, amount_crore=2979.24, tenor_min_days=1,
                        tenor_max_days=7, rate_min_pct=8.5, rate_max_pct=8.95,
                        war_pct=8.8, ingested_utc=NOW()))


def _run(s, *, hours_ago=1.0, errors=None, guardian_ran=True):
    """A refresh run. Production always stores a quality payload carrying the
    guardian's ledger result; `guardian_ran=False` models the case where the
    guardian did not run at all, which the heartbeat has to catch."""
    quality = {"ok": True, "issue_count": 0}
    if guardian_ran:
        quality["ledger"] = {"opened": 0, "resolved": 0, "open_now": 0}
    s.add(PipelineRun(run_utc=NOW() - datetime.timedelta(hours=hours_ago), kind="refresh",
                      errors=json.dumps(errors) if errors else None, elapsed_sec=10,
                      quality=json.dumps(quality)))


def _check(monkeypatch, eng):
    monkeypatch.setattr(validate, "get_session", lambda: sessionmaker(bind=eng)())
    return validate.integrity_check()


def _repo_lines(rep, key):
    return [x for x in rep[key] if x.startswith("freshness: repo")]


class TestSeverity:
    def test_bb_late_is_waiting_and_does_not_fail_the_build(self, monkeypatch):
        # Our fetch ran an hour ago and reported no error for this step, and the
        # gap is still within the dataset's tolerance, so this is BB being late.
        # It must be visible but must NOT turn the build red.
        eng, s = _mem(); _stale_repo(s); _run(s); s.commit()
        rep = _check(monkeypatch, eng)
        assert _repo_lines(rep, "waiting"), rep["waiting"]
        assert not _repo_lines(rep, "issues")
        assert rep["waiting_count"] >= 1

    def test_our_broken_fetch_is_a_defect_and_does_fail_the_build(self, monkeypatch):
        # Same stale data, but our own step errored — now it is ours to fix.
        eng, s = _mem(); _stale_repo(s)
        _run(s, errors=["interbank_repo: HTTPError 503"]); s.commit()
        rep = _check(monkeypatch, eng)
        assert _repo_lines(rep, "issues"), rep["issues"]
        assert not _repo_lines(rep, "waiting")
        assert rep["ok"] is False

    def test_the_same_staleness_reclassifies_when_the_fetch_breaks(self, monkeypatch):
        # The heart of the change: identical data, opposite verdicts, decided
        # only by whether OUR fetch is working.
        eng, s = _mem(); _stale_repo(s); _run(s); s.commit()
        assert _repo_lines(_check(monkeypatch, eng), "waiting")

        s.query(PipelineRun).delete()
        _run(s, errors=["interbank_repo: connection refused"]); s.commit()
        after = _check(monkeypatch, eng)
        assert _repo_lines(after, "issues") and not _repo_lines(after, "waiting")

    def test_a_dead_pipeline_makes_everything_our_defect(self, monkeypatch):
        # If the refresh has not run at all, nothing can be blamed on BB —
        # we have no evidence we even looked.
        eng, s = _mem(); _stale_repo(s); _run(s, hours_ago=100); s.commit()
        rep = _check(monkeypatch, eng)
        assert _repo_lines(rep, "issues") and not _repo_lines(rep, "waiting")

    def test_waiting_expires_into_a_defect(self, monkeypatch):
        """The failure this whole split got wrong.

        For eleven days OMO data was missing while the fetch reported success,
        so the staleness stayed `waiting` -- which never fails a build and never
        alerts. validate's own message even called the gap implausible. Beyond
        the dataset's tolerance the verdict must flip, however healthy the fetch
        claims to be: 'BB is a day late' and 'BB has stopped publishing' look
        identical in the data, and only elapsed time separates them.
        """
        eng, s = _mem()
        _stale_repo(s, age=8)            # far beyond a daily series' tolerance of 4
        _run(s)                          # and OUR fetch says it is fine
        s.commit()
        rep = _check(monkeypatch, eng)
        esc = [i for i in rep["issues"] if i.startswith("freshness: repo")]
        assert esc, f"11 days stale must escalate, got waiting={rep['waiting']}"
        assert "ESCALATED" in esc[0]
        assert not _repo_lines(rep, "waiting"), "it must leave waiting entirely"

    def test_the_escalation_says_whose_fault_it_is(self, monkeypatch):
        # A fetch that reports success while storing nothing is succeeding at
        # fetching nothing; the message has to say so or it reads as BB's fault.
        eng, s = _mem(); _stale_repo(s, age=8); _run(s); s.commit()
        msg = [i for i in _check(monkeypatch, eng)["issues"]
               if i.startswith("freshness: repo")][0]
        assert "ours, not BB" in msg
        assert "succeeding at" in msg

    def test_a_wrong_value_is_always_a_defect(self, monkeypatch):
        # Severity applies to FRESHNESS only. A bad number is ours no matter how
        # healthy the fetch is — BB's lateness can never excuse a wrong value.
        eng, s = _mem(); _run(s)
        s.add(PrimaryYieldSnapshot(snapshot_date=D.today(), auction_date=D.today(),
                                   issue_date=D.today() + datetime.timedelta(days=1),
                                   security_type="T_BOND", tenor_label="10Y", tenor_years=10,
                                   cutoff_yield_pct=99.0))
        s.commit()
        rep = _check(monkeypatch, eng)
        assert any("implausible cut-off" in i for i in rep["issues"]), rep["issues"]
        assert rep["ok"] is False


class TestTheGuardianWatchesItself:
    """An alarm that can go quiet without anyone hearing is not an alarm, and it
    is the one thing no data check reveals: a silent guardian looks exactly like
    a clean system."""

    def _guardian(self, rep):
        return [i for i in rep["issues"] if i.startswith("guardian:")]

    def test_a_refresh_that_did_not_run_the_guardian_is_a_defect(self, monkeypatch):
        eng, s = _mem()
        _run(s, guardian_ran=False)
        s.commit()
        found = self._guardian(_check(monkeypatch, eng))
        assert found, "a run with no ledger result must be reported"
        assert "not running inside the pipeline" in found[0]

    def test_a_healthy_run_is_silent(self, monkeypatch):
        eng, s = _mem()
        _run(s)
        s.commit()
        assert self._guardian(_check(monkeypatch, eng)) == []

    def test_a_stopped_pipeline_is_itself_the_finding(self, monkeypatch):
        # Every freshness check below would be measuring data nobody is trying
        # to update, so the staleness is a symptom and this is the cause.
        eng, s = _mem()
        _run(s, hours_ago=96)
        s.commit()
        found = self._guardian(_check(monkeypatch, eng))
        assert found and "no pipeline run" in found[0]


class TestLedger:
    def _report(self, waiting=(), issues=()):
        return {"issues": list(issues), "waiting": list(waiting),
                "by_table": {}, "by_table_waiting": {}}

    def test_the_same_problem_on_successive_days_is_one_row(self):
        # Dates change daily while the problem does not; digits are normalised
        # out of the fingerprint so the age keeps growing instead of resetting.
        eng, s = _mem()
        record(s, self._report(waiting=["freshness: repo: nothing newer than 2026-09-24"]))
        record(s, self._report(waiting=["freshness: repo: nothing newer than 2026-09-25"]))
        s.commit()
        rows = s.query(DataIssue).all()
        assert len(rows) == 1, [r.message for r in rows]
        assert rows[0].occurrences == 2 and rows[0].resolved_at is None

    def test_resolution_records_how_long_it_lived(self):
        eng, s = _mem()
        old = NOW() - datetime.timedelta(days=3)
        record(s, self._report(issues=["omo: 2026-09-01 something wrong"]), now=old)
        s.commit()
        record(s, self._report())                       # gone on the next run
        s.commit()
        row = s.query(DataIssue).one()
        assert row.resolved_at is not None
        assert "3d" in row.resolution, row.resolution

    def test_a_returning_problem_keeps_its_original_first_seen(self):
        # A recurring fault should read as recurring, not as brand new each time.
        eng, s = _mem()
        first = NOW() - datetime.timedelta(days=5)
        record(s, self._report(issues=["omo: 2026-09-01 flapping"]), now=first)
        record(s, self._report())
        r = record(s, self._report(issues=["omo: 2026-09-09 flapping"]))
        s.commit()
        row = s.query(DataIssue).one()
        assert r["reopened"] == 1
        assert row.resolved_at is None
        assert abs((row.first_seen - first).total_seconds()) < 2

    def test_an_issue_is_never_older_than_the_date_it_is_about(self):
        # 17-Dec-2026: 'OMO operations (68d)' when BB had published four days earlier, and 26 days of waiting for a dollar sale
        # made seven days before. The age is what tells the desk whether BB is late or has stopped, so it must be this wait's.
        eng, s = _mem()
        oct10, dec17 = datetime.datetime(2026, 10, 10, 4), datetime.datetime(2026, 12, 17, 3)
        line = "freshness: omo: BB has published nothing newer than {} (our last successful fetch was within 14h)"
        record(s, self._report(waiting=[line.format("2026-10-08")]), now=oct10)
        record(s, self._report(waiting=[line.format("2026-12-13")]), now=dec17)
        s.commit()
        row = s.query(DataIssue).one()
        assert row.first_seen == datetime.datetime(2026, 12, 13) and row.occurrences == 1

    def test_a_date_still_ahead_does_not_move_the_start(self):
        # 'holiday_calendar reaches only 2026-12-31' is about a day to come: it has been true since it was first seen.
        eng, s = _mem()
        nov17 = datetime.datetime(2026, 11, 17, 1)
        for now in (nov17, datetime.datetime(2026, 12, 17, 3)):
            record(s, self._report(waiting=["calendar: holiday_calendar reaches only 2026-12-31 (14 days out)"]), now=now)
        s.commit()
        row = s.query(DataIssue).one()
        assert row.first_seen == nov17 and row.occurrences == 2

    def test_an_undated_alarm_that_cleared_starts_again(self):
        # 'cleared after 37d 11h' for a news watch that had run every day in between.
        eng, s = _mem()
        line = "news-watch: the liquidity news watch has not run for 6h"
        record(s, self._report(issues=[line]), now=datetime.datetime(2026, 11, 9))
        record(s, self._report(), now=datetime.datetime(2026, 11, 9, 2))
        record(s, self._report(issues=[line]), now=datetime.datetime(2026, 12, 16))
        s.commit()
        assert s.query(DataIssue).one().first_seen == datetime.datetime(2026, 12, 16)

    def test_two_issues_of_one_shape_keep_the_older_in_any_order(self):
        a, b = "omo: 2026-12-01 hole", "omo: 2026-12-08 hole"
        for order in ([a, b], [b, a]):
            eng, s = _mem()
            record(s, self._report(issues=order), now=datetime.datetime(2026, 12, 17))
            s.commit()
            assert s.query(DataIssue).one().message == a

    def test_severity_can_flip_on_an_existing_issue(self):
        # BB-late becoming our bug must update the row, not open a second one.
        eng, s = _mem()
        record(s, self._report(waiting=["freshness: repo: nothing newer than 2026-09-24"]))
        record(s, self._report(issues=["freshness: repo: nothing newer than 2026-09-24"]))
        s.commit()
        rows = s.query(DataIssue).all()
        assert len(rows) == 1 and rows[0].severity == "defect"

    def test_open_issues_puts_defects_first_then_oldest(self):
        eng, s = _mem()
        record(s, self._report(waiting=["freshness: repo: waiting"],
                               issues=["omo: real problem"]))
        s.commit()
        out = open_issues(s)
        assert [o["severity"] for o in out] == ["defect", "waiting"]

    def test_repairs_are_recorded_for_audit(self):
        eng, s = _mem()
        n = record_repairs(s, {"changes": ["yield_issue_date: 91D 2026-09-06 -> 2026-09-07",
                                           "coupon_payment_date: BD0001 moved"]})
        s.commit()
        assert n == 2
        from db import DataChange
        assert s.query(DataChange).count() == 2

    def test_fingerprint_ignores_digits_only(self):
        assert fingerprint("repo stale since 2026-09-24") == fingerprint("repo stale since 2026-10-01")
        assert fingerprint("repo stale") != fingerprint("fx stale")


class TestSentinelHonoursSeverity:
    """The sentinel is a separate alarm channel and must not re-introduce the
    noise the severity split removed — otherwise it simply becomes the new place
    BB's lateness turns things red."""

    def _payload(self, waiting):
        ts = datetime.datetime.utcnow().isoformat()
        return {
            "last_run": ts, "last_run_errors": [],
            "data_health": {"ok": True, "issue_count": 0, "by_table": {}},
            "waiting": waiting,
            "datasets": {"repo": {"label": "Interbank Repo", "kind": "daily", "current": False}},
        }

    def _run(self, monkeypatch, payload):
        import json as _json
        import sentinel
        monkeypatch.setattr(sentinel, "_http", lambda url, timeout=25: (
            (200, _json.dumps(payload)) if "/api/meta/status" in url
            else (200, _json.dumps({"commitSha": "deadbee"})) if "deploy-status" in url
            else (200, "ok")))
        monkeypatch.setattr(sentinel.subprocess, "check_output", lambda *a, **k: b"deadbee")
        return sentinel.check()

    def test_a_series_behind_because_bb_is_late_is_not_an_alert(self, monkeypatch):
        v = self._run(monkeypatch, self._payload(
            [{"message": "freshness: repo: BB has published nothing newer", "age_days": 6}]))
        assert v["ok"] is True, v["problems"]

    def test_the_same_series_behind_for_any_other_reason_still_alerts(self, monkeypatch):
        v = self._run(monkeypatch, self._payload([]))
        assert v["ok"] is False
        assert any("Interbank Repo" in p for p in v["problems"]), v["problems"]


class TestTheDigestLeadsWithEscalations:
    """The eleven-day OMO outage was IN the digest the whole time.

    It was one bullet, below an all-clear summary line, inside a list truncated
    at ten items, in the same grey tone as "BB is a day late". Being present in
    a report nobody can triage is not a notification. An escalation — our fetch
    is broken, or a feed has been dead past its tolerance — now goes above the
    summary, in bold, uncapped. If this ordering regresses, the alarm goes back
    to being wallpaper, which is the exact failure the desk found by hand.
    """

    def _body(self, monkeypatch, issues, close_db=True):
        import digest
        eng, s = _mem()
        s.add(PipelineRun(run_utc=NOW(), kind="refresh", errors="[]",
                          quality=json.dumps({"ledger": {"opened": 0}})))
        s.commit()
        monkeypatch.setattr(digest, "get_session", lambda: s)
        monkeypatch.setattr(digest, "integrity_check", lambda: {
            "ok": not issues, "issue_count": len(issues),
            "by_table": {"freshness": len(issues)}, "issues": issues,
            "waiting": [],
        })
        body, problems = digest.build()
        return body

    def test_an_escalation_appears_above_the_summary_line(self, monkeypatch):
        esc = "freshness: omo: ESCALATED — nothing newer than 2026-09-29, 7 working days"
        body = self._body(monkeypatch, ["freshness: secondary: 1 day missing", esc])
        assert "ESCALATION(S)" in body
        assert body.index(esc) < body.index("**Our data:"), \
            "the escalation must be read before the defect count, not after it"

    def test_escalations_are_never_cut_by_the_ten_item_cap(self, monkeypatch):
        # Twelve ordinary findings would have pushed the escalation out of the
        # list entirely. That is how a dead feed stays invisible.
        issues = [f"freshness: s{i}: 1 day missing" for i in range(12)]
        esc = "freshness: omo: ESCALATED — nothing newer than 2026-09-29"
        body = self._body(monkeypatch, issues + [esc])
        assert esc in body, "an escalation was dropped by the truncation cap"
        assert "and 2 more" in body, "truncation must say how many it hid"

    def test_a_clean_run_says_so_without_inventing_an_escalation_heading(self, monkeypatch):
        body = self._body(monkeypatch, [])
        assert "all checks pass" in body
        assert "ESCALATION" not in body


class TestADerivedOMOMaturityNeverLandsOnAClosure:
    """15,464.92 crore shown returning on a day the banks are shut.

    fetchers/omo.py computes a deal's maturity as transaction + tenor, rolled
    to the next working day, AT WRITE TIME. Every row written before the
    calendar learns about a holiday therefore keeps pointing at it. Reading
    BB's holiday list on 15-Oct-2026 exposed three 7-day tranches dealt 13-14
    Oct — CB_REPO 9,977.85, IBLF 4,776.42 and IBLF 710.65 — all maturing
    across the two Durga Puja days. The desk plans its week off those dates.

    A maturity-ONLY line is exempt and must stay exempt: its date is BB's own
    printed statement of what expired that day, not a figure we derived, and
    the OMO tranche ledger is reconciled against exactly those statements.
    """

    def _check(self, monkeypatch, rows, holidays):
        from db import HolidayCalendar, OMOTransaction
        eng, s = _mem()
        for d, t in holidays:
            s.add(HolidayCalendar(calendar_date=d, holiday_name="test", holiday_type=t))
        for r in rows:
            s.add(OMOTransaction(**r))
        _run(s)
        s.commit()
        rep = _check(monkeypatch, eng)
        return [i for i in rep["issues"] if i.startswith("omo:")]

    def _deal(self, mat, accepted=9977.85, txn=None):
        return {"transaction_date": txn or D(2026, 10, 13), "maturity_date": mat,
                "instrument": "CB_REPO", "tenor_label": "7D", "tenor_days": 7,
                "accepted_bdt_crore": accepted, "rate_pct": 9.5,
                "direction": "INJECT", "source_pdf": "test"}

    def test_a_maturity_on_a_gazetted_holiday_is_a_defect(self, monkeypatch):
        found = self._check(monkeypatch, [self._deal(D(2026, 10, 20))],
                            [(D(2026, 10, 20), "GAZETTED")])
        assert found, "a 9,977.85 crore maturity on a closed day was not reported"
        assert "9,977.85" in found[0] and "2026-10-20" in found[0]

    def test_the_same_maturity_on_a_working_day_is_silent(self, monkeypatch):
        assert self._check(monkeypatch, [self._deal(D(2026, 10, 22))],
                           [(D(2026, 10, 20), "GAZETTED")]) == []

    def test_a_weekend_maturity_is_a_defect_too(self, monkeypatch):
        """Friday. No holiday table needed — the BD weekend is Fri/Sat."""
        found = self._check(monkeypatch, [self._deal(D(2026, 10, 23))], [])
        assert found and "Friday" in found[0]

    def test_but_not_on_a_declared_working_saturday(self, monkeypatch):
        """BB declares specific working weekends — 23-May-2026 was one."""
        assert self._check(monkeypatch,
                           [self._deal(D(2026, 5, 23), txn=D(2026, 5, 16))],
                           [(D(2026, 5, 23), "WORKING_DAY")]) == []

    def test_a_maturity_only_line_is_left_alone(self, monkeypatch):
        """accepted = 0: BB printed that this expired on that day. Its date is
        evidence, not arithmetic, and the tranche ledger reconciles to it."""
        row = self._deal(D(2026, 10, 20), accepted=0.0)
        row["maturity_bdt_crore"] = 4776.42
        assert self._check(monkeypatch, [row], [(D(2026, 10, 20), "GAZETTED")]) == []

    def test_a_regional_holiday_does_not_move_a_maturity(self, monkeypatch):
        """13-Apr-2026 is a holiday in three hill districts; the market traded."""
        assert self._check(monkeypatch,
                           [self._deal(D(2026, 4, 13), txn=D(2026, 4, 6))],
                           [(D(2026, 4, 13), "REGIONAL_HOLIDAY")]) == []
