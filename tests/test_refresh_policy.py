"""An open tab must follow the stored data, and the status endpoint is polled once per tab.

09-Dec-2026 audit (A1-14 / F2): pages are server-rendered snapshots, so a tab opened in the morning showed morning data
all day while the status panel beside it said newer data was stored; and 8-9 components each ran their own 120 s poll of
/api/meta/status (a union over 11 tables). These tests run the REAL lib/refreshPolicy.ts through node, and guard that the
status endpoint has exactly one client-side poller.
"""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend"
NODE = shutil.which("node")


def _run(js: str):
    if not NODE or not (FRONT / "node_modules" / "typescript").exists():
        pytest.skip("node + frontend/node_modules/typescript are needed to execute lib/refreshPolicy.ts")
    src = (FRONT / "lib" / "refreshPolicy.ts").read_text(encoding="utf-8")
    script = (
        "const ts = require('typescript');"
        f"const out = ts.transpileModule({json.dumps(src)}, {{compilerOptions: {{module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020}}}}).outputText;"
        "const m = {exports: {}}; new Function('module', 'exports', 'require', out)(m, m.exports, require); const P = m.exports;"
        f"console.log(JSON.stringify({js}));"
    )
    r = subprocess.run([NODE, "-e", script], cwd=FRONT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _status(as_of="2026-12-09", **ds):
    return {"as_of": as_of, "datasets": {k: {"latest_data": v[0], "rows": v[1], "ingested": v[2] if len(v) > 2 else None}
                                         for k, v in ds.items()}}


BASE = dict(current="B", baseline="A", refreshedFor=None, refreshAt=None, returnDue=False, visible=True, typing=False,
            onLogin=False, now=1_000_000)


def _decide(**kw):
    return _run(f"P.decideRefresh({json.dumps({**BASE, **kw})})")


def test_fingerprint_follows_data_not_reread_stamps():
    a = _status(callmoney=("2026-12-08", 10, "2026-12-09T10:00:00"), omo=("2026-12-08", 5))
    reread = _status(callmoney=("2026-12-08", 10, "2026-12-09T11:00:00"), omo=("2026-12-08", 5))   # only `ingested` moved
    newday = _status(callmoney=("2026-12-09", 11), omo=("2026-12-08", 5))
    second_op = _status(callmoney=("2026-12-08", 10), omo=("2026-12-08", 6))                          # same date, one more row
    reordered = {"as_of": a["as_of"], "datasets": dict(reversed(list(a["datasets"].items())))}
    midnight = _status(as_of="2026-12-10", callmoney=("2026-12-08", 10), omo=("2026-12-08", 5))
    fa, fr, fn, fs, fo, fm, fnull = _run(
        f"[{','.join('P.fingerprint(' + json.dumps(x) + ')' for x in (a, reread, newday, second_op, reordered, midnight))},"
        " P.fingerprint({datasets: {}, unreachable: true})]")
    assert fa == fr, "an hourly re-read that stored nothing new (A1-06) must not refresh every open tab"
    assert fn != fa and fs != fa, "a new day, or a second operation on the same day, is new data"
    assert fo == fa, "key order must not matter"
    assert fm != fa, "the Dhaka date rolling over re-renders 'tomorrow' / 'today'"
    assert fnull is None, "a failed status call is no reading at all"


def test_decision_table():
    assert _decide(onLogin=True) == "none"
    assert _decide(current=None) == "none"                                   # never a baseline or trigger from a failure
    assert _decide(baseline=None) == "adopt"
    assert _decide(refreshedFor="B", refreshAt=1_000_000 - 5_000) == "wait"   # a refresh is in flight
    assert _decide(visible=False) == "wait"
    assert _decide(typing=True) == "wait", "never pull the page out from under a desk entry"
    assert _decide(current="A") == "none"                                    # nothing new
    assert _decide(current="A", returnDue=True) == "refresh"                 # back after > 10 min: frozen words update
    assert _decide(refreshAt=1_000_000 - 30_000) == "wait"                   # under a minute since the last refresh
    assert _decide() == "refresh"


def test_a_refresh_that_never_lands_is_not_retried_in_a_loop():
    # The same payload that already triggered a refresh, seen again once that refresh should have landed: the page did
    # not re-render (network, session). Refreshing again would loop forever; the reader is told instead.
    assert _decide(refreshedFor="B", refreshAt=1_000_000 - 20_000) == "notice"
    assert _decide(refreshedFor="B", refreshAt=1_000_000 - 20_000, returnDue=True) == "notice"


def test_return_after_ten_minutes_and_typing_targets():
    assert _run("[P.returnDue(0, 600001), P.returnDue(0, 600000), P.returnDue(null, 9e9)]") == [True, False, False]
    assert _run("[P.isTypingTarget('INPUT'), P.isTypingTarget('TEXTAREA'), P.isTypingTarget('SELECT'),"
                " P.isTypingTarget('BUTTON'), P.isTypingTarget('DIV', true)]") == [True, True, True, False, True]


def test_the_status_endpoint_has_exactly_one_client_poller():
    files = [p for d in ("app", "components", "lib") for p in (FRONT / d).rglob("*.ts*")]
    def code(p):   # comments may mention api.status(); calls may not
        return "\n".join(l for l in p.read_text(encoding="utf-8").splitlines()
                         if not l.lstrip().startswith(("*", "//", "/*")))
    callers = sorted(p.relative_to(FRONT).as_posix() for p in files if "api.status(" in code(p))
    assert callers == ["app/omo/page.tsx", "lib/statusStore.ts"], callers      # omo: one server-side read per render
    defs = [p.relative_to(FRONT).as_posix() for p in files if re.search(r"function useStatus\b", p.read_text(encoding="utf-8"))]
    assert defs == ["lib/statusStore.ts"], defs
    store = (FRONT / "lib/statusStore.ts").read_text(encoding="utf-8")
    assert store.count("setInterval(") == 1 and "document.hidden" in store
    auto = (FRONT / "components/terminal/AutoRefresh.tsx").read_text(encoding="utf-8")
    assert "router.refresh()" in auto and "decideRefresh(" in auto
    mounts = sum(p.read_text(encoding="utf-8").count("<AutoRefresh ") for p in files)
    assert mounts == 1, mounts
    assert "renderedAt={renderedAt()}" in (FRONT / "app/layout.tsx").read_text(encoding="utf-8")
