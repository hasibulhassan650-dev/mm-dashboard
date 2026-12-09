// When does an open tab re-render its page? Pure functions only (no React, no browser), so tests can run them in node.
//
// Why (audit A1-14 / F2, 09-Dec-2026): pages are server-rendered snapshots. A tab opened in the morning showed morning
// data all day while the status panel beside it said newer data was stored ("panel says 07 Dec, table doesn't").
import type { MetaStatus } from "@/lib/api";

export const POLL_MS = 120_000;            // one status poll per tab, every 2 min (was 8-9 independent loops)
export const MIN_POLL_GAP_MS = 30_000;     // an extra poll (tab shown again, panel opened) is never closer than this
export const RETURN_AFTER_MS = 600_000;    // a tab hidden this long refreshes when shown: 'tomorrow', 'N ago' were frozen
export const LAND_TIMEOUT_MS = 15_000;     // a refresh not landed by then is treated as failed (see 'notice')
export const MIN_REFRESH_GAP_MS = 60_000;  // never two automatic refreshes within a minute

/** What the page's data depends on: the Dhaka date and, per dataset, its newest data date and row count. NOT `ingested`:
 *  every hourly re-read re-stamps it (audit A1-06), which would refresh every open tab hourly for nothing.
 *  Null when the payload says nothing (the status call failed, or no datasets). Key order does not matter. */
export function fingerprint(s: (Pick<MetaStatus, "datasets" | "unreachable"> & { as_of?: string | null }) | null): string | null {
  if (!s || s.unreachable || !s.datasets || !Object.keys(s.datasets).length) return null;
  const parts = Object.keys(s.datasets).sort().map((k) => `${k}=${s.datasets[k].latest_data ?? ""}|${s.datasets[k].rows ?? ""}`);
  return [s.as_of ?? "", ...parts].join(";");
}

export interface RefreshInput {
  current: string | null;        // fingerprint of the newest status payload
  baseline: string | null;       // fingerprint the page on screen was rendered against
  refreshedFor: string | null;   // fingerprint that triggered the last automatic refresh, until it lands
  refreshAt: number | null;      // when that refresh was asked for (ms)
  returnDue: boolean;            // the tab was hidden > RETURN_AFTER_MS and has just been shown
  visible: boolean;
  typing: boolean;               // focus is in a form field: never pull the page out from under a desk entry
  onLogin: boolean;
  now: number;
}

export type RefreshDecision = "none" | "adopt" | "wait" | "refresh" | "notice";

/** One decision per status payload. First matching rule wins; see tests/test_refresh_policy.py for the table. */
export function decideRefresh(i: RefreshInput): RefreshDecision {
  if (i.onLogin) return "none";
  if (i.current === null) return "none";                                   // no reading: never a baseline, never a trigger
  if (i.baseline === null) return "adopt";                                 // first reading after a hard load
  const inFlight = i.refreshedFor !== null && i.refreshAt !== null && i.now - i.refreshAt < LAND_TIMEOUT_MS;
  if (inFlight) return "wait";
  if (!i.visible || i.typing) return "wait";                               // retry at the next poll
  const changed = i.current !== i.baseline;
  if (changed && i.current === i.refreshedFor) return "notice";            // that refresh never landed: never loop
  if (i.returnDue) return "refresh";
  if (!changed) return "none";
  if (i.refreshAt !== null && i.now - i.refreshAt < MIN_REFRESH_GAP_MS) return "wait";
  return "refresh";
}

export function isTypingTarget(tag?: string | null, editable?: boolean): boolean {
  return !!editable || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}

export function returnDue(hiddenAt: number | null, now: number): boolean {
  return hiddenAt !== null && now - hiddenAt > RETURN_AFTER_MS;
}
