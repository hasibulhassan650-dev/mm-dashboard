import { api, type YieldRow } from "@/lib/api";
import RelatedLinks from "@/components/RelatedLinks";
import SourceLink from "@/components/SourceLink";
import { buildCurve, deskOverlay } from "@/lib/terminal";
import { bidToCover } from "@/lib/analytics";
import { fmtDate, fmtNum } from "@/lib/format";
import { Panel } from "@/components/terminal/ui";
import YieldsView from "@/components/terminal/views/YieldsView";
import AuctionExplorer from "@/components/terminal/AuctionExplorer";
import YieldCurveChartFull from "@/components/YieldCurveChartFull";
import YieldTrendChart from "@/components/YieldTrendChart";
import CurveSlopeChart from "@/components/CurveSlopeChart";
import BidCoverChart from "@/components/BidCoverChart";
import DownloadButton from "@/components/DownloadButton";
import Freshness from "@/components/Freshness";
import DateRangeControl from "@/components/DateRangeControl";
import { resolveRange, inRange } from "@/lib/daterange";
import InfoTip from "@/components/InfoTip";
import { DataWarning } from "@/components/DataWarning";
import Unavailable from "@/components/Unavailable";
import { tracker } from "@/lib/safe";
import { tenorLabel, typeLabel } from "@/lib/tenor";

export const revalidate = 0;   // draws the desk's own marks, which must show the moment they are saved, from any device

