"use client";
import * as React from "react";
import { useStatus } from "@/lib/statusStore";
import { parseTs, datesIn, fmtDate, fmtDateTime } from "@/lib/format";

/**
 * Two honest warnings about the data, both driven by /api/meta/status.
 *
 * StaleDataBanner — shown on EVERY page when the refresh has stopped. In
 * Sep-2026 the pipeline was dead for five days while the site stayed up: the
 * only hint was a small "5d ago" in the status pill, and every figure on every
 * page still looked current. A dead pipeline is not a footnote.
 *
 * DataWarning — marks the specific numbers a failing check covers, so a flagged
 * dataset is visible on the page you actually trade from, not just on Overview.
 */

// useStatus comes from the one shared poll (lib/statusStore.ts): every banner here used to run its own 120 s loop.

function daysAgo(iso: string | null | undefined): string {
  if (!iso) return "unknown";
  const h = (Date.now() - parseTs(iso).getTime()) / 3.6e6;
  if (h < 48) return `${Math.round(h)} hours`;
  return `${Math.round(h / 24)} days`;
}

/**
 * The status call itself failed (api.status() sets `unreachable`). Every other banner below reads that same payload,
 * so without this one a dead data service looked like "no warnings": the one situation where every figure on the
 * page may be missing or zero showed nothing at all.
 */
export function UnreachableBanner() {
  const s = useStatus();
  if (!s?.unreachable) return null;
  return (
    <div role="alert" style={{
      background: "color-mix(in oklab, var(--neg) 18%, var(--panel))",
      border: "2px solid var(--neg)", borderRadius: "var(--radius)",
      padding: "11px 14px", marginBottom: "var(--gap)",
    }}>
      <div style={{ color: "var(--neg)", fontWeight: 700, fontSize: 13 }}>
        ⚠ Data service unreachable — figures may be missing or zero
      </div>
      <div style={{ color: "var(--fg-dim)", fontSize: 11.5, marginTop: 3, lineHeight: 1.6 }}>
        The status check did not get an answer, so none of the freshness or integrity warnings can be shown either.
        A blank or zero figure on this page is <b>unknown</b>, not a real reading. Reload in a moment.
      </div>
    </div>
  );
}

export function StaleDataBanner() {
  const s = useStatus();
  // `pipeline_alive === false` only — never `!pipeline_alive`, or an older API
  // build that omits the field would show a false alarm on every page.
  if (!s || s.pipeline_alive !== false) return null;
  const when = s.last_run ? fmtDateTime(s.last_run) : "unknown";
  return (
    <div role="alert" style={{
      background: "color-mix(in oklab, var(--neg) 16%, var(--panel))",
      border: "1px solid var(--neg)", borderRadius: "var(--radius)",
      padding: "11px 14px", marginBottom: "var(--gap)",
      display: "flex", gap: 10, alignItems: "flex-start", flexWrap: "wrap",
    }}>
      <span style={{ color: "var(--neg)", fontWeight: 700, fontSize: 15, lineHeight: 1.2 }}>⚠</span>
      <div style={{ minWidth: 220, flex: 1 }}>
        <div style={{ color: "var(--neg)", fontWeight: 600, fontSize: 13 }}>
          The data refresh has not run for {daysAgo(s.last_run)} — do not trade these numbers as current.
        </div>
        <div style={{ color: "var(--fg-dim)", fontSize: 11.5, marginTop: 3 }}>
          Every figure on this page is as of <b className="mono">{when}</b>. The site being online does not
          mean Bangladesh Bank data is current. {s.health_stale && "The integrity verdict below is from that same run, so it describes stale data too."}
        </div>
      </div>
    </div>
  );
}

/**
 * Bangladesh Bank's own website is down.
 *
 * From 22-Oct-2026 BB served a maintenance page in place of its pages and every
 * BB-fed series stopped. For days that read, here and in the alerts, as a fault
 * in OUR fetch - sending the desk to debug the wrong system. It is neither BB
 * being late nor our code failing: it is a frozen feed with a clear owner and a
 * clear action (wait, and know the numbers are not current). This banner says
 * exactly that, and it is the first thing shown because it changes how every
 * other number on the page should be read.
 */
