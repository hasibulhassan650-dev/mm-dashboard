import { api } from "@/lib/api";
import { callMoneyCombo } from "@/lib/terminal";
import { fmtDate, fmtPct, fmtNum, fmtTime } from "@/lib/format";
import { Panel } from "@/components/terminal/ui";
import { ComboChart } from "@/components/terminal/charts";
import CallMoneyChart from "@/components/CallMoneyChart";
import DateRangeControl from "@/components/DateRangeControl";
import { resolveRange, inRange } from "@/lib/daterange";
import DownloadButton from "@/components/DownloadButton";
import Freshness from "@/components/Freshness";
import InfoTip from "@/components/InfoTip";
import RelatedLinks from "@/components/RelatedLinks";
import SourceLink from "@/components/SourceLink";
import { DataWarning } from "@/components/DataWarning";
import Unavailable from "@/components/Unavailable";
import { tracker } from "@/lib/safe";

export const revalidate = 0;   // rendered per request: never the previous visit's data (audit A1-01)

export default async function CallMoneyPage({ searchParams }: { searchParams: Promise<{ from?: string; to?: string }> }) {
  const sp = await searchParams;
  const t = tracker();
  const [data, fresh, corridor] = await Promise.all([
    api.callmoney(3650),   // throws on failure -> the route's error boundary, never an empty table
    api.freshness(),
    t.soft("policy corridor", api.policy(), { current: null, history: [] }),
  ]);
  const summaryAll = [...data.daily_summary].sort((a, b) => a.trade_date.localeCompare(b.trade_date));
  const range = resolveRange(sp, summaryAll.map((r) => r.trade_date), 90);
  const summary = summaryAll.filter((r) => inRange(r.trade_date, range.from, range.to));
  const latest = data.latest_breakdown;
  const cur = corridor.current;
  const combo = callMoneyCombo({ ...data, daily_summary: summary });

  const lastRow = summaryAll.at(-1), prevRow = summaryAll.at(-2);
  const rateNow = lastRow?.overnight_wavg_rate ?? null;
  const rateDelta = rateNow != null && prevRow?.overnight_wavg_rate != null ? rateNow - prevRow.overnight_wavg_rate : null;
  const products = [...new Set(latest.map((r) => r.product))].sort();

  return (
    <>
      <DataWarning dataset={["callmoney", "cross-source"]} />
      <Unavailable what={t.failed} />
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, marginBottom: "var(--gap)", flexWrap: "wrap" }}>
        <Freshness updated={fresh.callmoney} />
        <DateRangeControl min={range.min} max={range.max} from={range.from} to={range.to} />
      </div>

      <div className="kpi-strip cols4">
        <div className="kpi">
          <div className="kpi-top"><span className="kpi-label">Overnight WAR</span>{rateDelta != null && <span className={"delta " + (rateDelta <= 0 ? "pos" : "neg")}><svg viewBox="0 0 12 12" width="9" height="9" style={{ transform: rateDelta >= 0 ? "none" : "rotate(180deg)" }}><path d="M6 2 L10 8 L2 8 Z" fill="currentColor" /></svg>{Math.abs(rateDelta).toFixed(2)}</span>}</div>
          <div className="kpi-val"><span className="kpi-num">{rateNow != null ? rateNow.toFixed(2) : "—"}</span><span className="kpi-unit">%</span></div>
          <div className="kpi-sub">{data.latest_is_provisional ? <span style={{ color: "var(--warn)" }} title="BB's table runs until the day closes. The figure becomes final when a read on a later day has brought the same table again.">provisional{data.latest_read_utc ? `, read ${fmtTime(data.latest_read_utc)}` : ""}</span> : "weighted avg rate"}{data.latest_date ? ` · ${fmtDate(data.latest_date)}` : ""}</div>
        </div>
        <div className="kpi">
          <div className="kpi-top"><span className="kpi-label">O/N High / Low</span></div>
          <div className="kpi-val"><span className="kpi-num">{lastRow?.overnight_high != null && lastRow?.overnight_low != null ? `${lastRow.overnight_high.toFixed(2)}/${lastRow.overnight_low.toFixed(2)}` : "—"}</span><span className="kpi-unit">%</span></div>
          <div className="kpi-sub">{lastRow?.overnight_high != null && lastRow?.overnight_low != null ? `spread ${(lastRow.overnight_high - lastRow.overnight_low).toFixed(2)}pp` : "intraday range"}</div>
        </div>
        <div className="kpi">
          <div className="kpi-top"><span className="kpi-label">O/N Volume</span></div>
          <div className="kpi-val"><span className="kpi-cur">৳</span><span className="kpi-num">{lastRow?.overnight_volume_crore != null ? Math.round(lastRow.overnight_volume_crore).toLocaleString("en-US") : "—"}</span><span className="kpi-unit">cr</span></div>
          <div className="kpi-sub">{lastRow?.overnight_deals ?? "—"} deals</div>
        </div>
        <div className="kpi">
          <div className="kpi-top"><span className="kpi-label">Total Volume</span></div>
          <div className="kpi-val"><span className="kpi-cur">৳</span><span className="kpi-num">{lastRow?.total_volume_crore != null ? Math.round(lastRow.total_volume_crore).toLocaleString("en-US") : "—"}</span><span className="kpi-unit">cr</span></div>
          <div className="kpi-sub">{lastRow?.total_deals ?? "—"} deals · all tenors</div>
        </div>
      </div>

      {cur && (
        corridor.verified
          ? <div style={{ fontSize: 11.5, color: "var(--pos)", margin: "0 2px 8px" }}>
              ✓ Policy corridor — auto-fetched from Bangladesh Bank (bb.org.bd){cur.last_checked ? ` · last checked ${fmtDate(cur.last_checked)}` : ""} · {cur.effective_date ? `in force since ${fmtDate(cur.effective_date)}` : `first seen ${fmtDate(cur.first_seen)}; its circular is not on record`}
            </div>
          : <div style={{ fontSize: 11.5, color: "var(--warn)", margin: "0 2px 8px" }}>
              ⚠ Policy corridor — illustrative / pending verification against BB MPC circulars (assumed eff. {fmtDate(cur.effective_date)}).
            </div>
      )}
      {cur && (
        <div className="kpi-strip cols4">
          <div className="kpi"><div className="kpi-top"><span className="kpi-label">SLF — Ceiling<InfoTip term="SLF" /></span></div><div className="kpi-val"><span className="kpi-num neg">{fmtPct(cur.slf)}</span></div><div className="kpi-sub">standing lending</div></div>
          <div className="kpi"><div className="kpi-top"><span className="kpi-label">Repo — Policy</span></div><div className="kpi-val"><span className="kpi-num" style={{ color: "var(--accent)" }}>{fmtPct(cur.repo)}</span></div><div className="kpi-sub">policy anchor</div></div>
          <div className="kpi"><div className="kpi-top"><span className="kpi-label">SDF — Floor<InfoTip term="SDF" /></span></div><div className="kpi-val"><span className="kpi-num" style={{ color: "var(--info)" }}>{fmtPct(cur.sdf)}</span></div><div className="kpi-sub">standing deposit</div></div>
          <div className="kpi"><div className="kpi-top"><span className="kpi-label">Bank Rate</span></div><div className="kpi-val"><span className="kpi-num">{fmtPct(cur.bank_rate)}</span></div><div className="kpi-sub">BB homepage</div></div>
        </div>
      )}

      <div className="grid12">
        <Panel title="Overnight Call Rate vs Policy Corridor" sub="weighted-average rate inside the SDF–SLF band" span={12}>
          <CallMoneyChart data={summary} corridor={cur ? { repo: cur.repo, sdf: cur.sdf, slf: cur.slf } : undefined} />
        </Panel>
        <Panel title="Rate & Volume" sub="WAR (line) · turnover (bars)" span={12}>
          <ComboChart data={combo} height={300} />
        </Panel>

        {latest.length > 0 && products.map((product) => {
          const rows = latest.filter((r) => r.product === product).sort((a, b) => (a.maturity_days ?? 0) - (b.maturity_days ?? 0));
          const vol = rows.reduce((s, r) => s + (r.amount_crore ?? 0), 0);
          return (
            <Panel key={product} title={product} sub={`${Math.round(vol).toLocaleString("en-US")} cr · latest day`} span={4} pad={false}>
              <div className="table-wrap">
                <table className="dt">
                  <thead><tr><th>Tenor</th><th className="r">Avg</th><th className="r">High</th><th className="r">Low</th><th className="r">Vol</th></tr></thead>
                  <tbody>
                    {rows.map((r, i) => (
                      <tr key={i}>
                        <td className="mono">{r.maturity_days != null ? `${r.maturity_days}D` : "—"}</td>
                        <td className="r mono">{r.average_rate_pct?.toFixed(2) ?? "—"}</td>
                        <td className="r mono neg">{r.highest_rate_pct?.toFixed(2) ?? "—"}</td>
                        <td className="r mono pos">{r.lowest_rate_pct?.toFixed(2) ?? "—"}</td>
                        <td className="r mono">{fmtNum(r.amount_crore, 2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
          );
        })}

        <Panel title="Daily Summary" sub={`${summary.length} days`} span={12} pad={false}
          right={<DownloadButton data={summary} filename="callmoney_daily" />}>
          <div className="table-wrap" style={{ maxHeight: 420, overflowY: "auto" }}>
            <table className="dt">
              <thead><tr><th>Date</th><th className="r">O/N WAR</th><th className="r">High</th><th className="r">Low</th><th className="r">O/N Vol (cr)</th><th className="r">O/N Deals</th><th className="r">Total Vol (cr)</th><th className="r">Total Deals</th></tr></thead>
              <tbody>
                {[...summary].reverse().map((r, i) => (
                  <tr key={i}>
                    <td>{fmtDate(r.trade_date)}</td>
                    <td className="r mono">{fmtPct(r.overnight_wavg_rate)}</td>
                    <td className="r mono neg">{fmtPct(r.overnight_high)}</td>
                    <td className="r mono pos">{fmtPct(r.overnight_low)}</td>
                    <td className="r mono">{fmtNum(r.overnight_volume_crore, 2)}</td>
                    <td className="r mono">{r.overnight_deals ?? "—"}</td>
                    <td className="r mono">{fmtNum(r.total_volume_crore, 2)}</td>
                    <td className="r mono">{r.total_deals ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
      <SourceLink k={["callmoney", "policy"]} />
      <RelatedLinks items={[
        { href: "/omo", label: "OMO Operations", why: "the corridor tools that anchor this rate" },
        { href: "/forecast", label: "Liquidity Forecast", why: "why tight/flush days move the rate" },
        { href: "/refrate", label: "Reference Rates", why: "SOFR-style benchmark rates" },
      ]} />
    </>
  );
}
