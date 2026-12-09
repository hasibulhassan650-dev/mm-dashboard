import { api } from "@/lib/api";
import RelatedLinks from "@/components/RelatedLinks";
import SourceLink from "@/components/SourceLink";
import DateRangeControl from "@/components/DateRangeControl";
import { resolveRange, inRange } from "@/lib/daterange";
import { fmtMonth } from "@/lib/format";
import { Panel } from "@/components/terminal/ui";
import ReservesChart from "@/components/ReservesChart";
import RemittanceChart from "@/components/RemittanceChart";
import DownloadButton from "@/components/DownloadButton";
import InfoTip from "@/components/InfoTip";

export const revalidate = 0;   // rendered per request: never the previous visit's data (audit A1-01)

export default async function MacroPage({ searchParams }: { searchParams: Promise<{ from?: string; to?: string }> }) {
  const sp = await searchParams;
  const macro = await api.macro();
  const range = resolveRange(sp, macro.series.map((r) => r.month + "-15"), 1095);
  const rows = macro.series.filter((r) => inRange(r.month + "-15", range.from, range.to));
  const latest = macro.latest;
  // Reserves are published after remittance: the newest month may have none yet, so reserves come from the newest month
  // that has them, labelled with that month (audit A4-04: the KPI read '—' for Nov while Oct was stored).
  const resRow = [...macro.series].reverse().find((m) => m.gross_reserves_usd_bn != null) ?? null;
  const prev = macro.series.length >= 2 ? macro.series[macro.series.length - 2] : null;
  const remDelta = latest?.remittance_usd_mn != null && prev?.remittance_usd_mn != null ? latest.remittance_usd_mn - prev.remittance_usd_mn : null;
  const remDeltaPct = remDelta != null && prev?.remittance_usd_mn ? (remDelta / prev.remittance_usd_mn) * 100 : null;

  return (
    <>
      <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: "var(--gap)" }}>
        <DateRangeControl min={range.min} max={range.max} from={range.from} to={range.to} />
      </div>
      <div className="kpi-strip" style={{ gridTemplateColumns: "repeat(4,1fr)" }}>
        <div className="kpi"><div className="kpi-top"><span className="kpi-label">Gross Reserves<InfoTip term="Gross reserves" /></span></div><div className="kpi-val"><span className="kpi-num" style={{ color: "var(--info)" }}>{resRow?.gross_reserves_usd_bn?.toFixed(2) ?? "—"}</span><span className="kpi-unit">B$</span></div><div className="kpi-sub">{resRow ? fmtMonth(resRow.month) : ""}</div></div>
        <div className="kpi"><div className="kpi-top"><span className="kpi-label">Net (BPM6)<InfoTip term="Net reserves (BPM6)" /></span></div><div className="kpi-val"><span className="kpi-num" style={{ color: "var(--accent)" }}>{resRow?.net_reserves_bpm6_usd_bn?.toFixed(2) ?? "—"}</span><span className="kpi-unit">B$</span></div><div className="kpi-sub">IMF basis{resRow ? ` · ${fmtMonth(resRow.month)}` : ""}</div></div>
        <div className="kpi"><div className="kpi-top"><span className="kpi-label">Remittance<InfoTip term="Remittance" /></span></div><div className="kpi-val"><span className="kpi-num" style={{ color: "var(--s-violet)" }}>{latest?.remittance_usd_mn?.toLocaleString() ?? "—"}</span><span className="kpi-unit">M$</span></div><div className="kpi-sub">{latest ? fmtMonth(latest.month) : ""}</div></div>
        <div className="kpi"><div className="kpi-top"><span className="kpi-label">Remittance MoM</span></div><div className="kpi-val"><span className={"kpi-num " + (remDeltaPct != null ? (remDeltaPct >= 0 ? "pos" : "neg") : "")}>{remDeltaPct != null ? `${remDeltaPct >= 0 ? "+" : ""}${remDeltaPct.toFixed(1)}` : "—"}</span><span className="kpi-unit">%</span></div><div className="kpi-sub">vs {prev ? fmtMonth(prev.month) : "—"}</div></div>
      </div>

      <div className="grid12">
        <Panel title="FX Reserves" sub="gross & net (BPM6) · USD bn" span={6}><ReservesChart data={rows} /></Panel>
        <Panel title="Wage-Earner Remittance" sub="monthly inflow · USD mn" span={6}><RemittanceChart data={rows} /></Panel>
        <Panel title="Monthly History" sub={`${rows.length} months`} span={12} pad={false}
          right={<DownloadButton data={rows} filename="reserves_remittances" />}>
          <div className="table-wrap" style={{ maxHeight: 420, overflowY: "auto" }}>
            <table className="dt">
              <thead><tr><th>Month</th><th className="r">Gross ($bn)</th><th className="r">Net BPM6 ($bn)</th><th className="r">Remittance ($mn)</th></tr></thead>
              <tbody>
                {[...rows].reverse().map((r, i) => (
                  <tr key={i}>
                    <td>{fmtMonth(r.month)}</td>
                    <td className="r mono" style={{ color: "var(--info)" }}>{r.gross_reserves_usd_bn?.toFixed(2) ?? "—"}</td>
                    <td className="r mono" style={{ color: "var(--accent)" }}>{r.net_reserves_bpm6_usd_bn?.toFixed(2) ?? "—"}</td>
                    <td className="r mono" style={{ color: "var(--s-violet)" }}>{r.remittance_usd_mn?.toLocaleString() ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
      <SourceLink k={["reserves", "remittance"]} />
      <RelatedLinks items={[
        { href: "/fx", label: "FX Auctions", why: "interventions that spend these reserves" },
        { href: "/monetary", label: "Monetary", why: "the policy & money-supply backdrop" },
        { href: "/callmoney", label: "Call Money", why: "domestic liquidity conditions" },
      ]} />
    </>
  );
}
