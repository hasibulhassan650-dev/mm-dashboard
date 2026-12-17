"""Days Bangladesh Bank does not publish — and the much larger set of days it
merely does not show you right now.

The gap check calls a missing working day inside a series our defect, and it is
right almost always: interbank_repo was missing 27-30 Sep because our fetcher
only ever read five trading days, OMO was missing ten days because BB renamed a
CSS class. Both ours.

Thursday 08-Oct-2026 is not. BB's interbank FX turnover table has no row for
it while call money, repo, OMO and reference rates all printed normally. No
fetch will fill that day, so as a defect it is one permanently red line — and
a check that is always red is a check nobody reads, which is how an eleven-day
outage hid in plain sight.

So an absence can be recorded and then skipped. The danger is obvious: the same
mechanism is a mute button for real gaps. These tests exist to keep it honest,
and the second one is the reason they exist at all — the first version of this
code recorded five absences that were not absences, because asking BB for the
CURRENT month returns a rolling tail of five trading days and says nothing
whatever about the days it leaves out.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import db as dbmod
from db import DataAbsence, InterbankFx
from engines import absences

D = datetime.date
NO_HOLIDAYS: set = set()


def _mem():
    eng = create_engine("sqlite:///:memory:")
    dbmod.Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)()


def _working_days(lo: D, hi: D, skip=()) -> list:
    out, d = [], lo
    while d <= hi:
        if d.weekday() not in (4, 5) and d not in skip:
            out.append(d)
        d += datetime.timedelta(days=1)
    return out


def _store(s, dates):
    for d in dates:
        s.add(InterbankFx(trade_date=d, segment="SPOT", num_deals=20,
                          volume_usd_mn=67.0, high_rate=123.5, low_rate=123.4,
                          war_rate=123.45))
    s.commit()


class TestAMonthAnchoredWindowIsEvidence:
    def test_a_day_missing_from_a_complete_month_is_recorded(self):
        s = _mem()
        gap = D(2026, 9, 10)
        fetched = _working_days(D(2026, 9, 1), D(2026, 9, 30), skip=(gap,))
        _store(s, fetched)
        got = absences.confirm_absences(s, "fxmarket", fetched, NO_HOLIDAYS,
                                        source="BB interbank FX page")
        s.commit()
        assert got == [gap], got
        row = s.query(DataAbsence).one()
        assert row.dataset == "fxmarket"
        assert "from the start of" in (row.reason or "")
        assert row.source == "BB interbank FX page"

    def test_the_record_says_which_window_proved_it(self):
        s = _mem()
        gap = D(2026, 9, 10)
        fetched = _working_days(D(2026, 9, 1), D(2026, 9, 30), skip=(gap,))
        _store(s, fetched)
        absences.confirm_absences(s, "fxmarket", fetched, NO_HOLIDAYS)
        s.commit()
        reason = s.query(DataAbsence).one().reason
        assert "2026-09-01" in reason and "2026-09-30" in reason, reason

    def test_re_confirming_counts_instead_of_duplicating(self):
        s = _mem()
        gap = D(2026, 9, 10)
        fetched = _working_days(D(2026, 9, 1), D(2026, 9, 30), skip=(gap,))
        _store(s, fetched)
        for _ in range(3):
            absences.confirm_absences(s, "fxmarket", fetched, NO_HOLIDAYS)
            s.commit()
        assert s.query(DataAbsence).count() == 1
        assert s.query(DataAbsence).one().checks == 3


class TestARollingTailProvesNothing:
    """The mistake this code made on its first run, kept as a test.

    On 15-Oct-2026 BB's page returned 10-14 Oct for the current month and
    nothing earlier, although it HAD published 01-08 Oct and we hold those
    rows. Reading that window as evidence recorded five absences that were not
    absences — and would have excused any genuine gap in the same stretch.
    """

    def test_the_current_months_five_day_tail_records_nothing(self):
        s = _mem()
        tail = [D(2026, 10, d) for d in (10, 11, 12, 13, 14)]
        _store(s, tail)
        assert absences.confirm_absences(s, "fxmarket", tail, NO_HOLIDAYS) == []
        assert s.query(DataAbsence).count() == 0

    def test_a_partial_month_at_the_end_of_a_full_one_records_nothing_there(self):
        """September complete, October a tail. Only September can be judged."""
        s = _mem()
        sep_gap = D(2026, 9, 10)
        sep = _working_days(D(2026, 9, 1), D(2026, 9, 30), skip=(sep_gap,))
        oct_tail = [D(2026, 10, d) for d in (10, 11, 12, 13, 14)]
        _store(s, sep + oct_tail)
        got = absences.confirm_absences(s, "fxmarket", sep + oct_tail, NO_HOLIDAYS)
        assert got == [sep_gap], got
        assert not any(d.month == 10 for d in got), "October proved nothing"

    def test_a_fetch_that_returned_almost_nothing_records_nothing(self):
        s = _mem()
        assert absences.confirm_absences(s, "fxmarket", [D(2026, 9, 1)], NO_HOLIDAYS) == []
        assert absences.confirm_absences(s, "fxmarket", [], NO_HOLIDAYS) == []


class TestADayWeAlreadyHaveIsNotAGap:
    def test_a_day_bb_dropped_but_we_stored_is_not_an_absence(self):
        """BB's archive shrinking is a fact about BB's website, not about what
        BB published — and we have the row to prove it published."""
        s = _mem()
        dropped = D(2026, 9, 10)
        fetched = _working_days(D(2026, 9, 1), D(2026, 9, 30), skip=(dropped,))
        _store(s, fetched + [dropped])          # we hold the day BB now omits
        assert absences.confirm_absences(s, "fxmarket", fetched, NO_HOLIDAYS) == []

    def test_a_gazetted_holiday_is_not_an_absence(self):
        s = _mem()
        hol = {D(2026, 9, 10)}
        fetched = _working_days(D(2026, 9, 1), D(2026, 9, 30), skip=tuple(hol))
        _store(s, fetched)
        assert absences.confirm_absences(s, "fxmarket", fetched, hol) == []


class TestTheGapCheckRespectsOnlyWhatWasProved:
    def _gaps_for(self, s, dataset="fxmarket"):
        """The freshness gap list validate.py would produce, same rule."""
        import engines.expectations as EX
        present = {r[0] for r in s.execute(text(
            "SELECT DISTINCT trade_date FROM interbank_fx")).fetchall()}
        present = {d if hasattr(d, "year") else D.fromisoformat(str(d)[:10])
                   for d in present}
        gaps = EX.missing_working_days(present, min(present), max(present), NO_HOLIDAYS)
        return [g for g in gaps if g not in absences.absent_dates(s, dataset)]

    def test_an_unproved_gap_is_still_reported(self):
        s = _mem()
        gap = D(2026, 9, 10)
        _store(s, _working_days(D(2026, 9, 1), D(2026, 9, 30), skip=(gap,)))
        assert self._gaps_for(s) == [gap]

    def test_a_proved_absence_is_passed_over(self):
        s = _mem()
        gap = D(2026, 9, 10)
        fetched = _working_days(D(2026, 9, 1), D(2026, 9, 30), skip=(gap,))
        _store(s, fetched)
        absences.confirm_absences(s, "fxmarket", fetched, NO_HOLIDAYS)
        s.commit()
        assert self._gaps_for(s) == []

    def test_an_absence_for_one_dataset_does_not_excuse_another(self):
        s = _mem()
        gap = D(2026, 9, 10)
        fetched = _working_days(D(2026, 9, 1), D(2026, 9, 30), skip=(gap,))
        _store(s, fetched)
        absences.confirm_absences(s, "repo", fetched, NO_HOLIDAYS)
        s.commit()
        assert self._gaps_for(s, "fxmarket") == [gap]

    def test_it_stays_visible_in_the_summary(self):
        """Skipped is not forgotten: the digest prints what is on record."""
        s = _mem()
        gap = D(2026, 9, 10)
        fetched = _working_days(D(2026, 9, 1), D(2026, 9, 30), skip=(gap,))
        _store(s, fetched)
        absences.confirm_absences(s, "fxmarket", fetched, NO_HOLIDAYS)
        s.commit()
        assert absences.summary(s) == {"fxmarket": {"count": 1, "latest": "2026-09-10"}}


class TestTheCurrentMonthIsAskedForExplicitly:
    """The default page is a rolling tail, so the fetch must not rely on it.

    `fetch_interbank_fx` looped from back=1: the current month came only from
    the default view, which on 17-Oct-2026 showed 10-14 Oct and nothing
    earlier. Any current-month day a run missed was then lost until the month
    turned — the same failure that cost interbank_repo 27-30 Sep — and the
    data could never prove anything about the days BB omits, because a tail
    says nothing about what precedes it.
    """

    def test_the_month_form_is_posted_for_the_current_month(self, monkeypatch):
        import datetime

        import fetchers.interbank_fx as ibfx

        asked = []

        def _fake_get(session, url, data=None):
            if data:
                asked.append((data.get("select_year"), data.get("select_month")))
            return "<table></table>"

        monkeypatch.setattr(ibfx, "_get", _fake_get)
        monkeypatch.setattr(ibfx, "parse_interbank_fx_html",
                            lambda *a, **k: [])
        ibfx.fetch_interbank_fx(months_back=1)

        today = datetime.date.today()
        this_month = (str(today.year), f"{today.month:02d}")
        assert this_month in asked, (
            f"the current month was never requested explicitly — only the default "
            f"page's rolling tail. Months asked for: {asked}")

    def test_previous_months_are_still_requested(self, monkeypatch):
        import datetime

        import fetchers.interbank_fx as ibfx

        asked = []
        monkeypatch.setattr(ibfx, "_get", lambda s, u, data=None: (
            asked.append((data or {}).get("select_month")) or "<table></table>"))
        monkeypatch.setattr(ibfx, "parse_interbank_fx_html", lambda *a, **k: [])
        ibfx.fetch_interbank_fx(months_back=2)
        # Three distinct months (this one and the two before), each for every
        # segment, so a missed run self-heals rather than losing days.
        assert len({m for m in asked if m}) == 3, asked


def _recent_month_with_a_gap():
    """(gap, fetched) anchored at a month start and RELATIVE TO TODAY.

    validate.py measures its gap window from the real "today" (45 days back),
    so a fixture with a hard-coded September gap passed on 17-Oct and failed on
    25-Oct with nothing changed but the date: the gap had slid outside the
    window. The same class of date-fragility as the guardian fixtures — and
    the cure is the same: derive every date from today. The gap sits mid-month
    in the month containing (today - 20 days), which is always within the
    window and always has data on both sides.
    """
    anchor = D.today() - datetime.timedelta(days=20)
    first = anchor.replace(day=1)
    gap = first.replace(day=12)
    while gap.weekday() in (4, 5):          # Fri/Sat are the BD weekend
        gap += datetime.timedelta(days=1)
    last_of_month = (first.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)         - datetime.timedelta(days=1)
    end = min(last_of_month, D.today() - datetime.timedelta(days=1))
    return gap, _working_days(first, end, skip=(gap,))


class TestBothToolsAgreeAboutWhatBBOmits:
    """audit.py counted a confirmed absence as a defect while validate.py
    passed over it, so the two reported different numbers for the same
    database. A pair of checks that disagree is a pair nobody can act on."""

    def test_the_sweep_passes_over_a_confirmed_absence(self, monkeypatch):
        import audit
        import validate
        s = _mem()
        gap, fetched = _recent_month_with_a_gap()
        _store(s, fetched)
        absences.confirm_absences(s, "fxmarket", fetched, NO_HOLIDAYS)
        s.commit()

        bind = s.get_bind()
        monkeypatch.setattr(audit, "get_session", lambda: sessionmaker(bind=bind)())
        monkeypatch.setattr(validate, "get_session", lambda: sessionmaker(bind=bind)())

        rep = audit.sweep(session=s, today=D.today(), gap_window_days=120)
        fx = [f for f in rep["findings"] if f["dataset"] == "fxmarket"
              and f["kind"] == "gap"]
        assert fx == [], f"the sweep still calls BB's own omission our gap: {fx}"
        # limit_per_rule=200, deliberately: the default caps each table at 8
        # findings, and on a bare database the freshness bucket fills with
        # staleness before the gap is reached — so this assertion passed
        # whether or not the skip worked. A test that cannot fail is worse
        # than no test.
        vrep = validate.integrity_check(limit_per_rule=200)
        gap_lines = [i for i in vrep["issues"]
                     if "fxmarket" in i and "missing INSIDE" in i]
        assert gap_lines == [], f"validate still reports BB's own omission: {gap_lines}"

    def test_an_unproved_gap_is_a_defect_in_both(self, monkeypatch):
        import audit
        import validate
        s = _mem()
        gap, fetched = _recent_month_with_a_gap()
        _store(s, fetched)
        rep = audit.sweep(session=s, today=D.today(), gap_window_days=120)
        fx = [f for f in rep["findings"] if f["dataset"] == "fxmarket"
              and f["kind"] == "gap"]
        assert fx, "the sweep stopped reporting an unproved gap"
        bind = s.get_bind()
        monkeypatch.setattr(validate, "get_session", lambda: sessionmaker(bind=bind)())
        vrep = validate.integrity_check(limit_per_rule=200)
        assert [i for i in vrep["issues"] if "fxmarket" in i and "missing INSIDE" in i],             "validate stopped reporting an unproved gap"


class TestAHoleOfOursIsNeverCalledBBs:
    """15-Oct-2026's exchange-rate row was OVERWRITTEN by a mis-dated one, and
    BB's page serves only today's snapshot, so it cannot be re-read.

    Left as a defect it is one permanently red line for 45 days — wallpaper.
    Filed as a BB omission it is a lie: the desk would be told BB did not
    publish a day that BB published and we destroyed. So it is a third thing —
    a hole that is OURS — skipped by the gap check, and named as ours in
    every report that mentions it.
    """

    def _fx(self, s, days):
        from db import FxRateDaily
        for d in days:
            s.add(FxRateDaily(rate_date=d, published_date=d, currency="USD",
                              bid_rate=123.0, ask_rate=123.1, war_rate=123.05))
        s.commit()

    def test_a_loss_is_recorded_as_ours_not_bbs(self):
        s = _mem()
        assert absences.record_loss(s, "fxrates", D(2026, 10, 15),
                                    "overwritten by a mis-dated row") is True
        s.commit()
        assert absences.lost_dates(s, "fxrates") == {D(2026, 10, 15)}
        assert absences.summary(s, kind="bb_omission") == {}, \
            "our own loss was counted as BB's omission"
        assert absences.summary(s, kind="lost")["fxrates"]["count"] == 1

    def test_the_gap_check_passes_over_it(self):
        s = _mem()
        absences.record_loss(s, "fxrates", D(2026, 10, 15), "overwritten")
        s.commit()
        assert D(2026, 10, 15) in absences.absent_dates(s, "fxrates")

    def test_a_bb_omission_and_a_loss_stay_separate(self):
        s = _mem()
        gap, fetched = _recent_month_with_a_gap()
        _store(s, fetched)
        absences.confirm_absences(s, "fxmarket", fetched, NO_HOLIDAYS)
        absences.record_loss(s, "fxrates", D(2026, 10, 15), "overwritten")
        s.commit()
        assert set(absences.summary(s, kind="bb_omission")) == {"fxmarket"}
        assert set(absences.summary(s, kind="lost")) == {"fxrates"}
        assert set(absences.summary(s, kind=None)) == {"fxmarket", "fxrates"}

    def test_recording_it_twice_counts_instead_of_duplicating(self):
        s = _mem()
        assert absences.record_loss(s, "fxrates", D(2026, 10, 15), "x") is True
        s.commit()
        assert absences.record_loss(s, "fxrates", D(2026, 10, 15), "x") is False
        s.commit()
        assert absences.summary(s, kind="lost")["fxrates"]["count"] == 1

    def test_the_sweep_names_it_as_ours(self):
        import audit
        s = _mem()
        # fx_rates_daily is the table behind the 'fxrates' dataset.
        from db import FxRateDaily
        days = _working_days(D.today() - datetime.timedelta(days=20),
                             D.today() - datetime.timedelta(days=1))
        lost = days[len(days) // 2]
        for d in days:
            if d != lost:
                s.add(FxRateDaily(rate_date=d, published_date=d, currency="USD",
                                  bid_rate=123.0, ask_rate=123.1, war_rate=123.05))
        s.commit()
        absences.record_loss(s, "fxrates", lost, "overwritten")
        s.commit()
        rep = audit.sweep(session=s, today=D.today(), gap_window_days=60)
        row = [d for d in rep["datasets"] if d["key"] == "fxrates"][0]
        assert row.get("known_losses") == 1
        assert not row.get("known_absences"), "our loss was reported as BB's"
        assert "OUR record" in audit.render(rep)


class TestAMisdatedDayIsNotAnOmission:
    """BB printed Thursday 08-Oct-2026's interbank FX dated Saturday 10-Oct. The page 'carried no row' for the 8th, so it was
    written off as BB's omission, the gap line disappeared, the ledger said 'cleared after 7d', and the day stayed wrong for
    two months. A row on a closed day is evidence that the working day before it WAS published."""

    GAP, SAT = D(2026, 10, 8), D(2026, 10, 10)

    def _page(self):
        return _working_days(D(2026, 10, 1), D(2026, 10, 15), skip=(self.GAP,))

    def test_the_day_before_a_closed_day_row_is_not_written_off(self):
        s = _mem()
        _store(s, self._page())
        assert absences.confirm_absences(s, "fxmarket", self._page() + [self.SAT], NO_HOLIDAYS) == []
        assert absences.confirm_absences(s, "fxmarket", self._page(), NO_HOLIDAYS) == [self.GAP], \
            "without the closed-day row the page really does omit it"

    def test_figures_stored_on_a_closed_day_are_reported(self, monkeypatch):
        import validate
        s = _mem()
        day = D.today() - datetime.timedelta(days=7)
        while day.weekday() != 5:
            day -= datetime.timedelta(days=1)
        _store(s, [day - datetime.timedelta(days=2), day, day + datetime.timedelta(days=1)])
        bind = s.get_bind()
        monkeypatch.setattr(validate, "get_session", lambda: sessionmaker(bind=bind)())
        issues = [i for i in validate.integrity_check(limit_per_rule=200)["issues"] if "banks were closed" in i]
        assert len(issues) == 1 and issues[0].startswith("fxmarket") and str(day) in issues[0], issues

    def test_the_ledger_never_calls_a_written_off_day_cleared(self):
        from db import DataIssue
        from engines.guardian import record
        s = _mem()
        line = f"freshness: fxmarket: 1 working day(s) missing INSIDE the series — {self.GAP}"
        for hole, says in ((True, "NOT FILLED"), (False, "cleared")):
            record(s, {"issues": [line]})
            if hole:
                absences.record_loss(s, "fxmarket", self.GAP, "overwritten")
            else:
                s.query(DataAbsence).delete()
            record(s, {"issues": []})
            s.commit()
            assert s.query(DataIssue).one().resolution.startswith(says)
