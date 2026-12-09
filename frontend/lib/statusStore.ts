"use client";
// The ONE client-side poll of /api/meta/status per tab. Every banner, the status panel and the auto-refresh read this
// store. Before 09-Dec-2026 each of 8-9 components ran its own 120 s loop against an endpoint that unions 11 tables
// (audit A1-14): Supabase egress for nothing, and panels that could disagree for up to two minutes.
import * as React from "react";
import { api, type MetaStatus } from "@/lib/api";
import { POLL_MS, MIN_POLL_GAP_MS } from "@/lib/refreshPolicy";

let snap: MetaStatus | null = null;
let lastFetch = 0;
let inflight = false;
let timer: ReturnType<typeof setInterval> | null = null;
const subs = new Set<() => void>();

/** Poll now unless the tab is hidden, a poll is running, or the last one was under MIN_POLL_GAP_MS ago. */
export function pollNow(): void {
  if (typeof document === "undefined" || document.hidden || inflight || Date.now() - lastFetch < MIN_POLL_GAP_MS) return;
  inflight = true;
  lastFetch = Date.now();
  api.status()
    .then((r) => { snap = r; subs.forEach((f) => f()); })
    .catch(() => {})
    .finally(() => { inflight = false; });
}

function onVisible() { if (!document.hidden) pollNow(); }

function subscribe(cb: () => void): () => void {
  subs.add(cb);
  if (subs.size === 1) {
    pollNow();
    timer = setInterval(pollNow, POLL_MS);
    document.addEventListener("visibilitychange", onVisible);
  }
  return () => {
    subs.delete(cb);
    if (subs.size === 0) {
      if (timer) clearInterval(timer);
      timer = null;
      document.removeEventListener("visibilitychange", onVisible);
    }
  };
}

export function useStatus(): MetaStatus | null {
  return React.useSyncExternalStore(subscribe, () => snap, () => null);
}