export default async function YieldsPage({ searchParams }: { searchParams: Promise<{ from?: string; to?: string }> }) {
  const sp = await searchParams;
  // A source that did not answer is named in the <Unavailable> panel; its panels are empty because UNKNOWN, not because
  // BB published nothing. Without the curve itself there is nothing honest to draw, so the page stops there.
  const t = tracker();
  const [primary, secondary, history, slopeAll, fresh, range, provisional, dormant, histAll] = await Promise.all([
    t.soft("yield curve", api.yieldCurve(), []),
    t.soft("secondary-market yields", api.yieldSecondary(), []),
    t.soft("12-month yield history", api.yields(12), []),
    t.soft("curve slope", api.yieldSlope(120), []),
    api.freshness(),
    t.soft("auction date range", api.yieldDateRange(), { min: null, max: null, count: 0 }),
    t.soft("desk provisional marks", api.yieldProvisional(), []),
    t.soft("dormant tenors", api.yieldDormant(), []),
    t.soft("yield history", api.yields(120), []),
  ]);
  if (t.failed.includes("yield curve")) {
    return (
      <Unavailable what={t.failed}>
        The data service did not answer for the yield curve, so no yield figure is shown rather than a blank curve
        that could be read as &quot;no auctions&quot;. Reload in a moment.
      </Unavailable>
    );
  }

  // The window the user chose for the history charts (slope, bid-to-cover, trend). The curve itself is a
  // snapshot of today and the week/month comparison needs the last year, so those keep their own data.
  const win = resolveRange(sp, histAll.map((r) => r.auction_date), 365);
  const shown = histAll.filter((r) => inRange(r.auction_date, win.from, win.to));
  const slope = slopeAll.filter((r) => inRange(r.date, win.from, win.to));
  const cb = buildCurve(primary, history);
  const desk = deskOverlay(cb.tenors, cb.today, provisional);

  const tbills = primary.filter((r) => r.security_type === "T_BILL");
  const tbonds = primary.filter((r) => r.security_type !== "T_BILL");
  // The end of the curve is the yield OF the shortest / longest tenor - the number and the caption must
  // be the same tenor (this used to show the highest yield under the longest tenor's name).
  const kpi = (label: string, row: YieldRow | undefined, color: string) => {
    if (!row) return null;
    const v = row.cutoff_yield_pct;
    return (
      <div className="kpi" key={label}>
        <div className="kpi-top"><span className="kpi-label">{label}</span></div>
        <div className="kpi-val"><span className="kpi-num" style={{ color }}>{v.toFixed(2)}</span><span className="kpi-unit">%</span></div>
        <div className="kpi-sub">{tenorLabel(row.tenor_label)}</div>
      </div>
    );
  };
  const ends = (rows: YieldRow[]) => {
    const s = rows.slice().sort((a, b) => (a.tenor_years ?? 0) - (b.tenor_years ?? 0));
    return { short: s[0], long: s[s.length - 1] };
  };
  const bill = ends(tbills), bond = ends(tbonds);

  return (
    <>
      <DataWarning dataset={["yields", "auctions"]} />
      <Unavailable what={t.failed} />
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, marginBottom: "var(--gap)", flexWrap: "wrap" }}>
        <Freshness updated={fresh.yields} />
        <DateRangeControl min={win.min} max={win.max} from={win.from} to={win.to} />
      </div>

      <div className="kpi-strip" style={{ gridTemplateColumns: "repeat(4,1fr)" }}>
        {kpi("T-Bill short end", bill.short, "var(--accent)")}
        {kpi("T-Bill long end", bill.long, "var(--accent)")}
        {kpi("T-Bond short end", bond.short, "var(--info)")}
        {kpi("T-Bond long end", bond.long, "var(--info)")}
      </div>

      {dormant.length > 0 && (
        <div style={{ margin: "var(--gap) 0", fontSize: 12, color: "var(--fg-mute)" }}>
          Not auctioning now, so not on the curve:{" "}
          {dormant.map((r) => `${tenorLabel(r.tenor_label)} (last ${fmtDate(r.auction_date)}, ${r.cutoff_yield_pct.toFixed(2)}%)`).join(" · ")}.
          They return automatically if BB auctions them again.
        </div>
      )}

      <div className="grid12">
        <YieldsView d={{ tenors: cb.tenors, today: cb.today, weekAgo: cb.weekAgo, monthAgo: cb.monthAgo, weekAgoRef: cb.weekAgoRef, monthAgoRef: cb.monthAgoRef, desk }} />
      </div>

      <div className="grid12" style={{ marginTop: "var(--gap)" }}>
        <AuctionExplorer bounds={range} />
      </div>

      <div className="grid12" style={{ marginTop: "var(--gap)" }}>
        <Panel title="Yield Curve — Primary & Secondary" sub="BB auctions (cut-off) vs GSOM secondary MTM" span={12}>
          <YieldCurveChartFull primary={primary} secondary={secondary} />
        </Panel>

        <Panel title="Curve Slope — Term Spreads" sub={`2s10s & 10Y−91D (bps) · below 0 = inverted · ${fmtDate(win.from)} to ${fmtDate(win.to)}`} span={6}>
          <CurveSlopeChart data={slope} />
        </Panel>
        <Panel title="Bid-to-Cover by Tenor" sub={`amount bid ÷ accepted · auctions ${fmtDate(win.from)} to ${fmtDate(win.to)}`} span={6}>
          <BidCoverChart rows={shown} />
        </Panel>

        <Panel title="Yield Trend — Auction History" sub={`${shown.length} cut-off observations across ${new Set(shown.map((r) => r.tenor_label)).size} tenors · ${fmtDate(win.from)} to ${fmtDate(win.to)}`} span={12}>
          <YieldTrendChart data={shown} />
        </Panel>

        <Panel title="Secondary Market (GSOM MTM)" sub={`${secondary.length} securities`} span={6} pad={false}>
          <div className="table-wrap" style={{ maxHeight: 340, overflowY: "auto" }}>
            <table className="dt">
              <thead><tr><th>Type</th><th>Security</th><th className="r">Rem (yr)</th><th className="r">Yield</th><th className="r">O/S (mn)</th></tr></thead>
              <tbody>
                {secondary.map((r, i) => (
                  <tr key={i}>
                    <td><span className="pill-inst">{typeLabel(r.security_type)}</span></td>
                    <td style={{ maxWidth: 150, overflow: "hidden", textOverflow: "ellipsis" }}>{r.security_name_norm ?? r.isin}</td>
                    <td className="r mono">{r.remaining_years.toFixed(2)}</td>
                    <td className="r mono">{r.market_yield_pct.toFixed(4)}%</td>
                    <td className="r mono">{fmtNum(r.outstanding_bdt_mill, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
        <Panel title="Primary Market (BB Treasury)" sub="latest per tenor" span={6} pad={false}>
          <div className="table-wrap" style={{ maxHeight: 340, overflowY: "auto" }}>
            <table className="dt">
              <thead><tr><th>Type</th><th>Tenor</th><th className="r">Yield</th><th className="r" title="Bids received at the auction. The amount BB notified (offered) is on the Auctions page.">Bids</th><th className="r">Accepted</th></tr></thead>
              <tbody>
                {primary.map((r, i) => (
                  <tr key={i}>
                    <td><span className="pill-inst">{typeLabel(r.security_type)}</span></td>
                    <td className="mono">{tenorLabel(r.tenor_label)}</td>
                    <td className="r mono">{r.cutoff_yield_pct.toFixed(4)}%</td>
                    <td className="r mono">{fmtNum(r.offered_bdt_crore, 2)}</td>
                    <td className="r mono">{fmtNum(r.accepted_bdt_crore, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel title="Full Auction History" sub="last 12 months" span={12} pad={false}
          right={<DownloadButton data={history} filename="yields_auction_history" />}>
          <div className="table-wrap" style={{ maxHeight: 420, overflowY: "auto" }}>
            <table className="dt">
              <thead><tr><th>Auction Date</th><th>Type</th><th>Tenor</th><th className="r">Yield</th><th className="r" title="Bids received at the auction. The amount BB notified (offered) is on the Auctions page.">Bids (cr)</th><th className="r">Accepted (cr)</th><th className="r">B/C</th></tr></thead>
              <tbody>
                {history.map((r, i) => {
                  const bc = bidToCover(r);
                  return (
                    <tr key={i}>
                      <td>{fmtDate(r.auction_date)}</td>
                      <td><span className="pill-inst">{typeLabel(r.security_type)}</span></td>
                      <td className="mono">{tenorLabel(r.tenor_label)}</td>
                      <td className="r mono">{r.cutoff_yield_pct.toFixed(4)}%</td>
                      <td className="r mono">{fmtNum(r.offered_bdt_crore, 2)}</td>
                      <td className="r mono">{fmtNum(r.accepted_bdt_crore, 2)}</td>
                      <td className="r mono"><span className={bc == null ? "" : bc < 1.1 ? "neg" : "pos"}>{bc == null ? "—" : `${bc.toFixed(2)}×`}</span></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>

      <p style={{ fontSize: 11, color: "var(--fg-mute)", marginTop: 14, display: "flex", gap: 4, flexWrap: "wrap" }}>
        <InfoTip term="GSOM" /> <InfoTip term="MTM" /> <InfoTip term="Bid-to-cover" /> <InfoTip term="Yield-curve slope (2s10s)" />
      </p>
      <SourceLink k={["yields", "secondary"]} />
      <RelatedLinks items={[
        { href: "/auctions", label: "Treasury Auctions", why: "the tenders behind these cut-offs: notified, bids, accepted" },
        { href: "/schedule", label: "Redemption Schedule", why: "how much of each product is redeemed, by month" },
        { href: "/securities", label: "Securities", why: "the ISINs behind each point" },
        { href: "/callmoney", label: "Call Money", why: "the short end of the curve" },
        { href: "/refrate", label: "Reference Rates", why: "money-market benchmarks" },
      ]} />
    </>
  );
}
