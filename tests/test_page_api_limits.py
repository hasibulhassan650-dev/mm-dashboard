"""A page that asks the API for more than the API allows gets a 422 that the page swallows into an empty panel: the yields
page's curve-slope chart was blank from 28-Oct to 7-Dec-2026 (page asked 120 months, API capped 60). And an export's
catalogue coverage must be measured on the table the export reads, or it promises history it cannot deliver."""
import pathlib, re

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_the_yields_page_never_asks_for_more_slope_months_than_the_api_allows():
    page = (ROOT / "frontend/app/yields/page.tsx").read_text(encoding="utf-8")
    api = (ROOT / "api/routers/yields.py").read_text(encoding="utf-8")
    asked = [int(n) for n in re.findall(r"yieldSlope\((\d+)\)", page)]
    cap = int(re.search(r"def get_curve_slope\(months: int = Query\(\d+, ge=\d+, le=(\d+)\)", api).group(1))
    assert asked and max(asked) <= cap, (asked, cap)


def test_the_auctions_export_measures_coverage_on_the_table_it_reads():
    reg = (ROOT / "api/routers/export_registry.py").read_text(encoding="utf-8")
    block = reg.split('Export("auctions",', 1)[1].split("Export(", 1)[0]
    logic = (ROOT / "api/routers/auction_logic.py").read_text(encoding="utf-8")
    assert '"auction_events", "auction_date"' in block and "FROM auction_events" in logic


def test_a_deploy_newer_than_the_last_touching_commit_is_current_and_an_older_one_is_stale():
    # Issue #64 stayed open for weeks: Vercel serves the newest push, which is normally AFTER the last frontend/ commit.
    import sentinel as S
    assert S._deploy_current("85d6dfb", "4cb1c6c")          # 85d6dfb (OMO sheet fix) came after 4cb1c6c
    assert not S._deploy_current("4cb1c6c", "85d6dfb")      # a deploy stuck on an older build still alarms
