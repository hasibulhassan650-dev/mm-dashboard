"""The exported workbooks, built and then read back.

A spreadsheet leaves the building. Once it is in someone's inbox nothing on the
site can explain it, so the file has to carry its own caveats and must not
contain a number that is really an absence. The rule these tests enforce:

    an unknown value is an EMPTY CELL, never 0

because a zero gets summed. "BB has not published an auction calendar for this
month" totalled as zero becomes "no borrowing that month", which is the exact
inversion of the truth.
"""
import datetime
import io
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.append(os.path.join(_ROOT, "api", "routers"))

from openpyxl import load_workbook

from export_logic import MONEY, build_workbook, filename  # noqa: E402


def _read(body: bytes):
    return load_workbook(io.BytesIO(body))


def _rows(ws):
    return list(ws.iter_rows(values_only=True))


class TestFormatting:
    @pytest.fixture
    def wb(self):
        body = build_workbook(
            "Test report",
            [("Monthly by product", [
                {"Month": "2026-10", "Redemption T-Bond": 5126.24, "Auction Total": 6030.0,
                 "Coupon Rate %": 10.4085, "Months": 3},
                {"Month": "2026-11", "Redemption T-Bond": 11367.0, "Auction Total": None,
                 "Coupon Rate %": None, "Months": 2},
            ])],
            facts=[("Unit", "BDT crore"), ("Window", "2026-10-01 to 2026-11-30")],
            caveats=["Blank means unknown, not zero."],
        )
        return _read(body)

    def test_the_cover_sheet_comes_first_and_carries_provenance(self, wb):
        assert wb.sheetnames[0] == "About this export"
        flat = " ".join(str(c) for row in _rows(wb["About this export"]) for c in row if c)
        assert "BDT crore" in flat
        assert "Generated (Dhaka time)" in flat
        assert "Blank means unknown" in flat

    def test_the_header_row_is_bold_and_frozen(self, wb):
        ws = wb["Monthly by product"]
        assert ws.cell(row=1, column=1).font.bold is True
        # freeze below the header and right of the first column
        assert ws.freeze_panes == "B2"

    def test_money_columns_carry_a_thousands_format(self, wb):
        ws = wb["Monthly by product"]
        assert ws.cell(row=2, column=2).number_format == MONEY

    def test_a_rate_column_is_not_formatted_as_money(self, wb):
        ws = wb["Monthly by product"]
        hdrs = [c.value for c in ws[1]]
        col = hdrs.index("Coupon Rate %") + 1
        assert ws.cell(row=2, column=col).number_format == "0.0000"

    def test_columns_are_given_a_usable_width(self, wb):
        ws = wb["Monthly by product"]
        assert all(d.width >= 11 for d in ws.column_dimensions.values())

    def test_an_autofilter_is_set(self, wb):
        assert wb["Monthly by product"].auto_filter.ref is not None

    def test_an_empty_sheet_says_so_rather_than_being_blank(self):
        wb = _read(build_workbook("T", [("Nothing", [])]))
        assert "No rows" in str(_rows(wb["Nothing"])[0][0])


