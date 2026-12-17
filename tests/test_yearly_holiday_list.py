"""BB's yearly holiday circular goes into the calendar when the whole list proves itself, and not at all otherwise.

BB published the 2027 list on 29-Nov-2026 (SDAD circular letter 25). Its holiday page carries such a list only weeks later, so until
then 439 coupons and 117 maturities of 2027 were rolled as though Bangladesh never closes: cash due on Monday 8-Mar-2027, the start of
the Eid closure, was shown on a day every bank is shut. The fixture is the circular's own text."""
import datetime
import os
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

import calendar_utils                                                          # noqa: E402
import db as dbmod                                                             # noqa: E402
from db import CalendarNotice, HolidayCalendar, MaturityEvent                  # noqa: E402
from engines import calendar_notices as N                                      # noqa: E402
from fetchers.holidays import parse_list_text                                  # noqa: E402

D = datetime.date
TEXT = open(os.path.join(_ROOT, "tests", "fixtures", "circulars", "holidays_2027.txt"), encoding="utf-8").read()
URL = "https://www.bb.org.bd/mediaroom/circulars/sdad/nov292026sdadl25e.pdf"
TITLE = "SDAD Circular Letter No. 25: List of Holidays for the Year 2027."


@pytest.fixture(autouse=True)
def _calendar():
    saved = (calendar_utils._holiday_set, calendar_utils._working_weekend_set)
    calendar_utils.load_holidays(set(), set())
    yield
    calendar_utils._holiday_set, calendar_utils._working_weekend_set = saved


@pytest.fixture
def s():
    eng = create_engine("sqlite:///:memory:")
    dbmod.Base.metadata.create_all(eng)
    ses = sessionmaker(bind=eng)()
    ses.add(CalendarNotice(url=URL, title=TITLE, published_date=D(2026, 11, 29), status="YEARLY_LIST", evidence_quote=TEXT, kind="CLOSURE"))
    ses.commit()
    return ses


class TestReadingTheList:
    def test_every_occasion_is_read_with_its_own_dates_and_name(self):
        rows, error = parse_list_text(TEXT, 2027)
        assert error is None and len(rows) == 30               # 31 days in BB's count: 20 May carries two occasions
        by = {r["calendar_date"]: r for r in rows}
        assert [d for d in by if "Eid-ul-Fitr" in by[d]["holiday_name"]] == [D(2027, 3, n) for n in range(8, 13)]
        assert [d for d in by if "Eid-ul-Azha" in by[d]["holiday_name"]] == [D(2027, 5, n) for n in range(15, 21)]
        assert by[D(2027, 2, 21)]["holiday_name"] == "Shahid Day and International Mother Language Day"
        assert "Eid-ul-Azha" in by[D(2027, 5, 20)]["holiday_name"] and "Buddha Purnima" in by[D(2027, 5, 20)]["holiday_name"]

    def test_the_hill_district_holiday_closes_no_market(self):
        rows, _ = parse_list_text(TEXT, 2027)
        assert [r["calendar_date"] for r in rows if r["holiday_type"] == "REGIONAL_HOLIDAY"] == [D(2027, 4, 13)]

    @pytest.mark.parametrize("was,now,why", [
        ("7 March 2027 Sunday", "8 March 2027 Sunday", "weekday"),                       # a digit misread
        ("16 June 2027 Wednesday 1 Day", "16 June 2027 Wednesday 2 Days", "BB says 2"),   # the count disagrees
        ("8, 9, 10, 11 and 12 March 2027", "8, 9, 10, 11 March 2027", "BB says 5"),       # a date lost
        ("13. Bank Holiday 1 July 2027 Thursday 1 Day\n", "", "numbers them"),            # an occasion lost
        ("Total 31 Days", "Total 32 Days", "total is 32"),                                # something BB counted is not here
        ("(Only applicable for\n", "", "not read whole"),                                  # the regional mark torn off: would close the market
        ("1 May 2027", "1 May 2026", "2027"),                                             # another year's date
        ("Total 31 Days", "", "not found"),
    ])
    def test_one_disagreement_refuses_the_whole_list(self, was, now, why):
        assert was in TEXT
        rows, error = parse_list_text(TEXT.replace(was, now, 1), 2027)
        assert rows == [] and why in error, error


class TestLoadingIt:
    def test_the_dates_go_in_once_with_the_circular_as_their_evidence(self, s):
        out = N.load_yearly_lists(s, D(2026, 12, 17))
        s.commit()
        assert out["added"] == 30 and out["errors"] == []
        row = s.get(HolidayCalendar, D(2027, 3, 8))
        assert (row.holiday_type, row.evidence_url, row.fiscal_year) == ("GAZETTED", URL, "2026-27")
        assert "30 dates loaded" in s.query(CalendarNotice).one().reason
        assert N.load_yearly_lists(s, D(2026, 12, 17))["added"] == 0, "a second run writes nothing"

    def test_a_list_that_does_not_prove_itself_loads_nothing_and_says_why(self, s):
        n = s.query(CalendarNotice).one()
        n.evidence_quote = TEXT.replace("Total 31 Days", "Total 30 Days")
        assert N.load_yearly_lists(s, D(2026, 12, 17))["added"] == 0
        assert s.query(HolidayCalendar).count() == 0 and "BB's total is 30" in n.reason

    def test_a_year_bbs_page_has_filled_is_left_to_the_page(self, s):
        """The page is the list BB keeps current (the moon moves Eid); the November circular must not write over it."""
        s.add(HolidayCalendar(calendar_date=D(2027, 3, 9), holiday_name="*Eid-ul-Fitr", holiday_type="GAZETTED", source="page"))
        s.commit()
        assert N.load_yearly_lists(s, D(2026, 12, 17))["added"] == 0 and s.query(HolidayCalendar).count() == 1

    def test_a_declared_working_day_is_a_conflict_to_report_never_overwritten(self, s):
        s.add(HolidayCalendar(calendar_date=D(2027, 5, 15), holiday_name="Declared working Saturday", holiday_type="WORKING_DAY", source="BB"))
        s.commit()
        out = N.load_yearly_lists(s, D(2026, 12, 17))
        assert s.get(HolidayCalendar, D(2027, 5, 15)).holiday_type == "WORKING_DAY" and len(out["errors"]) == 1

    def test_cash_due_in_the_eid_closure_moves_to_the_first_open_day(self, s, monkeypatch):
        """The point of it all: a maturity on Mon 8-Mar-2027 is paid on Sun 14-Mar, after the five days and the weekend."""
        s.add(MaturityEvent(isin="BD0927000001", scheduled_date=D(2027, 3, 8), payment_date=D(2027, 3, 8), principal_bdt_mill=100.0))
        s.commit()
        monkeypatch.setattr(dbmod, "get_session", lambda: s)
        res = N.run_circular_watch(today=D(2026, 12, 17), fetch_listing=lambda: {"rows": []}, read_pdf=lambda u: None)
        assert not res["errors"], res["errors"]
        assert s.query(MaturityEvent).one().payment_date == D(2027, 3, 14)
