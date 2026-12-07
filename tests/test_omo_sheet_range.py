"""The Export page sends one date span (years) to every export. The OMO daily sheet refused it with
"at most a year of days in one sheet" although OMO history only starts in Mar-2026 (owner, 7-Dec-2026). Only stored days
count toward the cap; a request beyond what is stored still downloads every stored day."""
import datetime, importlib, os, sys
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import db as dbmod

_API = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "api")


def _router(monkeypatch, days):
    monkeypatch.syspath_prepend(_API)
    M = importlib.import_module("routers.omo")
    eng = create_engine("sqlite:///:memory:")
    dbmod.Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    for d in days:
        s.add(dbmod.OMOTransaction(transaction_date=d, instrument="SDF", tenor_days=1, accepted_bdt_crore=100.0,
                                   rate_pct=7.5, direction="ABSORB"))
    s.commit()
    monkeypatch.setattr(M, "get_session", lambda: sessionmaker(bind=eng)())
    return M


def test_a_ten_year_span_downloads_the_stored_history(monkeypatch):
    M = _router(monkeypatch, [datetime.date(2026, 3, 5), datetime.date(2026, 12, 6)])
    r = M.export_daily_sheet(date_from="2016-12-07", date_to="2026-12-07")
    assert r.status_code == 200 and "2026-03-05" in r.headers["Content-Disposition"]


def test_more_than_a_year_of_stored_days_is_still_refused(monkeypatch):
    from fastapi import HTTPException
    M = _router(monkeypatch, [datetime.date(2025, 1, 2), datetime.date(2026, 12, 6)])
    with pytest.raises(HTTPException) as e:
        M.export_daily_sheet(date_from="2016-12-07", date_to="2026-12-07")
    assert "at most a year" in e.value.detail