class TestCellsAreWhatTheyLookLike:
    """Audit A3-16: dates were text (no pivot by month, no date maths), 9468.549999999999 was stored, 15 years printed as
    '15.00' and the cover gave the hour in UTC while the site is in Dhaka time."""
    @pytest.fixture
    def ws(self):
        return _read(build_workbook("T", [("S", [
            {"Auction Date": "2026-12-15", "Read": "2026-12-17T02:32:43.120000", "Month": "2026-12", "Tenure": 15, "Bids Accepted": 3,
             "Bids Received (crore)": 9468.549999999987, "Bids Offered (crore)": 5400, "Accepted (crore)": 1500, "Weighted Avg Price": 90.4806,
             "EPR less T-Bill (bp)": -88.9, "Auctions": 2, "Planned": 1.5},
            {"Auction Date": None, "Bids Accepted": 4}])]))["S"]

    def _cell(self, ws, header, row=2):
        return ws.cell(row=row, column=[c.value for c in ws[1]].index(header) + 1)

    def test_a_date_is_a_date(self, ws):
        c = self._cell(ws, "Auction Date")
        assert c.value == datetime.datetime(2026, 12, 15) and c.is_date and c.number_format == "dd mmm yyyy"
        assert self._cell(ws, "Auction Date", 3).value is None
        assert self._cell(ws, "Month").value == "2026-12", "a month is not a day"

    def test_a_stamp_is_written_in_dhaka_time(self, ws):
        assert self._cell(ws, "Read").value == datetime.datetime(2026, 12, 17, 8, 32, 43)

    def test_float_noise_is_gone(self, ws):
        assert self._cell(ws, "Bids Received (crore)").value == 9468.55

    def test_each_number_gets_its_own_format(self, ws):
        got = {h: self._cell(ws, h).number_format for h in
               ("Tenure", "Bids Accepted", "Auctions", "Bids Received (crore)", "Bids Offered (crore)", "Accepted (crore)", "Weighted Avg Price", "EPR less T-Bill (bp)", "Planned")}
        assert got == {"Tenure": "#,##0", "Bids Accepted": "#,##0", "Auctions": "#,##0", "Bids Received (crore)": MONEY, "Bids Offered (crore)": MONEY,
                       "Accepted (crore)": MONEY, "Weighted Avg Price": "0.0000", "EPR less T-Bill (bp)": "#,##0.0",
                       "Planned": MONEY}, "a column is a count only when every value is whole"

    def test_a_number_on_the_cover_is_a_number(self):
        ws = _read(build_workbook("T", [("S", [{"A": 1}])], facts=[("Net roll-off", -135833.94), ("As of", "2026-12-17")]))["About this export"]
        assert ws["B3"].value == -135833.94 and ws["B4"].value == datetime.datetime(2026, 12, 17)


class TestUnknownIsBlankNotZero:
    def test_a_none_stays_an_empty_cell(self):
        wb = _read(build_workbook("T", [("S", [
            {"Month": "2027-01", "Auction Total": None},
            {"Month": "2026-10", "Auction Total": 6030.0},
        ])]))
        ws = wb["S"]
        hdrs = [c.value for c in ws[1]]
        col = hdrs.index("Auction Total") + 1
        assert ws.cell(row=2, column=col).value is None, "unknown must not become 0"
        assert ws.cell(row=3, column=col).value == 6030.0

    def test_a_real_zero_is_still_written(self):
        # The rule is about ABSENCE. A genuine zero -- a T-Bill coupon, which is
        # zero by construction -- must survive as 0.
        wb = _read(build_workbook("T", [("S", [{"Coupon T-Bill": 0.0}])]))
        assert wb["S"].cell(row=2, column=1).value == 0

    def test_a_ragged_row_set_keeps_every_column(self):
        # Later rows carrying keys the first row lacks must not be dropped --
        # that would silently lose a product from the export.
        wb = _read(build_workbook("T", [("S", [
            {"A": 1.0}, {"A": 2.0, "B": 3.0},
        ])]))
        assert [c.value for c in wb["S"][1]] == ["A", "B"]
        assert wb["S"].cell(row=2, column=2).value is None


class TestFilename:
    def test_parts_are_joined_and_spaces_removed(self):
        assert filename("bd_gsec_schedule", "20y", "2026-10-01") == \
            "bd_gsec_schedule_20y_2026-10-01.xlsx"

    def test_empty_parts_are_skipped(self):
        assert filename("x", None, "", "a") == "x_a.xlsx"


class TestSheetNames:
    def test_an_illegal_sheet_name_is_sanitised(self):
        # Excel refuses []:*?/\ and anything over 31 chars; a rejected name
        # means the whole download fails to open.
        wb = _read(build_workbook("T", [("a/b:c*d?e[f]g" + "x" * 40, [{"A": 1}])]))
        name = wb.sheetnames[1]
        assert len(name) <= 31
        assert not any(c in name for c in "[]:*?/\\")


