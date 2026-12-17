import { api, exportUrl, type LiquidityForecast } from "@/lib/api";
import Unavailable from "@/components/Unavailable";
import { tracker } from "@/lib/safe";
import Link from "next/link";
import RelatedLinks from "@/components/RelatedLinks";
import SourceLink from "@/components/SourceLink";
import { fmtDate, fmtCrore, fmtNum, fmtRate, todayDhaka } from "@/lib/format";
import { Panel } from "@/components/terminal/ui";
import LiquidityLadderChart from "@/components/LiquidityLadderChart";
import DateRangeControl from "@/components/DateRangeControl";
import LadderTable from "@/components/LadderTable";
import Freshness from "@/components/Freshness";

export const revalidate = 0;   // rendered per request: never the previous visit's data (audit A1-01)

function iso(d: Date) { return d.toISOString().slice(0, 10); }
function shift(from: string, days: number) {
  const d = new Date(from + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + days); return iso(d);
}

export default async function ForecastPage({
  searchParams,
}: { searchParams: Promise<{ from?: string; to?: string; days?: string }> }) {
  const sp = await searchParams;
  const today = todayDhaka();

  // The window. `?days=` still works so old links and bookmarks keep resolving,
  // but the page is now driven by an explicit from/to that may sit in the past.
  const legacyDays = sp.days ? Math.min(400, Math.max(1, parseInt(sp.days, 10) || 28)) : null;
  const from = sp.from ?? (legacyDays ? shift(today, 1) : shift(today, 1));
  const to = sp.to ?? (legacyDays ? shift(today, legacyDays) : shift(today, 28));

  const t = tracker();
  const [forecast, cm, policy, fresh] = await Promise.all([
    t.soft<LiquidityForecast | null>("cash ladder", api.flowsLadder(from, to), null),
    t.soft("call money", api.callmoney(14), null),
    t.soft("policy corridor", api.policy(), { current: null, history: [] }),
    api.freshness(),
  ]);

  // No ladder rows (the fetch failed, or the window really holds none) must never fall through to the KPIs: an empty
  // sum is 0, and 0 would be labelled "FLUSH - downward pressure on call rates".
  if (!forecast || forecast.days.length === 0) {
    return (
      <>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, marginBottom: "var(--gap)", flexWrap: "wrap" }}>
          <Freshness updated={fresh.flows} />
          <DateRangeControl min={forecast?.flows_data_from ?? "2025-07-01"} max={forecast?.flows_data_to ?? shift(today, 180)} from={from} to={to} rolling={false} />
        </div>
        {!forecast
          ? <Unavailable what={t.failed}>
              The data service did not answer for the cash ladder, so there is no liquidity pressure reading: the
              7-day net, the tightest/flushest day and the call-rate pressure label are <b>unknown</b>, not flush and
              not zero. Reload in a moment.
            </Unavailable>
          : <Panel title="Known Liquidity Ladder" span={12}>
              <p style={{ margin: 0, fontSize: 13, color: "var(--fg-mute)" }}>
                No dated flows are recorded for {from} → {to}, so no pressure reading is given. Pick another window above.
              </p>
            </Panel>}
      </>
    );
  }
  const days = forecast.days;

  // Looking at the past is a different job from planning the next four weeks.
  // Advice like "position as a lender going in" is not merely useless pointed
  // backwards, it reads as a recommendation about a day that has already gone.
  const isHistory = to < today;
  // A day past BB's auction calendar has receipts but no known payment, and a day whose OMO is not published has the
  // roll-off but no new deal. Neither is a liquidity net, so no extreme, alert or pressure label may come from the first,
  // and the second is described as what it is: known flows before any new BB operation (audit A5-06).
  const horizon = forecast.auction_horizon ?? null;
  const usable = days.filter(d => isHistory ? d.omo_complete : horizon != null && d.date <= horizon);
  const net7days = usable.filter(d => d.date >= today).slice(0, 7);
  const net7 = net7days.reduce((s, d) => s + d.net_crore, 0);
  const active = days.filter(d =>
    d.net_crore !== 0 || d.omo_return_crore > 0 || d.omo_repay_crore > 0 ||
    d.govt_inflow_crore > 0 || d.auction_out_crore > 0);
  const biggestDrain = [...usable].sort((a, b) => a.net_crore - b.net_crore).find(d => d.net_crore < 0);
  const biggestInject = [...usable].sort((a, b) => b.net_crore - a.net_crore).find(d => d.net_crore > 0);
  const closingCum = usable.reduce((s, d) => s + d.net_crore, 0);
  const usableTo = usable.at(-1)?.date ?? null;

  // Bounds for the picker come from the data's own coverage, so they move when
  // BB publishes instead of rotting in a constant.
  const minDate = forecast.flows_data_from ?? forecast.omo_data_from ?? "2025-07-01";
  const maxDate = forecast.flows_data_to ?? shift(today, 180);
  const omoFrom = forecast.omo_data_from ?? null;
  const omoBlindDays = days.filter(d => !d.omo_known).length;
  // Days where BB's OWN operations for that date are not published. The
  // maturity leg is real, but a net without the deal leg is a roll-off figure,
  // not a liquidity net. Conflating the two is what made every historical day
  // wrong before this was separated out.
  const rollOnlyDays = days.filter(d => d.omo_known && !d.omo_complete).length;
  const dealtTo = forecast.omo_dealt_to ?? null;

  const war = cm?.daily_summary?.at(-1)?.overnight_wavg_rate ?? null;
  const cor = policy.current;
  const corridorPos = war != null && cor?.sdf != null && cor?.slf != null
    ? Math.round(((war - cor.sdf) / (cor.slf - cor.sdf)) * 100) : null;

  // Three states, not two: a week whose known net is small (or zero because nothing is known) is not 'FLUSH'. And the
  // net is KNOWN flows only (securities + OMO legs on record), so the label says so (audit A5-03/A5-04).
  const NEUTRAL_BAND_CRORE = 1000;
  const pressure = net7 <= -NEUTRAL_BAND_CRORE
    ? { label: "known flows drain, before any new BB operation", color: "var(--warn)" }
    : net7 >= NEUTRAL_BAND_CRORE
      ? { label: "known flows add, before any new BB operation", color: "var(--info)" }
      : { label: "known flows about neutral", color: "var(--fg-mute)" };

  // Auction visibility: beyond the last ingested auction event, auction
  // outflows are UNKNOWN — say so, never show them as zero.
  const windowEnd = days.at(-1)?.date ?? null;
  const auctionsBlind = windowEnd != null && (horizon == null || horizon < windowEnd);

  // ── Desk alerts: threshold-crossing signals with an explicit action, shown
  // only when they actually fire — distinct from the always-on KPIs below. ────
  const alerts: { tone: "warn" | "info"; text: string }[] = [];
  if (isHistory) {
    // Nothing to position for; describe what happened instead.
    if (biggestDrain) alerts.push({ tone: "warn", text: `Tightest day in this window: ${fmtDate(biggestDrain.date)} (${biggestDrain.weekday}) at ${fmtCrore(biggestDrain.net_crore)} net.` });
    if (biggestInject) alerts.push({ tone: "info", text: `Flushest day: ${fmtDate(biggestInject.date)} (${biggestInject.weekday}) at ${fmtCrore(biggestInject.net_crore)} net.` });
    if (usable.length) alerts.push({ tone: closingCum < 0 ? "warn" : "info", text: `Over the ${usable.length} days whose operations are published, liquidity netted ${fmtCrore(closingCum)} — ${closingCum < 0 ? "a net drain" : "a net injection"}.` });
  } else if (war != null && cor?.slf != null && war >= cor.slf - 0.5)
    alerts.push({ tone: "warn", text: `Call O/N ${fmtRate(war, 2)}% is within 50 bps of the SLF ceiling (${cor.slf}%) — the system is tight; go in as a lender.` });
  else if (war != null && cor?.sdf != null && war <= cor.sdf + 0.5)
    alerts.push({ tone: "info", text: `Call O/N ${fmtRate(war, 2)}% is near the SDF floor (${cor.sdf}%) — the system is flush; fund cheap as a borrower.` });
  if (!isHistory) {
    // What is known: how much leaves or arrives before BB acts. Whether the market ends tight depends on BB's operation that
    // day, which nobody knows, so the alert states the amount BB would have to deal and gives no lend/borrow call.
    for (const d of usable.filter(x => x.date >= today && x.net_crore <= -5000).sort((a, b) => a.net_crore - b.net_crore).slice(0, 2))
      alerts.push({ tone: "warn", text: `${fmtDate(d.date)} (${d.weekday}): known flows take out ${fmtCrore(-d.net_crore)}. BB would have to deal about that much the same day to leave liquidity level; plan your funding before knowing whether it will.` });
    if (biggestInject && biggestInject.net_crore >= 5000 && biggestInject.date >= today)
      alerts.push({ tone: "info", text: `${fmtDate(biggestInject.date)} (${biggestInject.weekday}): known flows bring in ${fmtCrore(biggestInject.net_crore)}, before any new BB operation.` });
    if (closingCum <= -10000 && usableTo)
      alerts.push({ tone: "warn", text: `From ${fmtDate(from)} to ${fmtDate(usableTo)} known flows take out ${fmtCrore(-closingCum)} in total, most of it BB operations maturing. It is a squeeze only to the extent BB does not roll them over.` });
  }

  return (
    <>
      <Unavailable what={t.failed} />
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, marginBottom: "var(--gap)", flexWrap: "wrap" }}>
        <Freshness updated={fresh.flows} />
        <DateRangeControl min={minDate} max={maxDate} from={from} to={to} rolling={false} />
      </div>

      {auctionsBlind && (
        <div style={{
          border: "1px solid var(--warn)", borderRadius: "var(--radius-sm)",
          padding: "8px 12px", marginBottom: "var(--gap)", fontSize: 12.5,
          color: "var(--warn)", background: "color-mix(in oklab, var(--warn) 10%, transparent)",
        }}>
          ⚠ AUCTION DATA INCOMPLETE — last known auction settlement is {horizon ? fmtDate(horizon) : "none on record"}.
          Days after that show NO auction outflow because no calendar is published that far, not because none is planned: BB
          auctions T-bills nearly every week. Those days are left out of the alerts and the figures below.
        </div>
      )}

      {omoBlindDays > 0 && (
        <div style={{
          border: "1px solid var(--info)", borderRadius: "var(--radius-sm)",
          padding: "8px 12px", marginBottom: "var(--gap)", fontSize: 12.5,
          color: "var(--info)", background: "color-mix(in oklab, var(--info) 10%, transparent)",
        }}>
          ⓘ NO OMO DATA for {omoBlindDays} of these {days.length} days — our OMO record starts
          {" "}{omoFrom ? fmtDate(omoFrom) : "later than this window"}. Those days show no repo,
          SDF or other operation because none is <b>recorded</b>, not because BB ran none. Their
          net figures understate movement in both directions and should not be read as a quiet
          market.
        </div>
      )}

      {rollOnlyDays > 0 && (
        <div style={{
          border: "1px solid var(--warn)", borderRadius: "var(--radius-sm)",
          padding: "8px 12px", marginBottom: "var(--gap)", fontSize: 12.5,
          color: "var(--warn)", background: "color-mix(in oklab, var(--warn) 9%, transparent)",
        }}>
          ⚠ ROLL-OFF ONLY on {rollOnlyDays} of these {days.length}{" "}days. Every OMO tranche moves
          liquidity twice — once when BB deals it, once when it matures. BB&apos;s operations are
          published only to {dealtTo ? fmtDate(dealtTo) : "an earlier date"}, so after that the
          ladder has the maturity leg but not the fresh deals. <b>Net on those days is a funding
          roll-off, not a liquidity net</b>, and it typically overstates the swing in both
          directions. {from <= today && <>Past days fill in when BB publishes. </>}A coming day cannot be filled in advance,
          because BB decides its operation in response to this ladder.
        </div>
      )}

      {alerts.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: "var(--gap)" }}>
          <div style={{ fontSize: 10.5, fontWeight: 600, textTransform: "uppercase", letterSpacing: ".12em", color: "var(--fg-dim)" }}>Desk Alerts</div>
          {alerts.map((a, i) => {
            const c = a.tone === "warn" ? "var(--warn)" : "var(--info)";
            return (
              <div key={i} style={{
                display: "flex", gap: 9, alignItems: "flex-start",
                border: `1px solid ${c}`, borderRadius: "var(--radius-sm)", padding: "8px 12px", fontSize: 12.5,
                background: `color-mix(in oklab, ${c} 9%, transparent)`,
              }}>
                <span style={{ fontWeight: 700, color: c }}>{a.tone === "warn" ? "▲" : "▼"}</span>
                <span style={{ color: "var(--fg)" }}>{a.text}</span>
              </div>
            );
          })}
        </div>
      )}

      <div className="kpi-strip" style={{ gridTemplateColumns: "repeat(4,1fr)" }}>
        <div className="kpi">
          <div className="kpi-top"><span className="kpi-label">Call O/N WAR</span></div>
          <div className="kpi-val"><span className="kpi-num">{war != null ? fmtRate(war, 2) : "—"}</span><span className="kpi-unit">%</span></div>
          <div className="kpi-sub">{corridorPos != null ? `${corridorPos}% up the ${cor?.sdf}–${cor?.slf} corridor` : "corridor n/a"}</div>
        </div>
        <div className="kpi">
          <div className="kpi-top"><span className="kpi-label">{isHistory ? "Window Closing Cumulative" : "Next 7d Known Net"}</span></div>
          <div className="kpi-val"><span className="kpi-num" style={{ color: (isHistory ? closingCum : net7) < 0 ? "var(--warn)" : "var(--info)" }}>{!isHistory && !net7days.length ? "—" : fmtNum(isHistory ? closingCum : net7, 0)}</span><span className="kpi-unit">cr</span></div>
          <div className="kpi-sub" style={isHistory ? undefined : { color: pressure.color }}>
            {isHistory ? `net over ${fmtDate(from)} → ${fmtDate(usableTo ?? to)}` : net7days.length ? pressure.label : "no auction calendar held for these days"}
          </div>
        </div>
        <div className="kpi">
          <div className="kpi-top"><span className="kpi-label">{isHistory ? "Tightest Day" : "Largest Known Drain"}</span></div>
          <div className="kpi-val"><span className="kpi-num neg">{biggestDrain ? fmtNum(biggestDrain.net_crore, 0) : "—"}</span>{biggestDrain && <span className="kpi-unit">cr</span>}</div>
          <div className="kpi-sub">{biggestDrain ? `${fmtDate(biggestDrain.date)}${isHistory ? "" : " · before any new BB operation"}` : "none in this window"}</div>
        </div>
        <div className="kpi">
          <div className="kpi-top"><span className="kpi-label">{isHistory ? "Flushest Day" : "Largest Known Inflow"}</span></div>
          <div className="kpi-val"><span className="kpi-num pos">{biggestInject ? fmtNum(biggestInject.net_crore, 0) : "—"}</span>{biggestInject && <span className="kpi-unit">cr</span>}</div>
          <div className="kpi-sub">{biggestInject ? `${fmtDate(biggestInject.date)}${isHistory ? "" : " · before any new BB operation"}` : "none in this window"}</div>
        </div>
      </div>

      <div className="grid12">
        <Panel title={isHistory ? "Known Liquidity Ladder — What Happened" : "Known Liquidity Ladder"} span={12}
          sub={`${fmtDate(from)} → ${fmtDate(to)} (BDT crore) · contracted, dated flows only · excludes future BB operations, which react to this`}>
          <LiquidityLadderChart data={days} />
        </Panel>

        <Panel title="Day-by-Day Ladder"
          sub={`only days with flows · full liquidity net to ${fmtDate(dealtTo)}, roll-off only after · click a row for the OMO split`}
          span={12} pad={false}
          right={<a href={exportUrl.ladder(from, to)} className="seg-b" style={{ textDecoration: "none" }}>Download Excel</a>}>
          <LadderTable days={active} omoDataFrom={omoFrom}
                       auctionHorizon={forecast.auction_horizon} />
        </Panel>

        <Panel title="How to Read This" span={12}>
          <div style={{ fontSize: 12.5, lineHeight: 1.7, color: "var(--fg-mute)", maxWidth: 900 }}>
            <p><b style={{ color: "var(--fg)" }}>This ladder is what the market already knows.</b> Every bar is a contracted,
            dated cash flow. <b style={{ color: "var(--fg)" }}>OMO counts twice:</b> on the day BB deals it (a new repo/AR/IBLF
            injects; a new SDF absorbs) and again at maturity, with the sign reversed (the repo is repaid — drain; the SDF is
            returned — inject). Plus G-sec coupons and maturities (inject) and auction settlements (drain).</p>
            <p><b style={{ color: "var(--warn)" }}>Why that matters:</b> counting only the maturity legs made historical days
            wrong by thousands of crore and occasionally flipped the sign — a day that looked flush was really draining. Where
            BB has not published its operations the page now says <i>roll-off only</i> rather than presenting half the picture
            as a net.</p>
            <p><b style={{ color: "var(--fg)" }}>Trading it:</b> when a <i>complete</i> net is deeply negative the system is short
            of cash and call rates are bid toward the SLF ceiling, which favours a <b>lender</b>; a flush day pushes them toward
            the SDF floor, which favours a <b>borrower</b>. A coming day is never complete: it shows what BB would have to
            offset, and BB usually offsets most of it the same day. The gap between this ladder and what BB actually does is
            where the rate moves.</p>
          </div>
        </Panel>
      </div>
      <SourceLink k={["flows", "callmoney", "policy"]} />
      <RelatedLinks items={[
        { href: "/auctions", label: "Treasury Auctions", why: "every tender: notified, bids, accepted, cut-off" },
        { href: "/omo", label: "OMO Operations", why: "the repos & SDF driving these flows" },
        { href: "/callmoney", label: "Call Money", why: "where tight/flush days hit the rate" },
        { href: "/cashflows", label: "Cash Flows", why: "coupon & maturity detail by date" },
      ]} />
    </>
  );
}
