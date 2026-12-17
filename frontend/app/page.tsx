import { api } from "@/lib/api";
import NextAuction from "@/components/NextAuction";
import { fmtDate, fmtMonth } from "@/lib/format";
import { omoLabel, pivotOmo, omoNetSeries, omoCatsFromData, buildCurve, deskOverlay, tenorSeries, fxRateSeries } from "@/lib/terminal";
import OverviewView, { type OverviewData, type OmoAuctionRow, type SecAuctionRow } from "@/components/terminal/views/OverviewView";
import type { Kpi } from "@/components/terminal/ui";
import Freshness from "@/components/Freshness";
import Unavailable from "@/components/Unavailable";
import { tracker } from "@/lib/safe";
import { tenorTitle } from "@/lib/tenor";

export const revalidate = 0;   // draws the desk's own marks, which must show the moment they are saved, from any device

function delta(series: number[]): number | null {
  return series.length >= 2 ? +(series[series.length - 1] - series[series.length - 2]).toFixed(2) : null;
}

export default async function Home() {
  // A source that did not answer is named in the <Unavailable> panel and its KPIs read "—": never 0, never a default.
  const t = tracker();
  const [curve, history, outstanding, txns, cm, fx, policy, macro, fresh, ibfx, nextAuction, provisional] = await Promise.all([
    t.soft("yield curve", api.yieldCurve(), []),
    t.soft("yield history", api.yields(6), []),
    t.soft("OMO outstanding", api.omoOutstanding(60), []),
    t.soft("OMO operations", api.omoTransactions(20), []),
    t.soft("call money", api.callmoney(45), { daily_summary: [], latest_breakdown: [], latest_date: null }),
    t.soft("FX auctions", api.fx(365), []),
    t.soft("policy corridor", api.policy(), { current: null, history: [] }),
    t.soft("reserves", api.macro(), { series: [], latest: null }),
    api.freshness(),
    t.soft("interbank FX", api.interbankFx(365), []),
    t.soft("next auction", api.nextAuction(), null),
    t.soft("desk provisional marks", api.yieldProvisional(), []),
  ]);

  const omoSeries = pivotOmo(outstanding);
  const omoCats = omoCatsFromData(outstanding);   // every product present, none dropped
  const netSeries = omoNetSeries(omoSeries);
  const cb = buildCurve(curve, history);
  const desk = deskOverlay(cb.tenors, cb.today, provisional);

  // ---- KPIs ----
  // NET of SDF absorption (the same basis as the sparkline here and the /omo page), in thousand crore. "—" when the
  // OMO outstanding call failed or returned nothing: an empty fetch must not read as "net injection 0.0k".
  const netNow = netSeries.length ? netSeries[netSeries.length - 1] : null;
  const warSeries = [...cm.daily_summary].sort((a, b) => a.trade_date.localeCompare(b.trade_date)).map((d) => d.overnight_wavg_rate).filter((v): v is number => v != null);
  const tb91 = curve.find((r) => r.tenor_label === "91D");
  const tb10y = curve.find((r) => r.tenor_label === "10Y");
  const s91 = tenorSeries(history, "91D");
  const s10y = tenorSeries(history, "10Y");
  const fxS = fxRateSeries(fx);
  const resSeries = macro.series.map((m) => m.gross_reserves_usd_bn).filter((v): v is number => v != null).slice(-24);
  const lastFx = fxS.length ? fxS[fxS.length - 1] : null;
  // Interbank spot, oldest-first for the sparkline (the API returns newest-first).
  const spotS = ibfx.filter((r) => r.segment === "SPOT" && r.war_rate != null)
    .map((r) => r.war_rate as number).reverse();
  const lastSpot = spotS.length ? spotS[spotS.length - 1] : null;
  // BB publishes remittance before reserves, so the newest month can carry remittance only: read the newest month that
  // HAS a reserve figure and name it (was '—' beside a +0.31 chip, audit A4-04).
  const resRow = [...macro.series].reverse().find((m) => m.gross_reserves_usd_bn != null) ?? null;
  const lastRes = resRow?.gross_reserves_usd_bn ?? null;

  const kpis: Kpi[] = [
    { id: "omo", label: "OMO Net Injection", value: netNow != null ? `৳${netNow.toFixed(1)}k` : "—", unit: netNow != null ? "cr" : undefined, sub: "net of SDF · latest day", dir: "up", series: netSeries.slice(-30), tone: "accent", href: "/omo" },
    { id: "war", label: "Call Money WAR", value: warSeries.length ? warSeries[warSeries.length - 1].toFixed(2) : "—", unit: "%", sub: "weighted avg rate", rate: true, delta: delta(warSeries), dir: "up", series: warSeries.slice(-30), href: "/callmoney" },
    { id: "tb91", label: "91D T-Bill", value: tb91 ? tb91.cutoff_yield_pct.toFixed(2) : "—", unit: "%", sub: tb91 ? `cut-off · ${fmtDate(tb91.auction_date)}` : "", rate: true, delta: delta(s91), dir: "up", series: s91, href: "/yields" },
    { id: "tb10y", label: "10Y T-Bond", value: tb10y ? tb10y.cutoff_yield_pct.toFixed(2) : "—", unit: "%", sub: tb10y ? `cut-off · ${fmtDate(tb10y.auction_date)}` : "", rate: true, delta: delta(s10y), dir: "up", series: s10y, href: "/yields" },
    // Prefer the INTERBANK spot rate: it prints every trading day and is where
    // the taka is actually priced. BB's FX auction rate is an occasional
    // intervention price (62 prints in two years) — a fair fallback, but it
    // should not be labelled as the market rate while a market rate exists.
    ...(spotS.length
      ? [{ id: "fx", label: "USD / BDT", value: lastSpot != null ? lastSpot.toFixed(2) : "—", sub: "interbank spot WAR", rate: true, delta: delta(spotS), dir: "down" as const, series: spotS, href: "/fxmarket" }]
      : [{ id: "fx", label: "USD / BDT", value: lastFx != null ? lastFx.toFixed(2) : "—", sub: "auction wtd-avg", rate: true, delta: delta(fxS), dir: "down" as const, series: fxS, href: "/fx" }]),
    { id: "res", label: "FX Reserve", value: lastRes != null ? lastRes.toFixed(2) : "—", unit: "B$", sub: resRow ? `gross · ${fmtMonth(resRow.month)}` : "gross · BB", delta: delta(resSeries), dir: "up", series: resSeries, href: "/macro" },
  ];

  // ---- corridor ----
  const pc = policy.current;
  const corridor = pc && pc.sdf != null && pc.repo != null && pc.slf != null
    ? { sdf: pc.sdf, repo: pc.repo, slf: pc.slf, war: warSeries.length ? warSeries[warSeries.length - 1] : null }
    : null;

  // ---- tables ----
  // a tenor BB offered and took nothing in moved no money: it is in the OMO sheet, not in a list headed by its flow
  const omoAuctions: OmoAuctionRow[] = txns.filter((t) => t.accepted_bdt_crore > 0).slice(0, 8).map((t) => ({
    date: fmtDate(t.transaction_date), inst: omoLabel(t.instrument),
    tenor: t.tenor_label, accepted: t.accepted_bdt_crore, rate: t.rate_pct, direction: t.direction,
  }));
  // /api/yields/curve carries no amounts, so the amounts come from the same auction in `history` (/api/yields). Reading
  // them off the curve left this panel permanently empty (audit A4-03, 09-Dec-2026).
  const secAuctions: SecAuctionRow[] = [...curve]
    .sort((a, b) => a.tenor_years - b.tenor_years)
    .map((c) => history.find((h) => h.tenor_label === c.tenor_label && h.auction_date === c.auction_date) ?? c)
    .filter((r) => (r.accepted_bdt_crore ?? 0) > 0)
    .map((r) => ({   // every tenor on the curve: keeping the first six dropped 5Y to 20Y from this panel
      sec: tenorTitle(r.tenor_label, r.security_type), date: fmtDate(r.auction_date),
      accepted: r.accepted_bdt_crore ?? 0,   // BB's own figure: rounded to a crore and printed with two decimals it read "129.00"
      cutoff: r.cutoff_yield_pct,
      cover: r.offered_bdt_crore && r.accepted_bdt_crore ? +(r.offered_bdt_crore / r.accepted_bdt_crore).toFixed(2) : null,
    }));

  const data: OverviewData = {
    kpis, tenors: cb.tenors, today: cb.today, weekAgo: cb.weekAgo, monthAgo: cb.monthAgo, weekAgoRef: cb.weekAgoRef, monthAgoRef: cb.monthAgoRef, desk,
    omoSeries, omoCats, corridor, omoAuctions, secAuctions,
  };
  return (
    <>
      <div style={{ marginBottom: "var(--gap)" }}><Freshness updated={fresh.omo} /></div>
      <Unavailable what={t.failed} />
      {nextAuction && <NextAuction data={nextAuction} />}
      <OverviewView d={data} />
    </>
  );
}