class TestTheDeploymentBoundary:
    def test_export_logic_imports_nothing_from_the_repo_root(self):
        import ast

        import export_logic
        forbidden = {"config", "db", "engines", "calendar_utils", "validate",
                     "fetchers", "parsers"}
        src = io.open(export_logic.__file__, encoding="utf-8").read()
        bad = []
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Import):
                bad += [a.name for a in node.names if a.name.split(".")[0] in forbidden]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                if node.module.split(".")[0] in forbidden:
                    bad.append(node.module)
        assert not bad, f"export_logic cannot import from the repo root: {bad}"

    def test_openpyxl_is_in_the_apis_own_requirements(self):
        # The repo root has it, but the API deploys rooted at api/ and cannot
        # see that file. Omitting it here is a production-only 500.
        with open(os.path.join(_ROOT, "api", "requirements.txt"), encoding="utf-8") as fh:
            assert "openpyxl" in fh.read()


class TestEveryExportIsFindable:
    """An export nobody can find is the same failure as a page missing from
    the nav, and this project has already had that one: six finished pages
    were absent from the sidebar and the answer was "I dont usually find it".

    The exports were real but scattered — a Download button per page and no
    way to answer "what can I get out of this, and for which dates?" without
    visiting six pages. The registry answers it, and this test is what keeps
    the registry true: every /export route in the API must be declared.
    """

    def _routes(self):
        import re
        from pathlib import Path
        found = {}
        for f in Path("api/routers").glob("*.py"):
            src = f.read_text(encoding="utf-8")
            prefix = {
                "flows": "/api/flows", "omo": "/api/omo", "securities": "/api/securities",
                "yields": "/api/yields", "macro": "/api/macro", "fx": "/api/fx",
            }.get(f.stem, f"/api/{f.stem}")
            for m in re.finditer(r'@router\.get\("([^"]*export[^"]*)"\)', src):
                found[prefix + m.group(1)] = f.stem
        return found

    def test_every_export_route_is_in_the_registry(self):
        import sys
        sys.path.insert(0, os.path.join(_ROOT, "api", "routers"))
        from export_registry import EXPORTS
        declared = {e.path for e in EXPORTS}
        routes = self._routes()
        missing = sorted(set(routes) - declared)
        assert not missing, (
            f"these export routes are not in the registry, so nothing on /export links "
            f"to them: {missing}. Add an Export() entry naming what the file contains.")

    def test_the_registry_does_not_promise_routes_that_do_not_exist(self):
        import sys
        sys.path.insert(0, os.path.join(_ROOT, "api", "routers"))
        from export_registry import EXPORTS
        routes = set(self._routes())
        phantom = sorted({e.path for e in EXPORTS} - routes)
        assert not phantom, f"the registry links to routes that do not exist: {phantom}"

    def test_each_entry_says_what_the_file_contains(self):
        """A label alone is not enough to choose between five workbooks."""
        import sys
        sys.path.insert(0, os.path.join(_ROOT, "api", "routers"))
        from export_registry import EXPORTS
        for e in EXPORTS:
            assert len(e.what) > 60, f"{e.key} does not explain what it contains"
            assert e.args, f"{e.key} declares no date arguments"

    def test_coverage_is_measured_not_written_down(self):
        """An export's earliest and latest row changes daily. A hardcoded
        answer would go stale and mislead, which is the whole failure mode
        this project exists to prevent."""
        import inspect
        import sys
        sys.path.insert(0, os.path.join(_ROOT, "api", "routers"))
        import export_registry
        src = inspect.getsource(export_registry)
        assert "MIN(" in src and "MAX(" in src, "coverage is no longer read from the data"


