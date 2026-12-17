"""The status panel and the integrity check must judge a feed the same way, in words a desk can read (audit A1-09, A1-12, A3-12, A4-11)."""
import os
import re
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "tests"))
sys.path.append(os.path.join(_ROOT, "api", "routers"))

from engines.step_ledger import REPORTING_STEPS          # noqa: E402
from ts_run import run_ts                                # noqa: E402


def _src(*p):
    return open(os.path.join(_ROOT, *p), encoding="utf-8").read()


def test_the_panel_judges_by_date_every_series_the_integrity_check_does():
    """OMO was 'an event' to the panel (Current whenever a run happened) and a daily series to validate.py: a stopped OMO feed could be
    reported by one and shown green by the other."""
    import freshness_logic as FL
    import meta
    assert meta._DAILY_SERIES == set(FL.DAILY_KEYS) | {"flows"}
    assert not (meta._DAILY_SERIES & meta._EVENT_SERIES)


def test_every_refresh_step_has_a_name_a_reader_knows():
    src = _src("frontend", "lib", "feeds.ts")
    named = set(re.findall(r'^\s+"?([a-z_\-]+)"?: "', src, re.M))
    assert REPORTING_STEPS <= named, f"no reader's name for {sorted(REPORTING_STEPS - named)}"


def test_the_panel_prints_names_and_hides_no_unnamed_step():
    out = run_ts("lib/feeds", '[T.feedLabel("interbank_fx"), T.feedLabel("brand_new_step")]')
    assert out == ["Interbank FX", "brand_new_step"]
    panel = _src("frontend", "components", "terminal", "UpdateStatus.tsx")
    assert "<b>{f.step}</b>" not in panel and panel.count("feedLabel") >= 3


def test_two_gridlines_never_carry_one_label():
    """0, 500, 1,000, 1,500 printed as '0k 1k 1k 2k'."""
    out = run_ts("lib/format", "[0, 500, 1000, 1500, 2000, -2500, 12250].map(T.axisK)")
    assert out == ["0", "500", "1k", "1.5k", "2k", "-2.5k", "12.25k"]


def test_no_chart_axis_rounds_to_whole_thousands():
    bad = []
    for base, _d, files in os.walk(os.path.join(_ROOT, "frontend", "components")):
        bad += [f for f in files if f.endswith(".tsx")
                and re.search(r"tickFormatter=\{[^}]*1000\)\.toFixed\(0\)", _src(os.path.relpath(os.path.join(base, f), _ROOT)))]
    assert not bad, f"use axisK (lib/format) in {bad}"


@pytest.mark.parametrize("args", [{"date_from": "garbage"}, {"date_to": "2026-13-01"}])
def test_a_bad_yield_date_is_the_callers_error_not_a_crash(args, monkeypatch):
    """The only route that sent the text to the database and answered 500; every sibling answers 422."""
    from fastapi import HTTPException
    import yields
    monkeypatch.setattr(yields, "get_session", lambda: pytest.fail("a bad date must not reach the database"))
    with pytest.raises(HTTPException) as e:
        yields.get_yields(months=12, **args)
    assert e.value.status_code == 422