export function BBOutageBanner() {
  const s = useStatus();
  const o = s?.bb_outage;
  if (!o) return null;
  const half = o.state === "partial";
  return (
    <div role="alert" style={{
      background: "color-mix(in oklab, var(--warn) 14%, var(--panel))",
      border: "1px solid var(--warn)", borderRadius: "var(--radius)",
      padding: "10px 14px", marginBottom: "var(--gap)",
    }}>
      <div style={{ color: "var(--warn)", fontWeight: 700, fontSize: 13 }}>
        ⚠ Bangladesh Bank&apos;s website is {half ? "partly " : ""}under maintenance —
        the figures below are frozen at their last published values
      </div>
      <div style={{ color: "var(--fg-dim)", fontSize: 11.5, marginTop: 3, lineHeight: 1.6 }}>
        Nothing is wrong with this dashboard and nothing will refresh until BB is back;
        it re-checks every refresh and will catch up on its own.
        {o.probed_utc && <> Last checked <b className="mono">{fmtDateTime(o.probed_utc)}</b>.</>}
        {" "}Treat OMO, auction results, call money, reference rates and FX as not current.
      </div>
    </div>
  );
}

/**
 * A feed that has been dead long enough that "Bangladesh Bank is late" no
 * longer explains it.
 *
 * OMO data stopped on 29-Sep-2026 and the desk found out eleven days later, by
 * hand. The check fired the whole time — it even called the gap "implausible" —
 * but it was filed as "waiting on BB", which is deliberately quiet, and the one
 * finding that mattered read exactly like the ones that did not. Escalations
 * are therefore the loudest thing on the site and the only one that says, in
 * words, which numbers not to trust.
 */
export function EscalationBanner() {
  const s = useStatus();
  // The escalation list is a verdict RECORDED by the last refresh run, up to an hour old. The per-dataset `current`
  // flag beside it is computed live from the data. When the data has since been repaired, the recorded line is stale
  // ("repo: nothing newer than 9-Nov" was still on screen after 10/11/12/15-Nov were stored), so a freshness line
  // whose dataset is live-current is dropped. Anything else stays: only a live-current dataset can contradict it.
  const staleLine = (m: string) => {
    const key = /^freshness:\s*([a-z_]+):/i.exec(m)?.[1];
    return !!key && s?.datasets?.[key]?.current === true;
  };
  const items = (s?.escalations ?? []).filter((m) => !staleLine(m));
  if (!items.length) return null;
  const clean = (m: string) =>
    datesIn(m.replace(/^freshness:\s*/, "").replace(/ESCALATED\s*—\s*/, ""));
  return (
    <div role="alert" style={{
      background: "color-mix(in oklab, var(--neg) 18%, var(--panel))",
      border: "2px solid var(--neg)", borderRadius: "var(--radius)",
      padding: "11px 14px", marginBottom: "var(--gap)",
    }}>
      <div style={{ color: "var(--neg)", fontWeight: 700, fontSize: 13,
                    display: "flex", gap: 8, alignItems: "baseline" }}>
        <span style={{ fontSize: 15, lineHeight: 1 }}>⚠</span>
        <span>
          {items.length === 1 ? "A dataset is past its tolerance"
                              : `${items.length} datasets are past their tolerance`}
          {" "}— these are not up to date, whatever the page shows
        </span>
      </div>
      <ul style={{ margin: "5px 0 0", paddingLeft: 26, color: "var(--fg-dim)", fontSize: 11.5 }}>
        {items.slice(0, 4).map((m, i) => <li key={i}>{clean(m)}</li>)}
      </ul>
    </div>
  );
}

/**
 * Bangladesh Bank changed the shape of a page.
 *
 * Its own colour because it is its own meaning: not our data being wrong, not
 * BB being late. Columns are mapped by header text rather than position, so a
 * reworded header or an inserted column does not corrupt a figure — but the
 * layout moved, and nobody should discover that months later in a diff.
 */