class TestTheModelRecalculates:
    """A model is not a report. The desk asked for a workbook it could drive —
    change the rollover assumption and watch the ladder move — not a picture of
    one afternoon's numbers with "model" in the filename.

    So the test of this export is not what it says; it is that the forward
    cells are FORMULAS, that every one of them reads an assumption from a cell
    the desk can edit, and that nothing BB published is driven by an
    assumption. A workbook of hardcoded projections would pass every other
    test here and be worthless.
    """

    def _wb(self):
        import datetime
        import io as _io
        import sys
        sys.path.insert(0, os.path.join(_ROOT, "api", "routers"))
        from model_logic import build_model
        from openpyxl import load_workbook

        d = [datetime.date(2026, 10, 19), datetime.date(2026, 10, 22)]
        data = {
            "dates": d,
            "omo": [{"date": d[0], "instrument": "CB_REPO", "dealt": 9977.85,
                     "maturing": None, "rate": 9.5},
                    {"date": d[1], "instrument": "CB_REPO", "dealt": None,
                     "maturing": 9977.85, "rate": None}],
            "auctions": [{"settlement": d[0], "type": "T_BILL", "tenor": "91D",
                          "offered": 30000.0, "accepted": 30000.0, "sale": 29374.8,
                          "cutoff": 8.5899, "status": "CONFIRMED"},
                         {"settlement": d[1], "type": "T_BOND", "tenor": "10Y",
                          "offered": 15000.0, "accepted": None, "sale": None,
                          "cutoff": None, "status": "PLANNED"}],
            "flows": [{"date": d[1], "coupon": 1266.75, "principal": None,
                       "buyback": None}],
        }
        return load_workbook(_io.BytesIO(build_model(data, today=d[0])))

    def test_the_forward_columns_are_formulas_not_numbers(self):
        ws = self._wb()["Model"]
        for col in range(2, 9):
            v = ws.cell(row=5, column=col).value
            assert isinstance(v, str) and v.startswith("="), \
                f"Model column {col} is a baked-in number, not a formula: {v!r}"

    def test_every_forward_figure_reads_an_editable_assumption(self):
        ws = self._wb()["Model"]
        formulas = " ".join(str(ws.cell(row=5, column=c).value) for c in range(2, 9))
        assert "Assumptions!" in formulas, \
            "nothing on the Model sheet refers to an assumption, so nothing can be driven"

    def test_the_assumptions_are_real_cells_with_values(self):
        ws = self._wb()["Assumptions"]
        found = {}
        for r in range(5, 5 + len(__import__("model_logic").ASSUMPTIONS)):
            label, value = ws.cell(row=r, column=1).value, ws.cell(row=r, column=2).value
            if label:
                found[label] = value
        assert any("rollover" in k.lower() for k in found), found
        assert all(not isinstance(v, str) or not v.startswith("=")
                   for v in found.values()), "an assumption is itself a formula"

    def test_every_assumption_is_actually_used(self):
        """An input that does nothing is a lie on the page — it invites the
        desk to turn a dial that is not connected."""
        import re
        import sys
        sys.path.insert(0, os.path.join(_ROOT, "api", "routers"))
        from model_logic import ASSUMPTIONS
        wb = self._wb()
        ws, asm = wb["Model"], wb["Assumptions"]
        used = set()
        for r in range(5, 8):
            for c in range(2, 9):
                for m in re.finditer(r"Assumptions!\$B\$(\d+)", str(ws.cell(row=r, column=c).value)):
                    used.add(int(m.group(1)))
        # An input may reach Model through a derived cell on Assumptions (the rate
        # shock does: Model reads the price AFTER shock). Follow those references
        # until nothing new is found, so "used" means "can change a Model figure".
        grew = True
        while grew:
            grew = False
            for row in list(used):
                for m in re.finditer(r"\$B\$(\d+)", str(asm.cell(row=row, column=2).value)):
                    if int(m.group(1)) not in used:
                        used.add(int(m.group(1)))
                        grew = True
        declared = {5 + i for i in range(len(ASSUMPTIONS))}
        unused = sorted(declared - used)
        assert not unused, (
            f"assumption row(s) {unused} are never referenced by any formula: "
            f"{[ASSUMPTIONS[r - 5][1] for r in unused]}")

    def test_published_figures_are_values_untouched_by_assumptions(self):
        ws = self._wb()["Auctions"]
        # BB's own sale value and cut-off, as numbers.
        row = [ws.cell(row=3, column=c).value for c in range(1, 9)]
        assert 29374.8 in row and 8.5899 in row
        for v in row:
            assert not (isinstance(v, str) and v.startswith("=")), \
                "a published auction figure is a formula"

    def test_an_unpublished_figure_is_blank_and_not_zero(self):
        ws = self._wb()["Auctions"]
        # The PLANNED row has no accepted face, no sale value and no cut-off.
        assert ws.cell(row=4, column=5).value is None
        assert ws.cell(row=4, column=6).value is None
        assert ws.cell(row=4, column=7).value is None

    def test_the_cumulative_column_chains_day_to_day(self):
        ws = self._wb()["Model"]
        assert ws.cell(row=5, column=8).value == "=$G5"
        assert ws.cell(row=6, column=8).value == "=$H5+$G6"

    def test_it_carries_a_read_me_that_says_which_cells_are_opinions(self):
        ws = self._wb()["Read me"]
        text = " ".join(str(ws.cell(row=r, column=c).value or "")
                        for r in range(1, 16) for c in (1, 2)).lower()
        assert "formula" in text and "opinion" in text
        assert "never zero" in text


