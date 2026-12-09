"""Guards for the 09-Dec-2026 five-lane audit (docs/AUDIT_DEC2026.md). Each test names the finding it pins and why."""
import datetime, importlib.util, pathlib, sys, types

ROOT = pathlib.Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend"


def _load_router(name):
    sys.path.insert(0, str(ROOT / "api"))
    spec = importlib.util.spec_from_file_location(f"_audit_{name}", ROOT / "api/routers" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Rows:
    def __init__(self, rows): self._rows = rows
    def fetchall(self): return [types.SimpleNamespace(_mapping=r) for r in self._rows]


class _Session:
    def __init__(self, rows): self.rows = rows
    def execute(self, *_a, **_k): return _Rows(self.rows)
    def close(self): pass


def test_omo_outstanding_ends_on_the_last_published_day_not_today(monkeypatch):
    # A2-01: the series ran to today, so a tranche dealt on the last published day D that matures D+1 dropped out and
    # nothing rolled in (D+1's deals are not yet known): the OMO cards read SLF/SDF 0.0k beside a panel reading
    # 622/2,600 for the same facilities. A stock measured on an unpublished day is a fabricated zero.
    omo = _load_router("omo")
    today = datetime.date.today()
    d = today - datetime.timedelta(days=2)                 # last day BB published
    rows = [{"transaction_date": d, "maturity_date": d + datetime.timedelta(days=1), "instrument": "SDF",
             "accepted_bdt_crore": 2600.0, "direction": "ABSORB"},
            {"transaction_date": d - datetime.timedelta(days=5), "maturity_date": today + datetime.timedelta(days=30),
             "instrument": "IBLF", "accepted_bdt_crore": 100.0, "direction": "INJECT"}]
    monkeypatch.setattr(omo, "get_session", lambda: _Session(rows))
    out = omo.get_outstanding(days=10)
    last = max(r["date"] for r in out)
    assert last == str(d), last
    on_last = {r["instrument"]: r["outstanding_bdt_crore"] for r in out if r["date"] == last}
    assert on_last == {"SDF": 2600.0, "IBLF": 100.0}


def test_securities_outstanding_excludes_matured_securities():
    # A3-01: the API lists every security ever stored; summing all of them put 'Total Outstanding' at 1,186k cr when
    # the live stock was ~871k (116 matured bills/bonds counted, and in the 'active' counts).
    src = (FRONT / "app/securities/page.tsx").read_text(encoding="utf-8")
    assert "const live = securities.filter((s) => s.maturity_date >= today)" in src
    for name in ("totalOut", "tbonds", "tbills", "frtb", "maturing90", "missingOut"):
        line = next(l for l in src.splitlines() if f"const {name} =" in l)
        assert "live." in line and "securities." not in line, line


def test_overview_auction_amounts_come_from_a_route_that_returns_them():
    # A4-03: the 'Securities Auctions' panel filtered curve rows on accepted_bdt_crore, which /api/yields/curve never
    # returns (the TS type marks it optional, so tsc could not see it): the panel was empty for every auction.
    import ast
    tree = ast.parse((ROOT / "api/routers/yields.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_latest_per_tenor")
    curve_sql = " ".join(c.value for c in ast.walk(fn) if isinstance(c, ast.Constant) and isinstance(c.value, str))
    page = (FRONT / "app/page.tsx").read_text(encoding="utf-8")
    block = page.split("const secAuctions", 1)[1].split(";", 1)[0]
    if "accepted_bdt_crore" not in curve_sql:
        assert "history.find(" in block, "secAuctions reads amounts off the curve, which has none"


def test_reserves_show_the_newest_month_that_has_reserves():
    # A4-04: BB publishes remittance before reserves, so the newest month can carry no reserve figure; reading
    # macro.latest showed '—' beside a +0.31 chip on Overview and /macro, and dropped the ticker's FX RES.
    for p in ("app/page.tsx", "app/macro/page.tsx", "app/layout.tsx"):
        src = (FRONT / p).read_text(encoding="utf-8")
        assert "latest?.gross_reserves_usd_bn" not in src and "latest.gross_reserves_usd_bn" not in src, p
        assert ".find((m) => m.gross_reserves_usd_bn != null)" in src, p


def _freshness():
    spec = importlib.util.spec_from_file_location("_audit_freshness", ROOT / "api/routers/freshness_logic.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def test_the_day_after_a_bank_holiday_does_not_require_the_holiday():
    # A1-07: only Fri/Sat counted as closed. On Thu 17-Dec-2026 (after Victory Day, Wed 16-Dec) call money would have
    # been required for 16-Dec, which BB never publishes: 'Behind' all day and a sentinel alert. A closure is not staleness.
    F = _freshness()
    thu, victory = datetime.date(2026, 12, 17), datetime.date(2026, 12, 16)
    assert F.required_date("callmoney", thu) == victory                     # the old blind rule, for contrast
    assert F.required_date("callmoney", thu, frozenset({victory})) == datetime.date(2026, 12, 15)
    # a series posted a working day late (OMO) steps over the holiday too
    assert F.required_date("omo", thu, frozenset({victory})) == datetime.date(2026, 12, 14)
    # a declared working Saturday IS a working day
    sat = datetime.date(2026, 10, 17)
    assert F.previous_working_day(sat + datetime.timedelta(days=1), open_days=frozenset({sat})) == sat


def test_freshness_is_judged_on_the_dhaka_date_not_utc():
    # A1-07: the API runs in UTC; from 00:00 to 06:00 Dhaka the UTC date is still yesterday.
    F = _freshness()
    assert F.dhaka_today(datetime.datetime(2026, 12, 16, 19, 0)) == datetime.date(2026, 12, 17)   # 01:00 Dhaka
    assert F.dhaka_today(datetime.datetime(2026, 12, 16, 17, 0)) == datetime.date(2026, 12, 16)   # 23:00 Dhaka
    meta = (ROOT / "api/routers/meta.py").read_text(encoding="utf-8")
    assert "today = dhaka_today()" in meta and "required_date(key, today, _closed, _open)" in meta
