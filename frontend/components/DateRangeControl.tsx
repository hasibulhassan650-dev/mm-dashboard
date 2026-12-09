"use client";
import Link from "next/link";
import { useRouter, usePathname, useSearchParams } from "next/navigation";
import { RANGE_PRESETS, minusDays, presetQuery, pickQuery, latestQuery, absoluteQuery } from "@/lib/daterange";
import { fmtDate } from "@/lib/format";

/**
 * Unified date-range control: quick presets + custom From/To pickers, all
 * writing to the URL. Server pages read those, filter the data, and hand the
 * same slice to charts AND export — so "export the customised part" is
 * automatic. `min`/`max` are the data's real bounds (clamps the pickers);
 * presets are computed off `max` (the latest data date), not wall-clock.
 *
 * `rolling` (default): the window follows new data — presets write ?range=3M and
 * an end date at the newest data is never written (lib/daterange.ts says why).
 * Pages that compute their own window (forward calendars, forecasts) pass
 * rolling={false} and keep absolute ?from&to.
 */
export default function DateRangeControl({ min, max, from, to, rolling = true }:
  { min: string; max: string; from: string; to: string; rolling?: boolean }) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const current = searchParams.toString();
  const go = (q: string) => router.push(q ? `${pathname}?${q}` : pathname);

  function apply(f: string, t: string) {
    go(rolling ? pickQuery(current, f, t, max) : absoluteQuery(current, f, t));
  }

  function preset(label: string, days: number | "all") {
    if (rolling) return go(presetQuery(current, label));
    const f = days === "all" ? min : (minusDays(max, days) < min ? min : minusDays(max, days));
    go(absoluteQuery(current, f, max));
  }

  // which preset (if any) is currently active
  const named = rolling && !searchParams.get("to") ? searchParams.get("range") : null;
  const activeDays = named ?? (to === max
    ? RANGE_PRESETS.find((p) => (p.days === "all" ? from === min : from === minusDays(max, p.days) || (from === min && minusDays(max, p.days) < min)))?.label
    : undefined);

  // A pinned end date that hides newer data is said out loud, with the way back to the latest.
  const pinned = rolling && searchParams.get("to") && to < max;

  return (
    <div className="drc">
      <div className="drc-presets">
        {RANGE_PRESETS.map((p) => (
          <button key={p.label} className={"seg-b" + (activeDays === p.label ? " on" : "")} onClick={() => preset(p.label, p.days)}>
            {p.label}
          </button>
        ))}
      </div>
      <div className="drc-range">
        <input type="date" value={from} min={min} max={to} onChange={(e) => e.target.value && apply(e.target.value, to)} aria-label="From date" />
        <span className="drc-dash">→</span>
        <input type="date" value={to} min={from} max={max} onChange={(e) => e.target.value && apply(from, e.target.value)} aria-label="To date" />
      </div>
      {pinned && (
        <div className="drc-pinned" role="status" style={{ fontSize: 11.5, color: "var(--warn)", width: "100%" }}>
          Showing to {fmtDate(to)} · data runs to {fmtDate(max)} ·{" "}
          <Link href={latestQuery(current) ? `${pathname}?${latestQuery(current)}` : pathname}>Show latest</Link>
        </div>
      )}
    </div>
  );
}
