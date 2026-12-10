"""A date window must FOLLOW new data.

07-Dec-2026: the Call Money table stopped at 03 Dec while the status panel said 07 Dec and the KPI above it showed 07 Dec.
Every preset button wrote the latest date of that moment into the link (?to=2026-12-03); the address bar reopened that
link days later and resolveRange never moves a stored end date forward. 13 pages shared it.

These tests run the REAL lib/daterange.ts (transpiled by the project's own TypeScript, executed by node), so they check
what the helpers do, not how they are spelled.
"""
import json
import pathlib
import shutil
import subprocess

import pytest

FRONT = pathlib.Path(__file__).resolve().parents[1] / "frontend"
NODE = shutil.which("node")


def _run(js_calls: str):
    if not NODE or not (FRONT / "node_modules" / "typescript").exists():
        pytest.skip("node + frontend/node_modules/typescript are needed to execute lib/daterange.ts")
    src = (FRONT / "lib" / "daterange.ts").read_text(encoding="utf-8")
    src = src.replace('import { todayDhaka } from "@/lib/format";', 'const todayDhaka = () => "2026-12-09";')
    script = (
        "const ts = require('typescript');"
        f"const out = ts.transpileModule({json.dumps(src)}, {{compilerOptions: {{module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020}}}}).outputText;"
        "const m = {exports: {}}; new Function('module', 'exports', out)(m, m.exports); const D = m.exports;"
        f"console.log(JSON.stringify({js_calls}));"
    )
    r = subprocess.run([NODE, "-e", script], cwd=FRONT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


DATES = ["2026-09-01", "2026-12-03", "2026-12-06", "2026-12-07"]


def test_a_preset_link_carries_no_end_date_and_follows_new_data():
    q, before, after = _run(
        "[D.presetQuery('from=2026-01-01&to=2026-12-03&page=3', '3M'),"
        " D.resolveRange({range: '3M'}, ['2026-09-01', '2026-12-03']),"
        " D.resolveRange({range: '3M'}, " + json.dumps(DATES) + ")]")
    assert q == "range=3M", "a preset must not write absolute dates (or keep a stale end date / page)"
    assert before["to"] == "2026-12-03"
    assert after["to"] == "2026-12-07" and after["from"] == "2026-09-08", "the same link must reach the newest day"


def test_a_picked_end_date_at_the_newest_data_is_left_out_but_an_earlier_one_is_kept():
    at_max, earlier = _run(
        "[D.pickQuery('range=3M', '2026-11-01', '2026-12-07', '2026-12-07'),"
        " D.pickQuery('', '2026-11-01', '2026-11-20', '2026-12-07')]")
    assert at_max == "from=2026-11-01", "choosing the newest day must keep rolling forward"
    assert earlier == "from=2026-11-01&to=2026-11-20", "a deliberate earlier end date is the user's choice and stays"


def test_an_old_pinned_link_still_works_and_show_latest_drops_only_the_end_date():
    r, latest = _run(
        "[D.resolveRange({from: '2026-09-03', to: '2026-12-03'}, " + json.dumps(DATES) + "),"
        " D.latestQuery('from=2026-09-03&to=2026-12-03&page=2')]")
    assert r == {"from": "2026-09-03", "to": "2026-12-03", "min": "2026-09-01", "max": "2026-12-07"}
    assert latest == "from=2026-09-03"


def test_the_control_uses_the_rolling_queries_and_says_when_newer_data_is_hidden():
    src = (FRONT / "components" / "DateRangeControl.tsx").read_text(encoding="utf-8")
    assert "presetQuery(current, label)" in src and "pickQuery(current, f, t, max)" in src
    assert 'searchParams.get("to") && to < max' in src and "Show latest" in src


def test_only_pages_with_their_own_window_opt_out_of_rolling():
    """Forward calendars and forecasts compute their own window; every other range page must roll."""
    opted = sorted(p.parent.name for p in (FRONT / "app").glob("*/page.tsx") if "rolling={false}" in p.read_text(encoding="utf-8"))
    assert opted == ["auction-data", "auctions", "forecast"]


def test_a_forward_schedule_counts_its_presets_from_today_not_from_its_last_payment():
    # A1-13 (09-Dec-2026): the cash-flow ladder runs to 2027-04-08, so '1M' counted back from there and showed
    # Mar-Apr 2027. With forwardFrom=today a preset is the next N days, and the default keeps the last month in view.
    sched = ["2025-12-01", "2026-12-09", "2027-01-15", "2027-04-08"]
    one_m, three_m, default, allr, picked = _run(
        f"[D.resolveRange({{range: '1M'}}, {json.dumps(sched)}, 180, '2026-12-09'),"
        f" D.resolveRange({{range: '3M'}}, {json.dumps(sched)}, 180, '2026-12-09'),"
        f" D.resolveRange({{}}, {json.dumps(sched)}, 180, '2026-12-09'),"
        f" D.resolveRange({{range: 'All'}}, {json.dumps(sched)}, 180, '2026-12-09'),"
        f" D.resolveRange({{from: '2026-01-01', to: '2026-02-01'}}, {json.dumps(sched)}, 180, '2026-12-09')]")
    assert (one_m["from"], one_m["to"]) == ("2026-12-09", "2027-01-08")
    assert (three_m["from"], three_m["to"]) == ("2026-12-09", "2027-03-09")
    assert (default["from"], default["to"]) == ("2026-11-09", "2027-04-08")
    assert (allr["from"], allr["to"]) == ("2025-12-01", "2027-04-08")
    assert (picked["from"], picked["to"]) == ("2026-01-01", "2026-02-01")       # a reader's own window is kept


def test_auction_data_page_links_carry_only_the_readers_dates():
    # A1-13: every pagination link wrote the DEFAULT window (to = today), pinning a bookmarked page to that day.
    src = (FRONT / "app" / "auction-data" / "page.tsx").read_text(encoding="utf-8")
    assert "`/auction-data?from=${from}&to=${to}&page=${p}`" not in src
    assert "if (sp.to) q.set(\"to\", sp.to);" in src