class TestTheSummarySheet:
    """Headline analytics on the model - and every figure a formula over Model.

    A summary typed in at build time is a picture of one afternoon: change the
    rollover assumption and it would not move, which is exactly what the Model
    sheet exists to avoid. The ranges must also end on the Model's real last row
    - a fixed range quietly drops every day past it.
    """

    def _wb(self, n=2):
        import datetime
        import io as _io
        import sys
        sys.path.insert(0, os.path.join(_ROOT, "api", "routers"))
        from model_logic import build_model
        from openpyxl import load_workbook
        start = datetime.date(2026, 10, 19)
        d = [start + datetime.timedelta(days=i) for i in range(n)]
        data = {"dates": d,
                "omo": [{"date": d[0], "instrument": "CB_REPO", "dealt": 100.0,
                         "maturing": None, "rate": 9.5}] if d else [],
                "auctions": [], "flows": []}
        return load_workbook(_io.BytesIO(build_model(data, today=start)))

    def test_every_figure_is_a_formula_over_the_model_sheet(self):
        ws = self._wb()["Summary"]
        for r in range(5, 16):
            v = ws.cell(row=r, column=2).value
            assert isinstance(v, str) and v.startswith("=") and "Model!" in v \
                or "SUM(Model!" in str(v), f"Summary row {r} is not a formula over Model: {v!r}"

    def test_ranges_end_on_the_last_model_row_not_a_fixed_number(self):
        ws = self._wb(n=400)["Summary"]               # longer than any fixed cap
        last = 4 + 400
        assert f"$G${last}" in ws["B5"].value and f"$G${last + 1}" not in ws["B5"].value
        assert f"$H${last}" in ws["B7"].value

    def test_no_data_is_blank_not_zero(self):
        """An average of nothing is not 0 - someone would read it as a quiet day."""
        ws = self._wb()["Summary"]
        for r in (5, 6, 7, 8, 9, 10):
            assert ws.cell(row=r, column=2).value.startswith('=IF(COUNT('), r

    def test_the_peak_date_is_looked_up_on_the_same_range_as_the_peak(self):
        ws = self._wb()["Summary"]
        assert "$G$" in ws["B5"].value and "$G$" in ws["C5"].value      # drain: net
        assert "$H$" in ws["B7"].value and "$H$" in ws["C7"].value      # cumulative

    def test_two_charts_read_the_model_sheet(self):
        ws = self._wb()["Summary"]
        assert len(ws._charts) == 2          # no auctions in this window, so no cover chart
        for ch in ws._charts:
            assert all("Model" in s.val.numRef.f for s in ch.series)

    def test_the_cover_chart_exists_only_when_there_are_auctions_and_reads_them(self):
        import datetime
        import io as _io
        import sys
        sys.path.insert(0, os.path.join(_ROOT, "api", "routers"))
        from model_logic import build_model
        from openpyxl import load_workbook
        d = datetime.date(2026, 10, 19)
        data = {"dates": [d], "omo": [], "flows": [],
                "auctions": [{"settlement": d, "type": "T_BILL", "tenor": "91D", "offered": 3000.0,
                              "accepted": 3000.0, "sale": 2940.0, "cutoff": 8.5, "status": "CONFIRMED",
                              "bids": 7500.0}]}
        ws = load_workbook(_io.BytesIO(build_model(data, today=d)))["Summary"]
        assert len(ws._charts) == 3
        assert "Auctions" in ws._charts[2].series[0].val.numRef.f

    def test_charts_cover_every_day_not_a_fixed_prefix(self):
        ws = self._wb(n=400)["Summary"]
        last = 4 + 400
        for ch in ws._charts:
            assert all(f"${last}" in s.val.numRef.f for s in ch.series), "series stops short"
            assert f"${last}" in ch.series[0].cat.numRef.f, "x-axis stops short"

    def test_an_empty_window_builds_without_charts(self):
        """$5:$4 is an invalid range; an empty window must still produce a file."""
        ws = self._wb(n=0)["Summary"]
        assert len(ws._charts) == 0 and "No dates" in str(ws["A5"].value)

    def test_nothing_newer_than_excel_2007(self):
        """MINIFS/XLOOKUP/LET need a prefix openpyxl does not write: #NAME? in Excel."""
        wb = self._wb()
        text = " ".join(str(c.value) for row in wb["Summary"].iter_rows() for c in row)
        import re
        for fn in ("MINIFS", "MAXIFS", "XLOOKUP", "FILTER(", "TEXTJOIN", "XMATCH"):
            assert fn not in text.upper(), fn
        # IFS( and LET( are new functions, but AVERAGEIFS( / COUNTIFS( / SUMIFS( are
        # Excel 2007 and contain the same letters - match on a word boundary.
        for fn in (r"\bIFS\(", r"\bLET\("):
            assert not re.search(fn, text.upper()), fn

    def test_a_day_without_an_omo_row_is_flagged_on_model(self):
        ws = self._wb()["Model"]
        assert "COUNTIF(OMO!" in ws["I5"].value
        assert ws["I4"].value == "OMO published?"


