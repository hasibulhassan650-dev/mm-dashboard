"""Guards for the 09-Dec-2026 five-lane audit (docs/AUDIT_DEC2026.md). Each test names the finding it pins and why."""
import datetime, importlib.util, pathlib, re, sys, types

ROOT = pathlib.Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend"


def _load_router(name):
    # api/ has its own db.py: leave neither its path nor its `db` behind, or a later `import db` gets the API's copy
    api, prior_db = str(ROOT / "api"), sys.modules.get("db")
    sys.path.insert(0, api)
    try:
        spec = importlib.util.spec_from_file_location(f"_audit_{name}", ROOT / "api/routers" / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(api)
        if prior_db is None:
            sys.modules.pop("db", None)
        else:
            sys.modules["db"] = prior_db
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


def test_schedule_never_calls_two_opposite_signs_by_one_name():
    # A3-02: /schedule showed 'Net' = inflow - outflow (by product) and 'Cumulative Net' = outflow - inflow (monthly) on
    # the same page, and the note and the API docstring described net borrowing with the wrong sign. A desk reading a
    # red '1,298' cannot know which way it points unless each column names its own direction.
    page = (FRONT / "app/schedule/page.tsx").read_text(encoding="utf-8")
    logic = (ROOT / "api/routers/schedule_logic.py").read_text(encoding="utf-8")
    assert '"net": None if status == "not_published" else round(inflow - outflow, 2)' in logic        # by product: in - out
    assert 'round(res["auction"]["total"] - res["inflow_total"], 2)' in logic                       # borrowing: out - in
    assert ">Net Inflow</th>" in page and ">Cumulative Net Borrowing (cr)</th>" in page
    assert ">Net</th>" not in page and ">Cumulative Net (cr)</th>" not in page
    assert "It is inflow minus auction outflow" not in page and "net_borrowing is an inflow-minus-outflow" not in logic


def _run_terminal(js: str):
    import json, shutil, subprocess, pytest
    node = shutil.which("node")
    if not node or not (FRONT / "node_modules" / "typescript").exists():
        pytest.skip("node + frontend/node_modules/typescript are needed to execute lib/terminal.ts")
    src = (FRONT / "lib/terminal.ts").read_text(encoding="utf-8")
    script = ("const ts = require('typescript');"
              f"const out = ts.transpileModule({json.dumps(src)}, {{compilerOptions: {{module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020}}}}).outputText;"
              "const m = {exports: {}}; new Function('module', 'exports', 'require', out)(m, m.exports, require); const T = m.exports;"
              f"console.log(JSON.stringify({js}));")
    r = subprocess.run([node, "-e", script], cwd=FRONT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_a_tenor_with_no_print_that_old_has_no_delta_not_zero():
    # A3-03: a tenor whose first print in the history is newer than the 1M target was compared with that first print
    # (a real-looking change), and a tenor with no history at all with ITSELF (0 bps). Unknown must read '—'.
    import json
    row = lambda t, y, d: {"tenor_label": t, "tenor_years": y, "cutoff_yield_pct": 0, "auction_date": d}
    curve = [dict(row("91D", 0.25, "2026-12-06"), cutoff_yield_pct=8.29), dict(row("20Y", 20, "2026-12-01"), cutoff_yield_pct=9.9),
             dict(row("5Y", 5, "2026-12-08"), cutoff_yield_pct=8.75)]
    history = [dict(row("91D", 0.25, "2026-11-01"), cutoff_yield_pct=8.0), dict(row("91D", 0.25, "2026-12-06"), cutoff_yield_pct=8.29),
               dict(row("20Y", 20, "2026-11-20"), cutoff_yield_pct=9.7), dict(row("20Y", 20, "2026-12-01"), cutoff_yield_pct=9.9)]
    cb = _run_terminal(f"T.buildCurve({json.dumps(curve)}, {json.dumps(history)})")
    assert cb["tenors"] == ["91D", "5Y", "20Y"]
    assert cb["monthAgoRef"] == [8.0, None, None]          # 20Y's first print (20-Nov) is not a month old; 5Y has none
    assert cb["weekAgoRef"] == [8.0, None, 9.9]            # the curve on 01-Dec: 91D stood at its 01-Nov print, 20Y printed that day
    assert cb["monthAgo"] == [8.0, 8.75, 9.9]               # the chart line stays continuous (drawn at today's value)
    view = (FRONT / "components/terminal/views/YieldsView.tsx").read_text(encoding="utf-8")
    assert "d.weekAgoRef?.[i] != null" in view and "d.monthAgoRef?.[i] != null" in view


def test_no_page_serves_the_previous_visits_data():
    # A1-01: `next: { revalidate: 300 }` is stale-WHILE-revalidate: 300 s is when an entry turns stale, not its maximum
    # age, so the first view after a quiet spell showed the previous visit's data (the audit capture showed 26-Oct figures
    # on 09-Dec) under a fresh 'Updated' stamp. Every API read is uncached and every page renders per request.
    import re
    api = "\n".join(l for l in (FRONT / "lib/api.ts").read_text(encoding="utf-8").splitlines()
                    if not l.lstrip().startswith(("//", "*", "/*")))          # code only, not the comment explaining why
    assert re.search(r"revalidate:\s*[1-9]", api) is None and 'await fetch(url.toString(), { cache: "no-store" })' in api
    cached = [p.relative_to(FRONT).as_posix() for p in (FRONT / "app").rglob("*.tsx")
              if re.search(r"export const revalidate = [1-9]", p.read_text(encoding="utf-8"))]
    assert not cached, cached


def test_the_hourly_run_books_a_new_auction_result_into_the_ladder():
    # A1-08 / A2-07: the hourly LIGHT run skips the GSOM pipeline, which is the only place auction RESULTS were joined to
    # the calendar and the ladder rebuilt; a result stored hourly sat as PLANNED (the offered amount) for up to ~7 h
    # (08-Dec 5Y: stored, still PLANNED). The light branch must do both, DB-only, whenever treasury stored rows.
    src = (ROOT / "weekly_fetch.py").read_text(encoding="utf-8")
    light = src.split("if LIGHT:", 1)[1].split("    else:", 1)[0]
    assert "if treasury_rows > 0:" in light
    assert light.index("confirm_auctions_from_results(session)") < light.index("rebuild_daily_flows(session)")
    # treasury runs (and sets the count) before this branch
    assert src.index("treasury_rows = result.get(\"rows\") or 0") < src.index("if LIGHT:")


def test_an_event_series_is_not_current_when_no_run_read_its_page():
    # A1-02: yields/OMO/FX read 'Current' whenever ANY run happened in 14 h; on 08/09-Dec every run read nothing for
    # ~30 h and these rows stayed green beside the reads defect. 'The job ran' and 'the job read BB' are different facts.
    meta = _load_router("meta")
    now = datetime.datetime.utcnow()
    iso = lambda h: (now - datetime.timedelta(hours=h)).isoformat()
    assert meta._event_current(iso(30), checked_recently=True) is False      # runs happened, none read the page
    assert meta._event_current(iso(2), checked_recently=True) is True
    assert meta._event_current(None, checked_recently=True) is True           # step never reported: old rule
    src = (ROOT / "api/routers/meta.py").read_text(encoding="utf-8")
    assert 'current = _event_current(_run_facts(key, runs).get("last_ok_run"), checked_recently)' in src


class TestInterbankFxPrintedOnAClosedDay:
    """A2-02: BB's interbank page printed Sat 10-Oct-2026 for Thu 08-Oct's figures. The phantom Saturday and the hole on
    08-Oct sat in the FX Market page for two months, and the guardian's 'missing 08-Oct' issue auto-cleared. The re-date
    is proven by the exchange-rate page's USD for 08-Oct (same market, same bid/ask/WAR), never inferred from the gap."""

    def _setup(self, usd_war=123.16, target_taken=False):
        import calendar_utils, db as dbmod
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from db import InterbankFx, FxRateDaily
        calendar_utils.load_calendar_rows([])
        eng = create_engine("sqlite:///:memory:"); dbmod.Base.metadata.create_all(eng); s = sessionmaker(bind=eng)()
        D = datetime.date
        s.add(InterbankFx(trade_date=D(2026, 10, 10), segment="SPOT", num_deals=46, volume_usd_mn=152.0,
                          low_rate=123.10, high_rate=123.22, war_rate=123.16))
        s.add(InterbankFx(trade_date=D(2026, 10, 10), segment="SWAP", num_deals=3, volume_usd_mn=20.0))
        s.add(FxRateDaily(rate_date=D(2026, 10, 8), published_date=D(2026, 10, 11), currency="USD",
                          bid_rate=123.10, ask_rate=123.22, war_rate=usd_war))
        if target_taken:
            s.add(InterbankFx(trade_date=D(2026, 10, 8), segment="SPOT", low_rate=1, high_rate=1, war_rate=1))
        s.commit()
        return s

    def teardown_method(self, _m):
        import calendar_utils
        calendar_utils.load_holidays(set(), set())

    def test_a_proven_closed_day_moves_whole_to_the_working_day_before(self):
        from engines.repair import self_heal
        from db import InterbankFx
        s = self._setup()
        rep = self_heal(s); s.commit()
        assert rep["repaired"].get("interbank-fx-date") == 2, rep
        assert {r.trade_date for r in s.query(InterbankFx).all()} == {datetime.date(2026, 10, 8)}

    def test_without_proof_it_is_reported_and_left_alone(self):
        from engines.repair import self_heal
        from db import InterbankFx
        s = self._setup(usd_war=123.30)                 # the exchange-rate page disagrees: no proof
        rep = self_heal(s); s.commit()
        assert not rep["repaired"].get("interbank-fx-date")
        assert all(r.trade_date == datetime.date(2026, 10, 10) for r in s.query(InterbankFx).all())

    def test_it_never_lands_on_a_day_that_already_holds_rows(self):
        from engines.repair import self_heal
        from db import InterbankFx
        s = self._setup(target_taken=True)                # 08-Oct holds OTHER figures: neither move nor delete
        rep = self_heal(s); s.commit()
        assert not rep["repaired"].get("interbank-fx-date") and not rep["repaired"].get("interbank-fx-duplicate")
        assert s.query(InterbankFx).filter(InterbankFx.trade_date == datetime.date(2026, 10, 10)).count() == 2

    def test_a_phantom_written_back_beside_its_moved_day_is_deleted(self):
        # Production 09 and 13-Dec: the move happened, then the hourly re-read of October wrote 10-Oct back, and the
        # 'target holds rows' rule left both on the FX Market page. Identical figures on every segment prove the copy.
        from engines.repair import self_heal
        from db import InterbankFx
        s = self._setup()
        self_heal(s); s.commit()                          # first heal: 10-Oct -> 08-Oct
        s.add(InterbankFx(trade_date=datetime.date(2026, 10, 10), segment="SPOT", num_deals=46, volume_usd_mn=152.0,
                          low_rate=123.10, high_rate=123.22, war_rate=123.16))
        s.add(InterbankFx(trade_date=datetime.date(2026, 10, 10), segment="SWAP", num_deals=3, volume_usd_mn=20.0))
        s.commit()                                        # BB's re-read writes the phantom back
        from db import DataAbsence                        # recorded 09-Dec: "BB's page ... carries no row ... nor do we"
        s.add(DataAbsence(dataset="fxmarket", absent_date=datetime.date(2026, 10, 8), kind="bb_omission",
                          reason="carries no row for this working day and nor do we"))
        s.commit()
        rep = self_heal(s); s.commit()
        assert rep["repaired"].get("interbank-fx-duplicate") == 2, rep
        assert {(r.trade_date, r.segment) for r in s.query(InterbankFx).all()} == {
            (datetime.date(2026, 10, 8), "SPOT"), (datetime.date(2026, 10, 8), "SWAP")}
        assert s.query(DataAbsence).count() == 0         # a 'BB omitted 08-Oct' record is false once 08-Oct is proven

    def test_the_hourly_read_stores_a_proven_closed_day_on_its_working_day(self):
        # The cause of the rewrite: the store wrote BB's printed date. Now the proven day lands on 08-Oct, a page that
        # also prints 08-Oct with the same figures loses the Saturday copy, and an unproven closed day stays as printed.
        from engines.repair import interbank_rows_on_open_days
        D = datetime.date
        s = self._setup()
        spot = dict(segment="SPOT", num_deals=46, volume_usd_mn=152.0, low_rate=123.10, high_rate=123.22, war_rate=123.16)
        swap = dict(segment="SWAP", num_deals=3, volume_usd_mn=20.0, low_rate=None, high_rate=None, war_rate=None)
        page = [dict(spot, trade_date=D(2026, 10, 10)), dict(swap, trade_date=D(2026, 10, 10))]
        rows, notes = interbank_rows_on_open_days(s, page)
        assert {r["trade_date"] for r in rows} == {D(2026, 10, 8)} and len(rows) == 2 and notes
        both = page + [dict(spot, trade_date=D(2026, 10, 8)), dict(swap, trade_date=D(2026, 10, 8))]
        rows, _ = interbank_rows_on_open_days(s, both)
        assert sorted(r["trade_date"] for r in rows) == [D(2026, 10, 8)] * 2
        odd = [dict(spot, trade_date=D(2026, 10, 10), war_rate=123.50)]     # the exchange-rate page disagrees
        rows, notes = interbank_rows_on_open_days(s, odd)
        assert rows[0]["trade_date"] == D(2026, 10, 10) and not notes


def test_cash_flows_columns_add_up_and_read_in_crore():
    # A3-07 / A5-14: the table's Maturity + Coupon != Inflow on 23/29/30-Dec (sukuk and buyback cash had no column, the
    # API did not even send them); KPIs read '20.0k mn' (thousand million) on a site that reads crore; 'Net' sat under an
    # Inflow/Outflow pair with the government's sign. Every part of total_inflow is served and shown, in crore, by side.
    agg = (ROOT / "engines/aggregation.py").read_text(encoding="utf-8")
    assert "total_inflow     = coupon_inflow + principal_inflow + buyback_inflow + sukuk_inflow" in agg
    flows = (ROOT / "api/routers/flows.py").read_text(encoding="utf-8")
    for col in ("buyback_inflow_bdt_mill", "sukuk_inflow_bdt_mill", "auction_outflow_best_mill"):
        assert col in flows.split("def get_flows", 1)[1].split("def ", 1)[0], col
    page = (FRONT / "app/cashflows/page.tsx").read_text(encoding="utf-8")
    assert "{cr(otherIn(r))}" in page and "Sukuk + Buyback (cr)" in page
    assert "k</span><span className=\"kpi-unit\">mn" not in page and "(mn)</th>" not in page
    assert "Net Govt Borrowing" in page and ">Net (mn)<" not in page


def test_no_figure_prints_its_unit_twice_and_forecast_has_a_neutral_state():
    # A5-05: fmtCrore() already ends in ' cr', and the forecast page appended another ('-21,706 cr cr').
    # A5-04: the 7-day label had two states, so a week with nothing known (net 0) read 'FLUSH - downward pressure'.
    import re
    hits = []
    for p in list((FRONT / "app").rglob("*.tsx")) + list((FRONT / "components").rglob("*.tsx")):
        src = p.read_text(encoding="utf-8")
        if re.search(r'fmtCrore\([^)]*\)\}( cr\b|</span><span className="kpi-unit">cr)', src):
            hits.append(p.relative_to(FRONT).as_posix())
    assert not hits, hits
    fc = (FRONT / "app/forecast/page.tsx").read_text(encoding="utf-8")
    assert "known flows about neutral" in fc and "net7 <= -NEUTRAL_BAND_CRORE" in fc


def test_the_brief_never_calls_gross_dealing_fresh_money_or_claims_why_banks_behave():
    # A5-01/A5-02: 'BB lent 22,131 cr of fresh money' was gross dealing (20,960 of it replaced maturing tranches that
    # day); 'weaker banks ... surplus they cannot lend' is a cause no data on the site supports.
    for p in ("api/routers/insights_logic.py", "engines/morning_brief.py"):
        src = (ROOT / p).read_text(encoding="utf-8")
        for phrase in ("fresh money", "cannot lend", "weaker banks", "seven working days"):
            assert phrase not in src, (p, phrase)


def test_on_record_banner_reads_as_sentences_not_raw_records():
    # A3-08 / A5-07: a hard 60-character slice printed 'bgiib: pr14381: BB lists this ...', 'omo-coverage: 1 day(s) the
    # market traded have no OMO operati', 'calendar-list: BB published its 2027 holiday list (https://w', under a claim
    # that each was 'explained or recorded with evidence' (false for two of three).
    import json, re, shutil, subprocess, pytest
    src = (FRONT / "components/DataWarning.tsx").read_text(encoding="utf-8")
    assert ".slice(0, 60)" not in src and "each explained or recorded with evidence" not in src
    block = src[src.index("  const LABEL: Record<string, string>"):src.index("  const onRecordBanner")]
    node = shutil.which("node")
    if not node:
        pytest.skip("node is needed")
    msgs = ["bgiib: pr14381: BB lists this BGIIB result (held 2026-11-10) but its notice could not be read. More text.",
            "omo-coverage: 1 day(s) the market traded have no OMO operations on record and no recorded absence",
            "calendar-list: BB published its 2027 holiday list (https://www.bb.org.bd/x.pdf) on 29-Nov; it is not loaded yet"]
    if not (FRONT / "node_modules" / "typescript").exists():
        pytest.skip("frontend/node_modules/typescript is needed")
    body = block + f"console.log(JSON.stringify({json.dumps(msgs)}.map(readable)));"
    js = ("const ts = require('typescript');"
          f"eval(ts.transpileModule({json.dumps(body)}, {{compilerOptions: {{target: ts.ScriptTarget.ES2020}}}}).outputText);")
    r = subprocess.run([node, "-e", js], cwd=FRONT, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out[0] == "BGIIB: BB lists this BGIIB result (held 2026-11-10) but its notice could not be read."
    assert out[1].startswith("OMO: 1 day(s) the market traded have no OMO operations on record")
    assert "https" not in out[2] and out[2].startswith("Holiday calendar: BB published its 2027 holiday list")
    assert all(not re.search(r"\w…", o) or o.endswith("…") for o in out)


def test_the_calendar_waiting_line_does_not_deny_a_published_list():
    # A5-08 / A1-11: the same status payload said 'BB posts the next list in late December' (waiting) and 'BB published
    # its 2027 holiday list' (notice). Once the yearly-list circular is on record, the waiting line must say what is late:
    # BB's holiday page, not BB.
    src = (ROOT / "validate.py").read_text(encoding="utf-8")
    block = src.split("holiday_calendar reaches only", 1)[0].rsplit("elif ahead < 45:", 1)[1]
    assert "status = 'YEARLY_LIST'" in block and "has not posted it yet" in block


def test_a_reread_that_changes_nothing_does_not_restamp_the_row():
    # A1-06: the yield upsert re-stamped ingested_utc on every hourly re-read, so 'Updated' / 'new row ... ago' read
    # 'just now' while the newest auction result was days old. Only a real change may move the stamp.
    import time, db as dbmod
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from db import PrimaryYieldSnapshot
    from engines.pipeline import upsert_primary_yield
    eng = create_engine("sqlite:///:memory:"); dbmod.Base.metadata.create_all(eng); s = sessionmaker(bind=eng)()
    D = datetime.date
    row = dict(snapshot_date=D(2026, 12, 8), auction_date=D(2026, 12, 7), issue_date=D(2026, 12, 8), tenor_label="91D",
               tenor_years=0.25, security_type="T_BILL", cutoff_yield_pct=8.2889, offered_bdt_crore=8647.89,
               accepted_bdt_crore=3000.0)
    upsert_primary_yield(s, dict(row)); s.commit()
    first = s.query(PrimaryYieldSnapshot).one().ingested_utc
    time.sleep(0.01)
    upsert_primary_yield(s, dict(row)); s.commit()
    assert s.query(PrimaryYieldSnapshot).one().ingested_utc == first, "an unchanged re-read moved the stamp"
    upsert_primary_yield(s, dict(row, accepted_bdt_crore=3500.0)); s.commit()
    assert s.query(PrimaryYieldSnapshot).one().ingested_utc > first, "a real change must move the stamp"


def test_one_word_per_concept_for_auction_amounts():
    # A2-05: primary_yield_snapshots.offered_bdt_crore is the BIDS RECEIVED (91D 06-Dec: 8,647.89) while the auction
    # calendar's 'offered' is BB's notified amount (3,000): 102 of 102 auctions differ, and both pages said 'Offered'.
    for p in ("app/yields/page.tsx", "components/terminal/AuctionExplorer.tsx"):
        src = (FRONT / p).read_text(encoding="utf-8")
        assert ">Offered" not in src and ">Bids" in src, p


def _front_sources():
    for d in ("app", "components"):
        for p in (FRONT / d).rglob("*.tsx"):
            yield p, p.read_text(encoding="utf-8")


def test_every_number_on_the_site_is_grouped_one_way_whatever_the_readers_browser():
    # A3-05 / F6: a bare toLocaleString() formats in the VIEWER's locale. A bn-BD browser printed Bengali digits or
    # lakh grouping "5,44,100" while the server rendered "544,100" (hydration mismatch), and it dropped trailing
    # zeros so one column read "5,310.9" beside "4,377.91". lib/format.ts pins en-US; nothing may bypass that.
    # Date/Time locale methods are banned outright: even pinned to en-US they render in the server's zone (UTC on
    # Vercel), which is the A3-10 bug; lib/format.ts's fmtDate/fmtDateTime convert to Dhaka.
    bad = []
    for p, src in _front_sources():
        for i, line in enumerate(src.splitlines(), 1):
            for m in re.finditer(r"\.toLocale(Date|Time)?String\(([^)]*)", line):
                if m.group(1) or not m.group(2).startswith('"en-US"'):
                    bad.append(f"{p.relative_to(FRONT)}:{i}")
    assert not bad, f"format through lib/format.ts or pin \"en-US\": {bad}"


def test_a_missing_rate_reads_as_a_dash_not_a_dash_percent():
    # A3-06: `${x?.toFixed(2) ?? "—"}%` appends % to the dash, so Ref Rates showed "1M-%" and T-Bills "-%".
    bad = [f"{p.relative_to(FRONT)}:{i}" for p, src in _front_sources() for i, line in enumerate(src.splitlines(), 1)
           if re.search(r'\?\.toFixed\(\d\)(?: \?\? "[^"]*")?\}%', line)]
    assert not bad, bad


def test_call_money_columns_print_every_day_at_the_precision_bb_prints():
    # F6: the Daily Summary mixed "5,441" and "4,377.91" in one column; a treasurer reads that as two precisions of data.
    src = (FRONT / "app" / "callmoney" / "page.tsx").read_text(encoding="utf-8")
    for col in ("amount_crore", "overnight_volume_crore", "total_volume_crore"):
        assert f"fmtNum(r.{col}, 2)" in src, col


def test_the_liquidity_brief_is_stamped_in_dhaka_time():
    # A3-10: the stamp was rendered on Vercel in UTC ("3:37 PM" when Dhaka read 21:37) while every other stamp says UTC+6.
    src = (FRONT / "components" / "LiquidityInsights.tsx").read_text(encoding="utf-8")
    assert "fmtDateTime(data.brief.generated_utc)" in src


def test_the_status_panel_never_says_all_checks_pass_while_a_feed_is_failing_to_read():
    # A1-12 / F4: the panel read "Data integrity: all checks pass" while the sukuk step had failed to read BB for
    # 18 days (an open failure outside the daily steps, so not an integrity defect). The tick must be earned.
    src = (FRONT / "components" / "terminal" / "UpdateStatus.tsx").read_text(encoding="utf-8")
    i_fail = src.index("s.data_health.ok && (s.data_health.open_failures ?? []).length > 0 ?")
    i_tick = src.index("Data integrity: all checks pass")
    assert i_fail < i_tick, "the open-failure branch must be tested before the green tick"
    assert "open_failures?:" in (FRONT / "lib" / "api.ts").read_text(encoding="utf-8")
