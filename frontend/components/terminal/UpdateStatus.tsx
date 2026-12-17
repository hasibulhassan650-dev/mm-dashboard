"use client";
import * as React from "react";
import { useStatus, pollNow } from "@/lib/statusStore";
import { feedLabel } from "@/lib/feeds";
import { timeAgo, fmtDate, fmtDateTime, parseTs } from "@/lib/format";

// Order datasets by importance for the panel.
const ORDER = ["yields", "omo", "callmoney", "repo", "fx", "fxmarket", "fxrates",
               "refrate", "flows", "secondary", "securities"];

function hoursSince(iso: string | null): number {
  if (!iso) return Infinity;
  return (Date.now() - parseTs(iso).getTime()) / 3.6e6;
}

/** What is wrong, by failure class (engines/failures.py). "Failing to read Bangladesh Bank" was said of a feed BB had served
 *  and our own parser had refused, which sends the reader looking for the fault in the wrong place. */
function failureWords(cls: string): string {
  if (cls === "PARSE_DEGRADED") return "was served by BB, but our reader could not make sense of part of it";
  if (cls === "DB_CONSTRAINT") return "was read, but a row BB printed is refused by our checks";
  if (cls === "PDF_UNSERVED") return "lists a file on BB's site that BB does not serve";
  if (cls === "BB_DOWN") return "cannot be read: BB's site is down or under maintenance";
  if (cls === "UNKNOWN") return "reports an error nobody has classified yet";
  return "could not be read from Bangladesh Bank";
}

