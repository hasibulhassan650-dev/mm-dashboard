"""Missed BB days must heal themselves: every hourly/light run re-reads enough history to refill a week-long break.

08/09-Dec-2026 no machine read BB for ~30 hours; the first good run refilled call money (+11 rows), OMO (+106), yields (+6)
and reference rates (+6) with nobody touching anything, because each light run re-reads 20-35 days. If a window is ever cut
to "just today" to save time or egress, a break longer than the window is lost for good - this test fails first.
Pages that keep only the latest day (exchange rates, interbank repo) cannot be re-read at all and are not listed here.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIN_DAYS = 10            # >= 7 working days in BB's Sun-Thu week
MIN_MONTHS = 1


def _windows(text: str) -> dict:
    found = {}
    for key in ("OMO_DAYS_BACK", "CALLMONEY_DAYS", "REFRATE_DAYS", "TREASURY_MONTHS", "IBFX_MONTHS"):
        m = re.search(rf"{key}\W+(\d+)", text)
        assert m, f"{key} is not set - the run would fall back to weekly_fetch's default without anyone choosing it"
        found[key] = int(m.group(1))
    return found


def _check(where: str, w: dict):
    for key, val in w.items():
        floor = MIN_MONTHS if key.endswith("MONTHS") else MIN_DAYS
        assert val >= floor, f"{where}: {key}={val} cannot refill a week-long break (needs >= {floor})"


def test_the_pcs_hourly_run_rereads_a_week_or_more():
    ps = (ROOT / "install_news_task.ps1").read_text(encoding="utf-8")
    light = next(line for line in ps.splitlines() if line.startswith("$light"))
    _check("install_news_task.ps1 $light", _windows(light))


def test_githubs_hourly_run_rereads_a_week_or_more():
    _check("hourly_refresh.yml", _windows((ROOT / ".github/workflows/hourly_refresh.yml").read_text(encoding="utf-8")))
