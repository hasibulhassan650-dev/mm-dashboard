import { tenorTitle } from "@/lib/tenor";
import { api } from "@/lib/api";
import ExploreTool, { type SeriesDef } from "@/components/ExploreTool";
import Link from "next/link";
import RelatedLinks from "@/components/RelatedLinks";
import Freshness from "@/components/Freshness";
import type { MacroRow } from "@/lib/api";
import { todayDhaka } from "@/lib/format";
import Unavailable from "@/components/Unavailable";
import { tracker } from "@/lib/safe";

export const revalidate = 0;   // rendered per request: never the previous visit's data (audit A1-01)

export default async function ExplorePage() {
  const t = tracker();
  const [omoOut, cm, yh, fx, macro, rr, flows, fresh, ibfx, fxrates, repo] = await Promise.all([
    t.soft("OMO outstanding", api.omoOutstanding(365), []),
    // 5 years: the call-money series was backfilled from 2021, so the
    // correlation grid is no longer limited to the ~5 months it once held.
    t.soft("call money", api.callmoney(1825), { daily_summary: [], latest_breakdown: [], latest_date: null }),
    t.soft("auction yields", api.yields(36), []),
    t.soft("FX auctions", api.fx(1095), []),
    t.soft("reserves & remittance", api.macro(), { series: [], latest: null }),
    t.soft("reference rates", api.refrate(730), []),
    t.soft("cash flows", api.flows(24), []),
    api.freshness(),
    t.soft("interbank FX", api.interbankFx(1095), []),
    t.soft("FX rates", api.fxRates(1095), []),
    t.soft("interbank repo", api.interbankRepo(1095), []),
  ]);
  const today = todayDhaka();

  // build a date->value map, dropping nulls/NaN
  const mk = (entries: [string | null | undefined, number | null | undefined][]): Record<string, number> => {
    const o: Record<string, number> = {};
    for (const [d, v] of entries) {
      if (d && v != null && Number.isFinite(v)) o[d.slice(0, 10)] = v as number;
    }
    return o;
  };

  // OMO net liquidity outstanding = injection − absorption, per day
  const omoAgg: Record<string, { inj: number; abs: number }> = {};
  for (const r of omoOut) {
    const d = r.date.slice(0, 10);
    (omoAgg[d] ??= { inj: 0, abs: 0 });
    if ((r.direction || "").toUpperCase() === "ABSORPTION") omoAgg[d].abs += r.outstanding_bdt_crore || 0;
    else omoAgg[d].inj += r.outstanding_bdt_crore || 0;
  }
  const omoNet: Record<string, number> = {};
  for (const [d, v] of Object.entries(omoAgg)) omoNet[d] = v.inj - v.abs;

  const yTenor = (t: string) => mk(yh.filter((r) => r.tenor_label === t).map((r) => [r.auction_date, r.cutoff_yield_pct]));

  // Every tenor that appears in the auction history gets a series - built from the data, never from a
  // list. A fixed list dropped the 14-day bill (and would drop any tenor BB introduces). The older keys
  // are kept for the tenors that had them so a saved selection still resolves.
  const LEGACY_KEY: Record<string, string> = { "91D": "y91", "182D": "y182", "364D": "y364", "2Y": "y2y", "5Y": "y5y",
    "10Y": "y10y", "15Y": "y15y", "20Y": "y20y", "3Y_FRTB": "yfrtb" };
  const yieldSeries = [...new Map(yh.map((r) => [r.tenor_label, r])).values()]
    .sort((a, b) => (a.tenor_years ?? 0) - (b.tenor_years ?? 0))
    .map((r) => ({ key: LEGACY_KEY[r.tenor_label] ?? `y_${r.tenor_label}`, label: tenorTitle(r.tenor_label, r.security_type), group: "G-Sec Yields",
                   unit: "%", points: yTenor(r.tenor_label) }));

  // Curve spreads. Tenors auction on different days, so a spread only exists if
  // both legs are carried forward from their own last print — taking only dates
  // where both auctioned on the SAME day would leave almost nothing, since
  // bonds print monthly and bills weekly.
  const spread = (a: Record<string, number>, b: Record<string, number>): Record<string, number> => {
    const dates = [...new Set([...Object.keys(a), ...Object.keys(b)])].sort();
    const out: Record<string, number> = {};
    let la: number | null = null, lb: number | null = null;
    for (const d of dates) {
      if (a[d] != null) la = a[d];
      if (b[d] != null) lb = b[d];
      if (la != null && lb != null) out[d] = +(la - lb).toFixed(4);
    }
    return out;
  };

  // Auction demand. Cover = bids received / amount accepted, aggregated across
  // every tenor auctioning that day. NOT the guide's offered/announced ratio —
  // announced amount is not stored — so it measures cover on what BB took.
  const coverOf = (isBill: boolean): Record<string, number> => {
    const agg: Record<string, { off: number; acc: number }> = {};
    for (const r of yh) {
      if ((r.security_type === "T_BILL") !== isBill) continue;
      const off = r.offered_bdt_crore, acc = r.accepted_bdt_crore;
      if (off == null || acc == null || acc <= 0) continue;
      const d = r.auction_date.slice(0, 10);
      (agg[d] ??= { off: 0, acc: 0 });
      agg[d].off += off; agg[d].acc += acc;
    }
    const out: Record<string, number> = {};
    for (const [d, v] of Object.entries(agg)) if (v.acc > 0) out[d] = +(v.off / v.acc).toFixed(4);
    return out;
  };

  // Issuance actually taken that day, across all G-sec tenors.
  const issuance = (isBill: boolean): Record<string, number> => {
    const agg: Record<string, number> = {};
    for (const r of yh) {
      if ((r.security_type === "T_BILL") !== isBill) continue;
      if (r.accepted_bdt_crore == null) continue;
      const d = r.auction_date.slice(0, 10);
      agg[d] = (agg[d] ?? 0) + r.accepted_bdt_crore;
    }
    return agg;
  };

  // Realised G-sec cash returning to the market. Restricted to dates already
  // past: beyond today these rows are projections, and correlating against a
  // projection measures the projection, not the market.
  const pastFlow = (k: "coupon_inflow_bdt_mill" | "principal_inflow_bdt_mill") =>
    mk(flows.filter((f) => f.flow_date <= today).map((f) => [f.flow_date, f[k]]));
  const rrOn = (type: string) => mk(rr.filter((r) => r.rate_type === type && r.product === "Overnight").map((r) => [r.trade_date, r.rate_pct]));
  const macroPts = (k: keyof MacroRow) => mk(macro.series.map((m) => [m.month + "-15", m[k] as number]));

  const variables: SeriesDef[] = [
    { key: "omo_net", label: "OMO Net Liquidity", group: "Liquidity", unit: "cr", points: omoNet },
    { key: "net_borrow", label: "Net Borrowing", group: "Liquidity", unit: "mn", points: mk(flows.filter((f) => f.flow_date <= today).map((f) => [f.flow_date, f.net_borrowing_bdt_mill])) },
    { key: "call_war", label: "Call O/N WAR", group: "Rates", unit: "%", points: mk(cm.daily_summary.map((r) => [r.trade_date, r.overnight_wavg_rate])) },
    { key: "call_vol", label: "Call Volume", group: "Rates", unit: "cr", points: mk(cm.daily_summary.map((r) => [r.trade_date, r.total_volume_crore])) },
    { key: "dommr", label: "DOMMR O/N", group: "Rates", unit: "%", points: rrOn("DOMMR") },
    { key: "bofr", label: "BOFR O/N", group: "Rates", unit: "%", points: rrOn("BOFR") },
    // ── G-sec: every auctioned tenor, not a sample of four ──────────────
    ...yieldSeries,

    // ── G-sec curve shape ───────────────────────────────────────────────
    { key: "s_2s10s", label: "2s10s (10Y−2Y)", group: "G-Sec Curve", unit: "pp", points: spread(yTenor("10Y"), yTenor("2Y")) },
    { key: "s_91_10y", label: "91D→10Y slope", group: "G-Sec Curve", unit: "pp", points: spread(yTenor("10Y"), yTenor("91D")) },
    { key: "s_bill", label: "Bill slope (364D−91D)", group: "G-Sec Curve", unit: "pp", points: spread(yTenor("364D"), yTenor("91D")) },
    { key: "s_long", label: "Long end (20Y−10Y)", group: "G-Sec Curve", unit: "pp", points: spread(yTenor("20Y"), yTenor("10Y")) },

    // ── G-sec auction demand & supply ───────────────────────────────────
    { key: "cover_bill", label: "Bill cover ratio", group: "G-Sec Auction", unit: "x", points: coverOf(true) },
    { key: "cover_bond", label: "Bond cover ratio", group: "G-Sec Auction", unit: "x", points: coverOf(false) },
    { key: "iss_bill", label: "Bill issuance", group: "G-Sec Auction", unit: "cr", points: issuance(true) },
    { key: "iss_bond", label: "Bond issuance", group: "G-Sec Auction", unit: "cr", points: issuance(false) },

    // ── G-sec cash returning to the market ──────────────────────────────
    { key: "cf_coupon", label: "Coupon inflow", group: "G-Sec Cashflows", unit: "mn", points: pastFlow("coupon_inflow_bdt_mill") },
    { key: "cf_principal", label: "Maturity inflow", group: "G-Sec Cashflows", unit: "mn", points: pastFlow("principal_inflow_bdt_mill") },
    { key: "fx", label: "USD / BDT", group: "FX & Macro", unit: "৳", points: mk(fx.map((r) => [r.auction_date, r.weighted_avg_rate])) },
    { key: "fx_spot_war", label: "USD/BDT interbank spot", group: "FX & Macro", unit: "৳",
      points: mk(ibfx.filter((r) => r.segment === "SPOT").map((r) => [r.trade_date, r.war_rate])) },
    { key: "fx_spot_vol", label: "Spot turnover", group: "FX & Macro", unit: "$m",
      points: mk(ibfx.filter((r) => r.segment === "SPOT").map((r) => [r.trade_date, r.volume_usd_mn])) },
    { key: "fx_swap_vol", label: "Swap turnover", group: "FX & Macro", unit: "$m",
      points: mk(ibfx.filter((r) => r.segment === "SWAP").map((r) => [r.trade_date, r.volume_usd_mn])) },
    { key: "fx_eur", label: "EUR / BDT mid", group: "FX & Macro", unit: "৳",
      points: mk(fxrates.filter((r) => r.currency === "EUR").map((r) => [r.rate_date, r.mid_rate])) },
    { key: "repo_war", label: "Interbank repo WAR", group: "Money Market", unit: "%",
      points: mk(repo.map((r) => [r.trade_date, r.war_pct])) },
    { key: "repo_vol", label: "Repo turnover", group: "Money Market", unit: "cr",
      points: mk(repo.map((r) => [r.trade_date, r.amount_crore])) },
    { key: "reserves", label: "FX Reserves", group: "FX & Macro", unit: "$bn", points: macroPts("gross_reserves_usd_bn") },
    { key: "remit", label: "Remittance", group: "FX & Macro", unit: "$mn", points: macroPts("remittance_usd_mn") },
  ].filter((v) => Object.keys(v.points).length > 1);

  const allDates = variables.flatMap((v) => Object.keys(v.points)).sort();
  const min = allDates[0] ?? "2024-01-01";
  const max = allDates[allDates.length - 1] ?? today;

  return (
    <>
      <div style={{ marginBottom: "var(--gap)" }}><Freshness updated={fresh.callmoney} /></div>
      <p style={{ margin: "0 0 var(--gap)", fontSize: 12.5, color: "var(--fg-mute)" }}>
        Explore shows correlations, not forecasts. For how next-auction yields are actually forecast, see{" "}
        <Link href="/research#method" style={{ color: "var(--accent)" }}>How the Yield Curve Is Forecast</Link>.
      </p>
      {/* a source that did not answer has NO series in the picker: unknown, not "no data" */}
      <Unavailable what={t.failed}>
        These sources did not answer, so their series are <b>missing from the picker</b> and from every correlation below.
        Reload in a moment.
      </Unavailable>
      <ExploreTool variables={variables} min={min} max={max} />
      <RelatedLinks items={[
        { href: "/omo", label: "OMO Operations", why: "the liquidity side" },
        { href: "/callmoney", label: "Call Money", why: "the rate side" },
        { href: "/yields", label: "Yields", why: "the term structure" },
      ]} />
    </>
  );
}
