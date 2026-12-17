"""The workbooks the browser builds, made by the real lib/sheet.ts and read back with openpyxl (audit A3-16)."""
import base64
import datetime
import io
import json
import pathlib
import re

from openpyxl import load_workbook

from tests.ts_run import run_ts

FRONT = pathlib.Path(__file__).resolve().parent.parent / "frontend"


def _sheet(rows):
    b64 = run_ts("lib/sheet", "(() => { const X = require('xlsx'); const wb = X.utils.book_new(); "
                 f"X.utils.book_append_sheet(wb, T.toSheet({json.dumps(rows)}), 'S'); return X.write(wb, {{ type: 'base64' }}); }})()")
    return load_workbook(io.BytesIO(base64.b64decode(b64)))["S"]


def test_a_cell_is_what_it_looks_like():
    ws = _sheet([{"auction_date": "2026-12-15", "ingested_utc": "2026-12-17T02:32:43.120000", "outstanding_bdt_mill": 9468.549999999999,
                  "cutoff_yield_pct": 9.508, "month": "2026-12", "has_results": True, "CB_REPO": None, "accepted_crore": 0},
                 {"auction_date": None, "CB_REPO": 5}])
    head = [c.value for c in ws[1]]
    assert head == ["Auction date", "Ingested (Dhaka time)", "Outstanding (BDT mn)", "Cutoff yield (%)", "Month", "Has results", "CB_REPO", "Accepted (crore)"]
    row = {h: c for h, c in zip(head, ws[2])}
    assert row["Auction date"].value == datetime.datetime(2026, 12, 15), "a date shifted by the PC's zone lands on the day before"
    assert row["Ingested (Dhaka time)"].value.replace(microsecond=0) == datetime.datetime(2026, 12, 17, 8, 32, 43)
    assert row["Outstanding (BDT mn)"].value == 9468.55 and row["Outstanding (BDT mn)"].number_format == "#,##0.00"
    assert row["Month"].value == "2026-12" and row["Has results"].value == "yes"
    assert row["CB_REPO"].value is None, "unknown is an empty cell, never 0"
    assert row["Accepted (crore)"].value == 0, "a real zero stays"
    assert ws["G3"].value == 5 and ws.auto_filter.ref == "A1:H3"


def test_a_market_abbreviation_is_written_as_one():
    assert run_ts("lib/sheet", "['overnight_war', 'isin', 'gross_reserves_usd_bn', 'forward_rate'].map(T.sheetHeader)") == [
        "Overnight WAR", "ISIN", "Gross reserves (USD bn)", "Forward rate"]


def test_two_keys_that_read_the_same_keep_their_own_names():
    assert [c.value for c in _sheet([{"amount_mn": 1, "amount_mill": 2}])[1]] == ["amount_mn", "amount_mill"]


def test_an_empty_table_still_makes_a_file():
    assert _sheet([]).max_row == 1


def test_every_browser_export_goes_through_it():
    raw = [str(p.relative_to(FRONT)) for d in ("app", "components", "lib") for p in (FRONT / d).rglob("*.ts*")
           if re.search(r"json_to_sheet|aoa_to_sheet", p.read_text(encoding="utf-8"))]
    assert not raw, f"rows written to Excel as raw API text: {raw}"
