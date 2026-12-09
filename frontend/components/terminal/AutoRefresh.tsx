"use client";
import * as React from "react";
import { usePathname, useRouter } from "next/navigation";
import { useStatus } from "@/lib/statusStore";
import { decideRefresh, fingerprint, isTypingTarget, returnDue } from "@/lib/refreshPolicy";

/**
 * Re-renders the page once when the stored data moves on (a dataset's newest date or row count, or the Dhaka date),
 * and when a tab comes back after more than 10 minutes hidden. A refresh that does not land is never retried in a loop:
 * the reader gets a small 'New data stored · Reload' instead. `renderedAt` changes only when the server re-renders the
 * layout (a hard load or a refresh), which is how a landed refresh is recognised. Audit A1-14 / F2, 09-Dec-2026.
 */
export default function AutoRefresh({ renderedAt }: { renderedAt: number }) {
  const s = useStatus();
  const router = useRouter();
  const pathname = usePathname();
  const baseline = React.useRef<string | null>(null);
  const refreshedFor = React.useRef<string | null>(null);
  const refreshAt = React.useRef<number | null>(null);
  const hiddenAt = React.useRef<number | null>(null);
  const [returnPending, setReturnPending] = React.useState(false);
  const [notice, setNotice] = React.useState(false);

  // a server render landed: what triggered it is now what the page shows
  React.useEffect(() => {
    if (refreshedFor.current !== null) { baseline.current = refreshedFor.current; refreshedFor.current = null; }
  }, [renderedAt]);

  React.useEffect(() => {
    const onVis = () => {
      if (document.hidden) { hiddenAt.current = Date.now(); return; }
      if (returnDue(hiddenAt.current, Date.now())) setReturnPending(true);
      hiddenAt.current = null;
    };
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);

  React.useEffect(() => {
    const current = fingerprint(s as Parameters<typeof fingerprint>[0]);
    const el = typeof document !== "undefined" ? document.activeElement as HTMLElement | null : null;
    const now = Date.now();
    const d = decideRefresh({
      current, baseline: baseline.current, refreshedFor: refreshedFor.current, refreshAt: refreshAt.current,
      returnDue: returnPending, visible: !document.hidden, typing: isTypingTarget(el?.tagName, el?.isContentEditable),
      onLogin: pathname === "/login", now,
    });
    if (d === "adopt") baseline.current = current;
    else if (d === "refresh") {
      refreshedFor.current = current;
      refreshAt.current = now;
      setReturnPending(false);
      setNotice(false);
      React.startTransition(() => router.refresh());
    } else if (d === "notice") { setNotice(true); setReturnPending(false); }
    else if (d === "none") setNotice(false);
  }, [s, returnPending, pathname, router]);

  if (!notice) return null;
  return (
    <button type="button" onClick={() => location.reload()} className="seg-b"
      style={{ marginLeft: 8, fontSize: 11.5, color: "var(--warn)" }} title="Newer data is stored than this page shows">
      New data stored · Reload
    </button>
  );
}