export default function UpdateStatus() {
  const [open, setOpen] = React.useState(false);
  const s = useStatus();   // the tab's one shared status poll (lib/statusStore.ts)
  const btnRef = React.useRef<HTMLButtonElement>(null);

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { setOpen(false); btnRef.current?.focus(); }   // close AND hand focus back to the trigger
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // staleness of the most recent refresh run. Runs are HOURLY (cloud clock, 60 of 60 on time when audited 09-Dec-2026,
  // plus the desk PC): three missed in a row is a stalled refresh, not a quiet BB (audit A1-05; was '3x/day => < 10h').
  const runAge = hoursSince(s?.last_run ?? null);
  const unreachable = !!s?.unreachable;   // the status call failed: the numbers below are placeholders, not a reading
  const healthy = !unreachable && runAge < 3;
  const keys = s ? ORDER.filter((k) => s.datasets[k]).concat(Object.keys(s.datasets).filter((k) => !ORDER.includes(k))) : [];

  return (
    <div style={{ position: "relative" }}>
      <button ref={btnRef} className="status" onClick={() => { setOpen((o) => !o); pollNow(); }}
        title="Data update status" aria-label="Data update status" aria-expanded={open} aria-haspopup="dialog"
        style={{ background: "none", border: "none", cursor: "pointer", padding: "4px 6px", borderRadius: 7 }}>
        <span className="status-dot" style={{ background: healthy ? "var(--pos)" : "var(--warn)", boxShadow: `0 0 0 3px color-mix(in oklab, ${healthy ? "var(--pos)" : "var(--warn)"} 22%, transparent)` }} />
        <span className="status-txt">Refreshed</span>
        <span className="status-time" suppressHydrationWarning>{unreachable ? "unreachable" : s?.last_run ? timeAgo(s.last_run) : "—"}</span>
      </button>

      {open && (
        <>
          <div onClick={() => setOpen(false)} style={{ position: "fixed", inset: 0, zIndex: 79 }} />
          <div role="dialog" aria-label="Data updates" style={{ position: "absolute", top: "calc(100% + 8px)", right: 0, zIndex: 80, width: "min(360px, calc(100vw - 24px))", background: "var(--panel)", border: "1px solid var(--border)", borderRadius: 12, boxShadow: "0 16px 50px rgba(0,0,0,.45)", padding: 14, animation: "drillIn .14s ease" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 4 }}>
              <h3 className="panel-title">Data Updates</h3>
              <span style={{ fontSize: 11, color: "var(--fg-mute)" }}>{s?.cadence || "Auto-refreshed"}</span>
            </div>
            {/* WHEN THE REFRESH ACTUALLY RAN — the headline, separate from data dates */}
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10,
              background: "var(--bg-elev)", border: "1px solid var(--border)", borderRadius: 9,
              padding: "9px 11px", margin: "0 0 8px" }}>
              <span style={{ display: "flex", flexDirection: "column" }}>
                <span style={{ fontSize: 10, textTransform: "uppercase", letterSpacing: ".5px", color: "var(--fg-mute)" }}>Last refresh run</span>
                <b className="mono" style={{ fontSize: 13, color: healthy ? "var(--pos)" : "var(--warn)" }} suppressHydrationWarning>
                  {s?.last_run ? timeAgo(s.last_run) : "unknown"}
                </b>
              </span>
              <span className="mono" suppressHydrationWarning style={{ fontSize: 10.5, color: "var(--fg-mute)", textAlign: "right" }}>
                {s?.last_run ? fmtDateTime(s.last_run) : ""}
              </span>
            </div>
            {unreachable && (
              <div role="alert" style={{ fontSize: 11.5, color: "var(--neg)", fontWeight: 600, marginBottom: 10 }}>
                ⚠ Data service unreachable — the figures on the site may be missing or zero. Nothing below is a reading.
              </div>
            )}
            <p style={{ fontSize: 11, color: "var(--fg-dim)", margin: "0 0 12px" }}>
              Not live — fetched from Bangladesh Bank on a schedule ({s?.cadence?.toLowerCase() || "auto-refreshed"}).
              Weekends &amp; non-auction days simply have no new data to publish.
            </p>

            {s?.data_health && (
              // A1-12 / F4: 'all checks pass' sat beside a feed that had not read BB for 18 days. The tick is earned
              // only when the stored data passes AND no step is failing to read; otherwise the failing feeds are named.
              s.data_health.ok && (s.data_health.open_failures ?? []).length > 0 ? (
                <div style={{ fontSize: 11.5, color: "var(--warn)", marginBottom: 10 }}>
                  ⚠ Data integrity: stored data passes its checks, but{" "}
                  {s.data_health.open_failures!.map((f, i) => (
                    <React.Fragment key={f.step}>{i ? "; " : ""}<b>{feedLabel(f.step)}</b>{" "}{failureWords(f.class)}{f.first_failed_utc ? ` (since ${fmtDate(f.first_failed_utc)})` : ""}</React.Fragment>
                  ))}
                </div>
              ) : s.data_health.ok ? (
                <div style={{ fontSize: 11.5, color: "var(--pos)", marginBottom: 10, display: "flex", alignItems: "center", gap: 6 }}>
                  <span style={{ width: 14, height: 14, borderRadius: "50%", background: "color-mix(in oklab, var(--pos) 20%, transparent)", display: "grid", placeItems: "center", fontSize: 9 }}>✓</span>
                  Data integrity: all checks pass
                </div>
              ) : (
                <div style={{ fontSize: 11.5, color: "var(--warn)", marginBottom: 10 }}>
                  ⚠ Data integrity: <b>{s.data_health.issue_count} issue(s) flagged</b>
                  <ul style={{ margin: "5px 0 0", paddingLeft: 16, color: "var(--fg-dim)" }}>
                    {s.data_health.issues?.slice(0, 5).map((iss, i) => <li key={i} style={{ fontSize: 10.5 }}>{iss}</li>)}
                  </ul>
                </div>
              )
            )}

            {s && s.last_run_errors.length > 0 && (
              <div style={{ fontSize: 11, color: "var(--neg)", marginBottom: 10 }}>
                {/* Step names, not raw exception text (a BOM-prefixed BB page fragment sat beside 'all checks pass',
                    audit F4). The integrity line above judges what is STORED; this is about READING BB. Full text on hover. */}
                <span title={s.last_run_errors.join("\n").replace(/[\uFEFF\u200B]/g, "")}>
                  ⚠ Reading BB: {[...new Set(s.last_run_errors.map((e) => e.split(":")[0].replace(/[\uFEFF\u200B]/g, "").trim()))].map(feedLabel).join(", ")}
                  {" "}had a problem in its last run. Stored data is judged by the integrity line above.
                </span>
              </div>
            )}

            <div className="metric-list">
              {keys.map((k) => {
                const d = s!.datasets[k];
                // Prefer the backend's cadence-aware flag; degrade gracefully
                // (pre-deploy) to a simple recency heuristic.
                const current = d.current ?? (hoursSince(d.ingested) <= 30);
                const tone = current ? "var(--pos)" : "var(--warn)";
                return (
                  <div className="metric" key={k} style={{ padding: "8px 0", alignItems: "flex-start" }}>
                    <span style={{ display: "flex", flexDirection: "column" }}>
                      <span style={{ color: "var(--fg)", display: "flex", alignItems: "center", gap: 6 }}>
                        <span style={{ width: 7, height: 7, borderRadius: "50%", background: tone, flexShrink: 0 }} />
                        {d.label}
                      </span>
                      <span style={{ fontSize: 10.5, color: "var(--fg-mute)", marginLeft: 13 }}>{d.rows.toLocaleString("en-US")} rows</span>
                    </span>
                    <span style={{ textAlign: "right" }} suppressHydrationWarning>
                      <b className="mono" style={{ fontSize: 11.5, color: tone }}>{current ? "Current" : "Behind"}</b>
                      <span className="mono" style={{ display: "block", fontSize: 11, color: "var(--fg-dim)" }}
                        title="The newest date Bangladesh Bank has published that we hold">
                        {d.latest_data ? <>{k === "flows" ? "schedule runs to" : "data to"} {fmtDate(d.latest_data)}</> : "no data date"}
                      </span>
                      <span className="mono" style={{ display: "block", fontSize: 10.5, color: d.last_run_status === "ok" || !d.last_run ? "var(--fg-mute)" : "var(--warn)" }}
                        title="When this dataset's refresh last ran (whether or not Bangladesh Bank had anything new)">
                        {d.last_run
                          ? <>run {timeAgo(d.last_run)}{d.last_run_status && d.last_run_status !== "ok" ? ` · ${d.last_run_status}` : ""}</>
                          : "run not recorded"}
                      </span>
                      {d.ingested && (
                        <span className="mono" style={{ display: "block", fontSize: 10.5, color: "var(--fg-mute)" }}
                          title="When a new row was last stored">
                          new row {timeAgo(d.ingested)}
                        </span>
                      )}
                    </span>
                  </div>
                );
              })}
              {!s && <div style={{ color: "var(--fg-mute)", fontSize: 12, padding: "8px 0" }}>Loading…</div>}
              {unreachable && <div style={{ color: "var(--neg)", fontSize: 12, padding: "8px 0" }}>Status unavailable.</div>}
            </div>
            <p style={{ fontSize: 10, color: "var(--fg-mute)", margin: "10px 0 0", lineHeight: 1.5 }}>
              <span style={{ color: "var(--pos)" }}>● Current</span> = holds the latest data Bangladesh Bank has published
              (daily series: up to the last working day BB has reported; auctions: checked on every run).
              <span style={{ color: "var(--warn)" }}> ● Behind</span> = genuinely lagging — worth a look.
            </p>
          </div>
        </>
      )}
    </div>
  );
}
