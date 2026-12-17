import { api, auctionCash, auctionKnown } from "@/lib/api";
import Link from "next/link";
import { fmtDate, fmtNum, todayDhaka } from "@/lib/format";
import { Panel } from "@/components/terminal/ui";
import CashFlowChart from "@/components/CashFlowChart";
import DateRangeControl from "@/components/DateRangeControl";
import { resolveRange, inRange } from "@/lib/daterange";
import DownloadButton from "@/components/DownloadButton";
import Freshness from "@/components/Freshness";
import RelatedLinks from "@/components/RelatedLinks";
import SourceLink from "@/components/SourceLink";
import { DataWarning } from "@/components/DataWarning";
import Unavailable from "@/components/Unavailable";
import { tracker } from "@/lib/safe";

export const revalidate = 0;   // rendered per request: never the previous visit's data (audit A1-01)

export default async function CashFlowsPage({ searchParams }: { searchParams: Promise<{ from?: string; to?: string; range?: string }> }) {
  const sp = await searchParams;
  const t = tracker();
  const [flows, fresh] = await Promise.all([t.soft("cash flows", api.flows(24), []), api.freshness()]);
  // A failed fetch must not render as an empty ladder (no events = no cash moving).
  if (t.failed.length) {
    return (
      <Unavailable what="cash-flow ladder">
        The data service did not answer, so today&apos;s inflow, outflow and the upcoming settlements are <b>unknown</b>,{" "}
        not zero. Reload in a moment.
      </Unavailable>
    );
  }
  const range = resolveRange(sp, flows.map((r) => r.flow_date), 180, todayDhaka());   // forward schedule: presets run from today
  const rangeFlows = flows.filter((r) => inRange(r.flow_date, range.from, range.to));
  const today = todayDhaka();
  const todayRow = [...flows].reverse().find((r) => r.flow_date <= today) ?? flows[flows.length - 1];
  const upcoming = flows.filter((r) => r.flow_date >= today).slice(0, 30);
  // Running cumulative net borrowing. Anchored at the FIRST ROW SHOWN, never
  // carried in from rows off-screen: a running total whose starting point you
  // cannot see tells you nothing. One heavy day is survivable; six in a row is
  // the thing worth seeing, and only the cumulative shows it.
  let run = 0;
  const upcomingCum = upcoming.map((r) => (run += r.net_borrowing_bdt_mill ?? 0));
  // A net needs both sides. Past the last auction BB has published the outflow is unknown, and summing inflow alone there
  // showed '-159,164 cr, govt net repayer' for a window that ran four months beyond the calendar. Stop where BB's calendar stops.
  const knownFlows = rangeFlows.filter(auctionKnown);
  const windowCum = knownFlows.reduce((s, r) => s + (r.net_borrowing_bdt_mill ?? 0), 0);
  const knownTo = knownFlows.length ? knownFlows[knownFlows.length - 1].flow_date : null;
  const cutShort = knownFlows.length < rangeFlows.length;
  // Crore, as on every other page (1 cr = 10 mn). Was 'k mn' (thousand million): '20.0k mn' for 2,000 cr (audit A3-07).
  const cr = (mn: number | null | undefined) => fmtNum(mn == null ? null : mn / 10, 0);
  const otherIn = (r: typeof flows[number]) => (r.sukuk_inflow_bdt_mill ?? 0) + (r.buyback_inflow_bdt_mill ?? 0);
  const side = (n: number) => (n > 0 ? "govt net borrower" : n < 0 ? "govt net repayer" : "flat");

  return (
    <>
      <DataWarning dataset={["flows", "ladder-recon", "coupons", "maturities", "events-roll", "calendar"]} />
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, marginBottom: "var(--gap)", flexWrap: "wrap" }}>
        <Freshness updated={fresh.flows} />
        <DateRangeControl min={range.min} max={range.max} from={range.from} to={range.to} />
      </div>

      {/* Dated, visible record of the settlement-dating correction. Kept on the
          page rather than only in git, because anyone reading a number here
          needs to know the basis changed on 2026-08-21. */}
      <div style={{ marginBottom: "var(--gap)" }}>
      <Panel title="Data Integrity — Cash Is Dated by Settlement" span={12}>
        <div style={{ fontSize: 12.5, lineHeight: 1.75, color: "var(--fg-mute)", maxWidth: 980 }}>
          <p style={{ marginTop: 0 }}>
            <b style={{ color: "var(--fg)" }}>Every figure on this page is dated to the day the cash
            actually settles</b>, not the contractual due date. When a coupon or maturity falls on a
            Friday or Saturday — the Bangladesh weekend — or on a holiday, Bangladesh Bank pays on the
            next working day, and that is the day it appears here.
          </p>
          <p>
            <b style={{ color: "var(--warn)" }}>Corrected 21 Aug 2026.</b> Until that date this ladder
            bucketed coupons and maturities on their scheduled due date, so cash was shown up to three
            days early — including on Fridays and Saturdays, when nothing settles.
            <b style={{ color: "var(--fg)" }}> 2,148 of 6,744 coupon events (31.9%, BDT 2.0tn)</b> and
            19 of 375 maturities were affected. On 26 Jul 2026, BDT 3,632mn was received across eight
            coupons while this page showed BDT 72mn.
          </p>
          <p style={{ marginBottom: 0 }}>
            The full history was rebuilt and reconciled against the underlying coupon and maturity
            events at that correction: <b>zero mismatched days</b> across Jul 2025 – Jul 2027, totals
            tied exactly, and no cash was dated to a non-working day. <i>That is a result recorded as of
            21 Aug 2026, not recomputed when this page loads</i>; the live integrity checks are on the
            Guardian page. The contractual due date is still recorded on every event and shown in the
            day drill-down. A regression test fails if the basis is ever changed back.
          </p>
        </div>
      </Panel>
      </div>

      {todayRow && (
        <div className="kpi-strip cols4">
          <div className="kpi"><div className="kpi-top"><span className="kpi-label">Today Banks Receive</span></div><div className="kpi-val"><span className="kpi-num pos">{cr(todayRow.total_inflow_bdt_mill)}</span><span className="kpi-unit">cr</span></div><div className="kpi-sub">maturities, coupons, sukuk, buyback · {fmtDate(todayRow.flow_date)}</div></div>
          <div className="kpi"><div className="kpi-top"><span className="kpi-label">Today Banks Pay</span></div><div className="kpi-val"><span className="kpi-num neg">{cr(auctionCash(todayRow))}</span><span className="kpi-unit">cr</span></div><div className="kpi-sub">auction settlements</div></div>
          <div className="kpi"><div className="kpi-top"><span className="kpi-label">Net Govt Borrowing</span></div><div className="kpi-val"><span className="kpi-num" style={{ color: todayRow.net_borrowing_bdt_mill > 0 ? "var(--warn)" : "var(--info)" }}>{cr(todayRow.net_borrowing_bdt_mill)}</span><span className="kpi-unit">cr</span></div><div className="kpi-sub">pay − receive · {side(todayRow.net_borrowing_bdt_mill)}</div></div>
          <div className="kpi"><div className="kpi-top"><span className="kpi-label">Window Net Govt Borrowing</span></div><div className="kpi-val"><span className="kpi-num" style={{ color: windowCum > 0 ? "var(--warn)" : "var(--pos)" }}>{knownTo ? cr(windowCum) : "—"}</span>{knownTo && <span className="kpi-unit">cr</span>}</div><div className="kpi-sub">{!knownTo ? "BB has published no auction calendar for this window, so a net is unknown"
            : <>{fmtDate(range.from)} → {fmtDate(cutShort ? knownTo : range.to)} · {side(windowCum)}{cutShort ? " · stops where BB's auction calendar ends" : " over the window"}</>}</div></div>
        </div>
      )}

      <div className="grid12">
        <Panel title="Cash Flow Timeline" sub={`${fmtDate(range.from)} → ${fmtDate(range.to)} · pick any window above`} span={12}>
          <CashFlowChart data={rangeFlows} />
        </Panel>
        <Panel title="Upcoming Events" sub={`next 30 days · cumulative runs from ${upcoming[0] ? fmtDate(upcoming[0].flow_date) : "—"} · click a date to drill down`} span={12} pad={false}
          right={<DownloadButton data={rangeFlows} filename="cash_flows" />}>
          <div className="table-wrap" style={{ maxHeight: 460, overflowY: "auto" }}>
            <table className="dt">
              <thead><tr><th>Date</th><th className="r">Maturity (cr)</th><th className="r">Coupon (cr)</th><th className="r" title="Government sukuk (BGIS) principal/profit and bond buyback cash">Sukuk + Buyback (cr)</th><th className="r">Banks Receive (cr)</th><th className="r">Auction Settlement (cr)</th><th className="r" title="Auction settlement minus what banks receive: ▲ the government takes cash from the market">Net Govt Borrowing (cr)</th><th className="r">Cumulative (cr)</th><th>Status</th></tr></thead>
              <tbody>
                {upcoming.map((r, i) => {
                  const outflow = auctionCash(r);
                  const known = auctionKnown(r);
                  const isToday = r.flow_date === today;
                  return (
                    <tr key={i} style={isToday ? { background: "var(--accent-soft)" } : undefined}>
                      <td><Link href={`/drilldown?date=${r.flow_date}`} style={{ color: "var(--accent)" }}>{fmtDate(r.flow_date)}{isToday && " ◀ today"}</Link></td>
                      <td className="r mono">{cr(r.principal_inflow_bdt_mill)}</td>
                      <td className="r mono">{cr(r.coupon_inflow_bdt_mill)}</td>
                      <td className="r mono">{cr(otherIn(r))}</td>
                      <td className="r mono">{cr(r.total_inflow_bdt_mill)}</td>
                      {known ? <td className="r mono neg">{cr(outflow)}</td>
                        : <td className="r" style={{ color: "var(--info)", fontSize: 10.5 }} title="BB has not published an auction calendar this far out: unknown, not zero">not pub.</td>}
                      <td className="r mono">{!known ? "—" : r.net_borrowing_bdt_mill === 0 ? cr(0)
                        : <span className={r.net_borrowing_bdt_mill > 0 ? "neg" : "pos"}>{r.net_borrowing_bdt_mill > 0 ? "▲" : "▼"} {cr(Math.abs(r.net_borrowing_bdt_mill))}</span>}</td>
                      <td className="r mono" style={{ fontWeight: 600, color: upcomingCum[i] > 0 ? "var(--warn)" : "var(--pos)" }}>{known ? cr(upcomingCum[i]) : "—"}</td>
                      <td>{!known ? <span style={{ color: "var(--info)" }} title="Coupons and redemptions are fixed; BB has not published auctions for this day, so no net is shown">receipts only</span>
                        : r.data_complete ? "✓" : <span style={{ color: "var(--warn)" }} title="An auction on this day still carries the offered (planned) amount, or an event is missing data">provisional</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
      <SourceLink k="flows" />
      <RelatedLinks items={[
        { href: "/auctions", label: "Treasury Auctions", why: "the tenders behind the outflow column" },
        { href: "/schedule", label: "Schedule by Product", why: "the same flows split T-Bond / T-Bill / FRTB, monthly" },
        { href: "/forecast", label: "Liquidity Forecast", why: "these flows netted into daily liquidity" },
        { href: "/securities", label: "Securities", why: "the bonds paying these coupons" },
        { href: "/omo", label: "OMO Operations", why: "the other side of daily liquidity" },
      ]} />
    </>
  );
}
