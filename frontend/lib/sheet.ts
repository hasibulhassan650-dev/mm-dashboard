import * as XLSX from "xlsx";
import { parseTs } from "@/lib/format";

/** The browser-built workbooks (every Download button, Export all). Raw API rows went in as they were: dates as text,
 *  "outstanding_bdt_mill" for a header and 9468.549999999999 for 9468.55 (audit A3-16). */
type Row = Record<string, unknown>;

const DAY = 86_400_000;
// Excel counts days from 1899-12-30. Written as the number itself: SheetJS converts a JS Date through the PC's own zone, and
// Dhaka's 1899 offset (+6:01:40) moves every date to 23:58 of the day before.
const serial = (ms: number) => ms / DAY + 25569;

const UNIT: [RegExp, string][] = [
  [/_(bdt_mill|bdt_mn|bdt_million)$/, " (BDT mn)"], [/_(usd_mn|usd_mill|musd)$/, " (USD mn)"], [/_(usd_bn)$/, " (USD bn)"],
  [/_(mill|mn)$/, " (mn)"], [/_(bdt_crore|crore|cr)$/, " (crore)"], [/_(pct|percent)$/, " (%)"], [/_bps?$/, " (bp)"], [/_utc$/, " (Dhaka time)"],
];

const ACRONYM = /\b(isin|war|omo|sdf|slf|fx|epr|cpi|usd|bdt|bb|crr|slr|bpm6|mae|rmse|id|url)\b/g;

/** "outstanding_bdt_mill" -> "Outstanding (BDT mn)". A header already written for a reader, and a code (CB_REPO), stay. */
export function sheetHeader(key: string): string {
  if (key !== key.toLowerCase() || key.includes(" ")) return key;
  let unit = "";
  for (const [re, u] of UNIT) if (re.test(key)) { unit = u; key = key.replace(re, ""); break; }
  const words = key.replace(/_/g, " ").trim().replace(ACRONYM, (a) => a.toUpperCase());
  return words.charAt(0).toUpperCase() + words.slice(1) + unit;
}

/** One cell: a date is a date, a stamp is Dhaka time, a float has no tail. An unknown value is an EMPTY cell, never 0. */
export function sheetCell(key: string, v: unknown): XLSX.CellObject | null {
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "string") {
    if (/^\d{4}-\d{2}-\d{2}$/.test(v)) return { t: "n", v: serial(Date.parse(v)), z: "dd mmm yyyy" };
    if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(v)) return { t: "n", v: serial(parseTs(v).getTime() + 6 * 3_600_000), z: "dd mmm yyyy hh:mm" };
    return { t: "s", v };
  }
  if (typeof v === "number") {
    if (!Number.isFinite(v)) return null;
    const money = /\((BDT mn|mn|crore|USD mn|USD bn)\)$/.test(sheetHeader(key));
    return { t: "n", v: Number(v.toFixed(6)), ...(money ? { z: "#,##0.00" } : {}) };
  }
  if (typeof v === "boolean") return { t: "s", v: v ? "yes" : "no" };
  return { t: "s", v: JSON.stringify(v) };
}

export function toSheet(rows: Row[]): XLSX.WorkSheet {
  const keys = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  const heads = keys.map(sheetHeader);
  const ws: XLSX.WorkSheet = {};
  const at = (r: number, c: number) => XLSX.utils.encode_cell({ r, c });
  keys.forEach((k, c) => {
    // Two keys that read the same ("amount_mn", "amount_mill") keep their own names.
    ws[at(0, c)] = { t: "s", v: heads.filter((h) => h === heads[c]).length > 1 ? k : heads[c] };
    rows.forEach((row, i) => { const cell = sheetCell(k, row[k]); if (cell) ws[at(i + 1, c)] = cell; });
  });
  ws["!ref"] = XLSX.utils.encode_range({ s: { r: 0, c: 0 }, e: { r: rows.length, c: Math.max(0, keys.length - 1) } });
  ws["!cols"] = heads.map((h) => ({ wch: Math.min(Math.max(h.length + 2, 12), 40) }));
  if (keys.length) ws["!autofilter"] = { ref: ws["!ref"] };
  return ws;
}
