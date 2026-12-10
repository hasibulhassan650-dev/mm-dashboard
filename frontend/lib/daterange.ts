/**
 * Date-range helpers shared by the server pages. resolveRange turns the URL's
 * ?range / ?from&to (plus the data's real min/max) into a concrete [from,to]
 * window; inRange filters a row by its date field. Presets are computed off the
 * latest DATA date, so filtering and the picker agree.
 *
 * A window must FOLLOW new data. Until 09-Dec-2026 every preset wrote the latest
 * date of that moment into the link (?to=2026-12-03); reopened from the address
 * bar days later, the Call Money table still stopped at 03 Dec while the status
 * panel said 07 Dec. So a preset writes a RELATIVE window (?range=3M) and a picked
 * end date at the newest data is left out of the link (tests/test_date_ranges.py).
 */
import { todayDhaka } from "@/lib/format";

export const RANGE_PRESETS: { label: string; days: number | "all" }[] = [
  { label: "1M", days: 30 }, { label: "3M", days: 90 }, { label: "6M", days: 180 },
  { label: "1Y", days: 365 }, { label: "2Y", days: 730 }, { label: "All", days: "all" },
];

export function minusDays(dateStr: string, days: number): string {
  const d = new Date(dateStr + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() - days);
  return d.toISOString().slice(0, 10);
}

/** `forwardFrom` is for a FORWARD schedule (the cash-flow ladder): its newest date is the last scheduled payment years
 *  ahead, so counting presets back from it made '1M' show Mar-Apr 2027 on 09-Dec-2026 (audit A1-13). With it, a preset
 *  runs FORWARD from that day (today), and the default window is the last 30 days plus everything scheduled after. */
export function resolveRange(
  sp: { from?: string; to?: string; range?: string },
  dates: (string | null | undefined)[],
  defaultDays = 90,
  forwardFrom?: string,
): { from: string; to: string; min: string; max: string } {
  const clean = dates.filter(Boolean).map((d) => (d as string).slice(0, 10)).sort();
  const min = clean[0] ?? "2007-01-01";
  const max = clean[clean.length - 1] ?? todayDhaka();
  if (forwardFrom && !sp.from && !sp.to) {
    const fwd = sp.range ? RANGE_PRESETS.find((p) => p.label === sp.range) : undefined;
    const start = forwardFrom < min ? min : forwardFrom > max ? max : forwardFrom;
    if (fwd && fwd.days !== "all") {
      const end = minusDays(start, -fwd.days);
      return { from: start, to: end > max ? max : end, min, max };
    }
    if (!fwd) {
      const back = minusDays(start, 30);
      return { from: back < min ? min : back, to: max, min, max };
    }
  }
  let to = sp.to ? sp.to.slice(0, 10) : max;
  if (to > max) to = max;
  if (to < min) to = max;
  const preset = sp.range ? RANGE_PRESETS.find((p) => p.label === sp.range) : undefined;
  let from = preset
    ? (preset.days === "all" ? min : minusDays(to, preset.days))
    : (sp.from ? sp.from.slice(0, 10) : minusDays(max, defaultDays));
  if (from < min) from = min;
  if (from > to) from = min;
  return { from, to, min, max };
}

export function inRange(dateStr: string | null | undefined, from: string, to: string): boolean {
  if (!dateStr) return false;
  const d = dateStr.slice(0, 10);
  return d >= from && d <= to;
}

const PAGING = ["days", "page"];          // a new window starts on its first page

/** The query for a preset button: a relative window, recomputed off the newest data on every render. */
export function presetQuery(current: string, label: string): string {
  const p = new URLSearchParams(current);
  for (const k of [...PAGING, "from", "to"]) p.delete(k);
  p.set("range", label);
  return p.toString();
}

/** The query for a picked window. An end date at (or past) the newest data is left out, so the window keeps rolling. */
export function pickQuery(current: string, from: string, to: string, max: string): string {
  const p = new URLSearchParams(current);
  for (const k of [...PAGING, "range"]) p.delete(k);
  p.set("from", from);
  if (to >= max) p.delete("to"); else p.set("to", to);
  return p.toString();
}

/** The query that drops a pinned end date ("Show latest"). */
export function latestQuery(current: string): string {
  const p = new URLSearchParams(current);
  for (const k of [...PAGING, "to"]) p.delete(k);
  return p.toString();
}

/** For pages that compute their own window (forward calendars, forecasts): absolute dates, as they always had. */
export function absoluteQuery(current: string, from: string, to: string): string {
  const p = new URLSearchParams(current);
  for (const k of [...PAGING, "range"]) p.delete(k);
  p.set("from", from);
  p.set("to", to);
  return p.toString();
}