export function SourceChangeNotice() {
  const s = useStatus();
  const all = s?.notices ?? [];
  if (!all.length) return null;
  // Only a `source` notice means Bangladesh Bank changed a page. Ledger notices (omo-ledger) and BB-side holes already
  // recorded with evidence (bgiib) are a different meaning, and filing them under 'changed a page' made the banner lie.
  const items = all.filter((n) => n.table === "source");
  const onRecord = all.filter((n) => n.table !== "source");
  const src = (m: string) => m.replace(/^source:\s*/, "").split(":")[0];
  // A readable line, not the raw record: the step id becomes a dataset name, a press-release id and URLs are dropped
  // (they stay in the hover text), and the text is cut at a word, never mid-word (was a hard 60-character slice that
  // printed 'pr14381', 'omo-coverage', '...no OMO operati', audit A3-08).
  const LABEL: Record<string, string> = { bgiib: "BGIIB", "omo-coverage": "OMO", "omo-ledger": "OMO ledger",
    "calendar-list": "Holiday calendar", "news-source": "News feed", "news-watch": "News watch", "pc-silent": "Desk PC",
    "auction-notice": "Auction notice", doctor: "Automatic repair", sukuk: "Sukuk", fxrates: "Exchange rates", fxmarket: "Interbank FX" };
  const label = (m: string) => { const head = m.split(":")[0].trim(); return LABEL[head] ?? head; };
  const readable = (m: string) => {
    const rest = m.split(":").slice(1);
    let body = rest.join(":").replace(/^\s*pr\d+:\s*/, "").replace(/\(?https?:\/\/\S+\)?/g, "").replace(/\s+/g, " ").trim();
    body = body.split(/(?<=\.)\s/)[0];
    if (body.length > 220) body = body.slice(0, body.lastIndexOf(" ", 220)) + "…";
    body = body.replace(/^[a-z]+(_[a-z]+)+(?=:)/, (id) => id.replace(/_/g, " "));   // a feed's id: "dailystar_banking"
    return datesIn(`${label(m)}: ${body}`);
  };
  const onRecordBanner = onRecord.length > 0 && (
    // One line naming the subjects, opened for the detail: in full it filled the first screen of every page on a phone,
    // above the figures, and the rest was behind a hover that a phone does not have.
    <details style={{
      background: "var(--panel)", border: "1px solid var(--border)",
      borderRadius: "var(--radius-sm)", padding: "7px 12px", marginBottom: "var(--gap)",
      fontSize: 11.5, color: "var(--fg-dim)",
    }}>
      <summary style={{ cursor: "pointer" }}>
        <b style={{ fontWeight: 600 }}>On record, not a defect:</b>{" "}
        {[...new Set(onRecord.map((n) => label(n.message)))].join(" · ")}
        <span style={{ color: "var(--fg-mute)" }}> (known gaps; open for the detail)</span>
      </summary>
      <ul style={{ margin: "6px 0 2px", paddingLeft: 18, lineHeight: 1.6 }}>
        {onRecord.map((n, i) => (
          <li key={i} title={n.message}>
            {readable(n.message)}
            {n.age_days != null && n.age_days > 0 &&
              <span style={{ color: "var(--fg-mute)" }}> ({n.age_days}d)</span>}
          </li>
        ))}
      </ul>
    </details>
  );
  if (!items.length) return <>{onRecordBanner}</>;
  return (
    <>
    {onRecordBanner}
    <div style={{
      background: "color-mix(in oklab, var(--accent) 8%, var(--panel))",
      border: "1px solid color-mix(in oklab, var(--accent) 34%, transparent)",
      borderRadius: "var(--radius-sm)", padding: "7px 12px", marginBottom: "var(--gap)",
      fontSize: 11.5, color: "var(--fg-dim)", display: "flex", gap: 8, flexWrap: "wrap",
      alignItems: "baseline",
    }}>
      <span style={{ color: "var(--accent)", fontWeight: 600 }}>Bangladesh Bank changed a page:</span>
      <span>
        {items.map((n, i) => (
          <span key={i} title={n.message}>
            {i > 0 && " · "}
            {src(n.message)}
            {n.age_days != null && n.age_days > 0 &&
              <span style={{ color: "var(--fg-mute)" }}> ({n.age_days}d)</span>}
          </span>
        ))}
      </span>
      <span style={{ color: "var(--fg-mute)" }}>
        — columns are read by header, so the figures still line up.
      </span>
    </div>
    </>
  );
}