def test_the_model_counts_sukuk_cash_like_the_ladder_does():
    """The workbook and the ladder must give the same Govt cash in, or the desk's
    two views of one day disagree by exactly the product one of them dropped."""
    import io as _io
    import sys
    sys.path.insert(0, os.path.join(_ROOT, "api", "routers"))
    from model_logic import build_model
    from openpyxl import load_workbook
    import datetime
    d = datetime.date(2026, 12, 30)
    data = {"dates": [d], "omo": [], "auctions": [],
            "flows": [{"date": d, "coupon": None, "principal": None, "buyback": None,
                       "sukuk": 50000.0}]}
    wb = load_workbook(_io.BytesIO(build_model(data, today=d)))
    heads = [c.value for c in wb["Govt flows"][2]]
    assert "Sukuk in (mn)" in heads
    assert "'Govt flows'!$E:$E" in wb["Model"]["F5"].value


class TestRateShockDevolutionAndCover:
    """The inputs the desk asked for, each of which must be USED, VISIBLE and honest.

    An input that does nothing invites the desk to turn a dial that is not connected;
    one that does something nobody can see is worse. The shock reaches Model only
    through two derived cells on Assumptions, so its entire effect is inspectable.
    """

    def _wb(self):
        import datetime
        import io as _io
        import sys
        sys.path.insert(0, os.path.join(_ROOT, "api", "routers"))
        from model_logic import build_model
        from openpyxl import load_workbook
        d = datetime.date(2026, 10, 19)
        data = {"dates": [d], "omo": [], "flows": [],
                "auctions": [{"settlement": d, "type": "T_BILL", "tenor": "91D", "offered": 3000.0,
                              "accepted": 3000.0, "sale": 2940.0, "cutoff": 8.5, "status": "CONFIRMED",
                              "bids": 7500.0}]}
        return load_workbook(_io.BytesIO(build_model(data, today=d)))

    def test_the_new_inputs_exist_with_neutral_defaults(self):
        sys_path = os.path.join(_ROOT, "api", "routers")
        import sys
        sys.path.insert(0, sys_path)
        from model_logic import ASSUMPTIONS
        d = {a[0]: a[2] for a in ASSUMPTIONS}
        # Defaults must not change today's numbers: no shock, no devolvement.
        assert d["devolvement_share"] == 0.0 and d["rate_shock_bp"] == 0
        assert d["bill_duration"] > 0 and d["bond_duration"] > 0

    def test_the_price_after_shock_is_two_visible_formula_cells(self):
        ws = self._wb()["Assumptions"]
        rows = {ws.cell(row=r, column=1).value: ws.cell(row=r, column=2).value for r in range(5, 25)}
        for k in ("T-Bill price after shock", "T-Bond price after shock"):
            f = rows[k]
            assert isinstance(f, str) and f.startswith("=") and "10000" in f, (k, f)

    def test_model_reads_the_shocked_price_not_the_raw_one(self):
        m = self._wb()["Model"]["E5"].value
        asm = self._wb()["Assumptions"]
        derived = {asm.cell(row=r, column=1).value: r for r in range(5, 25)}
        bill_eff = f"$B${derived['T-Bill price after shock']}"
        bond_eff = f"$B${derived['T-Bond price after shock']}"
        assert bill_eff in m and bond_eff in m
        # the raw price rows (7 and 8) must no longer appear in Model directly
        assert "$B$7" not in m and "$B$8" not in m

    def test_devolvement_applies_to_the_planned_term_only(self):
        m = self._wb()["Model"]["E5"].value
        i = m.index('"PLANNED"')
        assert "(1-Assumptions!$B$9)" in m[i:] or "(1-Assumptions!$B$" in m[i:]
        assert "(1-Assumptions!$B$" not in m[:i]

    def test_a_bond_beside_a_bill_is_not_priced_at_the_bills_price(self):
        """The old formula chose ONE price for the whole day: any bill that settled
        made a same-day bond cost 98 per 100 instead of 100."""
        m = self._wb()["Model"]["E5"].value
        assert '"T_BILL")' in m and '"<>T_BILL"' in m
        assert "IF(SUMIFS" not in m

    def test_cover_is_a_formula_blank_when_bids_equal_accepted(self):
        ws = self._wb()["Auctions"]
        assert ws["I2"].value == "Bids received (cr)" and ws["J2"].value == "Cover (x)"
        f = ws["J3"].value
        assert f.startswith("=IF(AND(N(I3)>0,N(E3)>0,ABS(I3-E3)>") and '"")' in f
        assert ws["I3"].value == 7500.0

    def test_summary_carries_average_cover_by_product(self):
        ws = self._wb()["Summary"]
        labels = [ws.cell(row=r, column=1).value for r in range(5, 25)]
        assert "Average cover, T-Bill (confirmed)" in labels and "Average cover, FRTB (confirmed)" in labels

    def test_the_read_me_explains_the_shock_is_an_approximation(self):
        ws = self._wb()["Read me"]
        text = " ".join(str(ws.cell(row=r, column=c).value or "") for r in range(1, 30) for c in (1, 2)).lower()
        assert "duration approximation" in text and "never a published sale value" in text
