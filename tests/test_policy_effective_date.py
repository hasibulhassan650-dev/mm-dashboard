"""A5-17: the corridor of 2-Aug-2026 was shown as "eff. 09 Aug 26", the day we first read it on BB's homepage."""
import pathlib
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent.parent / "api" / "routers"))
from policy_logic import effective_from  # noqa: E402

AUG = {"effective_date": "2026-08-02", "repo": 9.5, "slf": 11.0, "sdf": 7.5}
FEB = {"effective_date": "2026-02-09", "repo": 10.0, "slf": 11.5, "sdf": 7.5}


def test_the_date_is_the_circulars():
    assert effective_from([AUG, FEB], {"repo": 9.50, "slf": 11.00, "sdf": 7.50}) == "2026-08-02"


def test_a_change_whose_circular_is_not_on_record_has_no_date():
    assert effective_from([FEB, AUG], {"repo": 9.25, "slf": 10.75, "sdf": 7.5}) is None
    # BB back at February's rates: February's date would be wrong
    assert effective_from([FEB, AUG], {"repo": 10.0, "slf": 11.5, "sdf": 7.5}) is None
    assert effective_from([], {"repo": 9.5, "slf": 11.0, "sdf": 7.5}) is None
    assert effective_from([AUG], {"repo": None, "slf": 11.0, "sdf": 7.5}) is None


def test_the_page_never_calls_the_day_we_saw_it_the_effective_day():
    root = pathlib.Path(__file__).resolve().parent.parent
    assert '"effective_date": str(m["first_seen_date"])' not in (root / "api/routers/policy.py").read_text(encoding="utf-8")
    page = (root / "frontend/app/callmoney/page.tsx").read_text(encoding="utf-8")
    assert "first seen ${fmtDate(cur.first_seen)}" in page and 'kpi-sub">eff.' not in page