/** Dataset key as used by validate.py's by_table (yields, omo, callmoney, …). */
export function DataWarning({ dataset }: { dataset: string | string[] }) {
  const s = useStatus();
  const keys = Array.isArray(dataset) ? dataset : [dataset];
  const health = s?.data_health;
  if (!health || health.ok) return null;
  const issues = (health.issues ?? []).filter((i) => keys.some((k) => i.startsWith(k + ":")));
  if (!issues.length) return null;
  return (
    <div style={{
      background: "color-mix(in oklab, var(--warn) 12%, var(--panel))",
      border: "1px solid color-mix(in oklab, var(--warn) 55%, transparent)",
      borderRadius: "var(--radius-sm)", padding: "8px 11px", marginBottom: "var(--gap)",
      fontSize: 11.5, color: "var(--fg-dim)",
    }}>
      <b style={{ color: "var(--warn)" }}>⚠ {issues.length} integrity issue(s) affect this page</b>
      {s?.health_as_of && (
        <span style={{ color: "var(--fg-mute)" }}>
          {" "}· checked {fmtDate(s.health_as_of)}
        </span>
      )}
      <ul style={{ margin: "4px 0 0", paddingLeft: 16 }}>
        {issues.slice(0, 4).map((i, n) => <li key={n} style={{ fontSize: 10.5 }}>{datesIn(i)}</li>)}
      </ul>
    </div>
  );
}

/**
 * Things Bangladesh Bank has not published yet.
 *
 * Deliberately NOT red and deliberately not silent. These are not faults in
 * our data and nobody can act on them, so failing the build on them (which is
 * what used to happen, ~28 red runs a day) only taught everyone to ignore red.
 * But they have consequences worth seeing — a missing auction calendar means
 * the cash-flow ladder carries no outflow for those auctions — so they are
 * shown with the age that separates "BB is late" from "BB has stopped".
 */
export function WaitingNotice() {
  const s = useStatus();
  const items = s?.waiting ?? [];
  if (!items.length) return null;
  const label = (m: string) => {
    const m2 = m.replace(/^freshness:\s*/, "").split(":")[0];
    return ({ auctions_forward: "auction calendar", repo: "interbank repo",
              fxmarket: "interbank FX", fxrates: "exchange rates",
              callmoney: "call money", refrate: "reference rates",
              omo: "OMO operations", yields: "auction results",
              secondary: "secondary market", calendar: "next year's holiday list",
              "fx-news": "dollar sales the press reported", sukuk: "sukuk results", bgiib: "Islamic bond results",
              "bb-outage": "BB's website" } as Record<string, string>)[m2] ?? m2;
  };
  // One entry per thing waited for: three press reports of dollar sales printed as "fx-news · fx-news · fx-news".
  const groups = new Map<string, { n: number; age: number; messages: string[] }>();
  for (const w of items) {
    const k = label(w.message);
    const g = groups.get(k) ?? { n: 0, age: 0, messages: [] };
    groups.set(k, { n: g.n + 1, age: Math.max(g.age, w.age_days ?? 0), messages: [...g.messages, w.message] });
  }
  return (
    <div style={{
      background: "color-mix(in oklab, var(--info) 8%, var(--panel))",
      border: "1px solid color-mix(in oklab, var(--info) 32%, transparent)",
      borderRadius: "var(--radius-sm)", padding: "7px 12px", marginBottom: "var(--gap)",
      fontSize: 11.5, color: "var(--fg-dim)", display: "flex", gap: 8, flexWrap: "wrap",
      alignItems: "baseline",
    }}>
      <span style={{ color: "var(--info)", fontWeight: 600 }}>Waiting on Bangladesh Bank:</span>
      <span>
        {[...groups].map(([name, g], i) => (
          <span key={name} title={g.messages.join("\n")}>
            {i > 0 && " · "}
            {name}{g.n > 1 && ` ×${g.n}`}
            {g.age > 0 && <span style={{ color: "var(--fg-mute)" }}> ({g.age}d)</span>}
          </span>
        ))}
      </span>
      <span style={{ color: "var(--fg-mute)" }}>— not published yet, so this data is missing rather than zero.</span>
    </div>
  );
}
