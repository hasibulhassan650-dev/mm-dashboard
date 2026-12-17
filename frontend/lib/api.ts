// Live API host (Vercel free tier). Hardcoded on purpose: the old Railway
// host died with the trial, and a stale NEXT_PUBLIC_API_URL in the Vercel
// dashboard was overriding the fallback and blanking the site. Ignore the
// env var; change this constant if the API ever moves again.
const BASE = "https://mm-dashboard-vac3.vercel.app";

/** The same host, for server-side route handlers (the desk write path). One
 *  constant, for the reason in the comment above: an env var for this is how
 *  the site went blank once already. */
export const API_BASE = BASE;

/** Every read goes to the API: nothing is served from Next's data cache. With `revalidate: 300` the cache was
 *  stale-while-revalidate, so the FIRST view after a quiet spell showed the PREVIOUS visit's data (hours or days old)
 *  under a fresh 'Updated' stamp, and one page could mix old and new panels (audit A1-01, 09-Dec-2026). The API answers
 *  in 0.25-0.7 s from sin1, and a stale figure on a desk is worse than a slower page. `fresh` is kept for the call sites
 *  that state they need it (desk marks), and documents why; it no longer changes anything. */
async function get<T>(path: string, params?: Record<string, string | number>, fresh = false): Promise<T> {
  void fresh;
  const url = new URL(BASE + path);
  if (params) Object.entries(params).forEach(([k, v]) => url.searchParams.set(k, String(v)));
  const res = await fetch(url.toString(), { cache: "no-store" });
  if (!res.ok) throw new Error(`API ${path} → ${res.status}`);
  return res.json();
}

/** Download URLs for the server-built, formatted workbooks. Plain links: the
 *  file is produced by the API with openpyxl (bold frozen headers, number
 *  formats, autofilter, a cover sheet) rather than assembled in the browser. */
export const exportUrl = {
  auctionSheet: (p: { from?: string; to?: string }) =>
    `${BASE}/api/securities/auction-sheet/export?date_from=${p.from ?? ""}&date_to=${p.to ?? ""}`,
  auctions: (p: { months?: number; from?: string; to?: string }) =>
    p.from || p.to
      ? `${BASE}/api/securities/auctions/export?date_from=${p.from ?? ""}&date_to=${p.to ?? ""}`
      : `${BASE}/api/securities/auctions/export?months=${p.months ?? 6}`,
  schedule: (years: number) => `${BASE}/api/flows/by-product/export?years=${years}`,
  ladder:   (from: string, to: string) =>
    `${BASE}/api/flows/forecast/export?date_from=${from}&date_to=${to}`,
  /** The desk's OMO daily sheet. No dates = the latest day BB published. */
  omoDailySheet: (p: { from?: string; to?: string } = {}) =>
    p.from || p.to
      ? `${BASE}/api/omo/daily-sheet/export?date_from=${p.from ?? ""}&date_to=${p.to ?? ""}`
      : `${BASE}/api/omo/daily-sheet/export`,
  omoLadder: (p: { days?: number; from?: string; to?: string }) =>
    p.from || p.to
      ? `${BASE}/api/omo/maturity-ladder/export?date_from=${p.from ?? ""}&date_to=${p.to ?? ""}`
      : `${BASE}/api/omo/maturity-ladder/export?days=${p.days ?? 90}`,
};

export const api = {
  omoOutstanding:  (days = 90) => get<OmoOutstandingRow[]>("/api/omo/outstanding", { days }),
  omoTransactions: (days = 60) => get<OmoTxnRow[]>("/api/omo/transactions", { days }),
  news: async (days = 120, redundant = false, minor = false): Promise<NewsFeed | null> => {
    try {
      return await get<NewsFeed>("/api/news", { days, redundant: String(redundant), minor: String(minor) });
    } catch { return null; }
  },
  /** Liquidity insights (regime, weekly drivers, next working days), computed from BB's own data. null when the API has not deployed it. */
  insights: async (): Promise<Insights | null> => {
    try { return await get<Insights>("/api/insights"); } catch { return null; }
  },
  omoInjection: (window_days = 30) => get<OmoInjection>("/api/omo/injection", { window_days }),
  yieldCurve:      () => get<YieldRow[]>("/api/yields/curve"),
  yieldDormant:    () => get<YieldRow[]>("/api/yields/curve/dormant"),
  yieldProvisional: () => get<ProvisionalYield[]>("/api/yields/curve/provisional", undefined, true),
  yieldSecondary:  () => get<SecondaryYieldRow[]>("/api/yields/secondary"),
  yields:          (months = 12) => get<YieldRow[]>("/api/yields", { months }),
  // Explicit date window (YYYY-MM-DD) — supports the full 2007→present range.
  yieldsRange:     (from: string, to: string, tenor?: string) =>
                     get<YieldRow[]>("/api/yields", tenor ? { date_from: from, date_to: to, tenor } : { date_from: from, date_to: to }),
  // Getters below THROW on failure (see lib/safe.ts): a swallowed error became a legitimate-looking empty/zero.
  yieldDateRange:  (): Promise<{ min: string | null; max: string | null; count: number }> => get("/api/yields/range"),
  yieldSlope:      (months = 24) => get<CurveSlopeRow[]>("/api/yields/slope", { months }),
  securities:      () => get<Security[]>("/api/securities"),
  flows:           (months = 6) => get<FlowRow[]>("/api/flows", { months }),
  callmoney:       (days = 90)  => get<CallMoneyResult>("/api/callmoney", { days }),
  fx:              (days = 365) => get<FxAuctionRow[]>("/api/fx", { days }),
  fxNewsCheck:     () => get<FxNewsCheck>("/api/fx/news-check"),
  refrate:         (days = 90)  => get<RefRateRow[]>("/api/refrate", { days }),
  interbankFx:     (days = 365) => get<InterbankFxRow[]>("/api/fxmarket", { days }),
  fxRates:         (days = 365) => get<FxRateRow[]>("/api/fxmarket/rates", { days }),
  interbankRepo:   (days = 365) => get<InterbankRepoRow[]>("/api/repo", { days }),
  // null on failure: an empty ledger would read as "0 open defects, every check passes".
  guardian:        async (): Promise<GuardianLedger | null> => {
    try { return await get<GuardianLedger>("/api/meta/guardian"); }
    catch { return null; }
  },
  // Throws on failure: the empty shape said "BB has not published a calendar", which is a claim about BB, not about us.
  nextAuction:     () => get<NextAuctionResult>("/api/securities/next-auction"),
  drilldown:       (date: string, cumFrom?: string) =>
    get<DrilldownResult>(`/api/flows/drilldown`, cumFrom ? { date, cum_from: cumFrom } : { date }, true),   // carries the desk's provisional buybacks
  // Forward schedule split by product. New endpoints — degrade to an empty
  // payload until the API project redeploys, same as flowsForecast below.
  // `schedule` must NOT be made to look empty-but-fine on failure in the UI:
  // the page checks months.length and says the API is behind.
  schedule:        async (years = 2): Promise<ScheduleByProduct> => {
    try { return await get<ScheduleByProduct>("/api/flows/by-product", { years }); }
    catch { return EMPTY_SCHEDULE; }
  },
  scheduleDetail:  async (years = 2): Promise<ScheduleDetail> => {
    try { return await get<ScheduleDetail>("/api/flows/by-product/detail", { years }); }
    catch { return { from: "", to: "", years, unit: "crore", count: 0, rows: [] }; }
  },
  flowsForecast:   (days = 28) => get<LiquidityForecast>("/api/flows/forecast", { days }),
  /** Every auction in the desk's T-Bill / T-Bond spreadsheet layout. */
  auctionSheet:    async (p: { from?: string; to?: string; limit?: number; offset?: number } = {}): Promise<AuctionSheet> => {
    const q: Record<string, string | number> = {};
    if (p.from) q.date_from = p.from;
    if (p.to) q.date_to = p.to;
    if (p.limit) { q.limit = p.limit; q.offset = p.offset ?? 0; }
    try { return await get<AuctionSheet>("/api/securities/auction-sheet", q); }
    catch {
      return { from: "", to: "", unit: "BDT crore", as_of: "", count: 0, with_isin: 0,
               with_sale_value: 0, reissue_count: 0, isins_auctioned_more_than_once: [],
               rows: [] };
    }
  },
  /** Every treasury auction in the window, with results where BB published
   *  them, plus per-product and monthly roll-ups. Defaults forward to the end
   *  of BB's calendar so PLANNED auctions are included. */
  auctionBook:     async (p: { months?: number; from?: string; to?: string } = {}):
    Promise<AuctionBook> => {
    const q: Record<string, string | number> = p.from || p.to
      ? { date_from: p.from ?? "", date_to: p.to ?? "" }
      : { months: p.months ?? 6 };
    try { return await get<AuctionBook>("/api/securities/auctions", q); }
    catch {
      return { as_of: "", from: "", to: "", unit: "BDT crore",
               products: ["T_BOND", "T_BILL", "FRTB", "OTHER"],
               calendar_published_to: null, count: 0, auctions: [], by_product: {},
               months: [],
               totals: { auctions: 0, notified_crore: 0, accepted_crore: 0,
                         planned: 0, confirmed: 0 } };
    }
  },
  /** The ladder over an explicit window, which MAY be in the past. */
  flowsLadder:     (from: string, to: string) => get<LiquidityForecast>("/api/flows/forecast", { date_from: from, date_to: to }),
  omoMaturityLadder: async (p: { days?: number; from?: string; to?: string } = {}):
    Promise<OmoMaturityLadder> => {
    const q: Record<string, string | number> = p.from || p.to
      ? { date_from: p.from ?? "", date_to: p.to ?? "" }
      : { days: p.days ?? 90 };
    try { return await get<OmoMaturityLadder>("/api/omo/maturity-ladder", q); }
    catch {
      return { as_of: "", from: "", to: "", unit: "BDT crore", days: [], instruments: [],
               instrument_totals: {}, new_instrument_totals: {},
               total_inflow_crore: 0, total_outflow_crore: 0,
               total_new_inflow_crore: 0, total_new_outflow_crore: 0,
               total_roll_net_crore: 0, total_net_crore: 0 };
    }
  },
  // Non-critical: must never break a page. Returns all-nulls if the endpoint is unavailable.
  freshness:       async (): Promise<Freshness> => {
    try { return await get<Freshness>("/api/meta/freshness"); }
    catch { return EMPTY_FRESHNESS; }
  },
  // On failure returns `unreachable: true` (never an all-clear shape): the banner in AppShell reads it.
  status:          async (): Promise<MetaStatus> => {
    try { return await get<MetaStatus>("/api/meta/status"); }
    catch { return { datasets: {}, last_run: null, last_run_errors: [], cadence: "", unreachable: true }; }
  },
  // New endpoint — degrade to empty corridor until the backend is deployed.
  policy:          () => get<PolicyCorridor>("/api/policy"),
  macro:           () => get<MacroSeries>("/api/macro/reserves"),
  // Pre-computed in GitHub Actions, never in the API. Degrades to an empty run
  // until the weekly workflow has populated the tables.
  forecast:        async (): Promise<ForecastPayload> => {
    try { return await get<ForecastPayload>("/api/forecast"); }
    catch { return { run_date: null, forecasts: [], metrics: [], track_record: [] }; }
  },
  forecastPredictions: async (tenor: string): Promise<BacktestPredictionRow[]> => {
    try { return await get<BacktestPredictionRow[]>(`/api/forecast/predictions?tenor=${encodeURIComponent(tenor)}`); }
    catch { return []; }
  },
  // Live trust scoreboard (published forecasts vs actual prints). Empty until the API is deployed with the route.
  forecastScoreboard: async (): Promise<Scoreboard> => {
    try { return await get<Scoreboard>("/api/forecast/scoreboard"); }
    catch { return { min_scored: null, tenors: [], as_of: null }; }
  },
  forecastDiagnostics: async (): Promise<DiagnosticRow[]> => {
    try { return await get<DiagnosticRow[]>("/api/forecast/diagnostics"); }
    catch { return []; }
  },
  exports:         () => get<ExportCatalog>("/api/exports"),
  islamic:         (weeks = 26) => get<IslamicWindow>(`/api/islamic?weeks=${weeks}`),
  deskMarks:       (days = 60) => get<DeskMarks>(`/api/desk/marks?days=${days}`, undefined, true),
  press:           (days = 90) => get<PressFeed>(`/api/press?days=${days}`),
  monetary:        () => get<MonetaryData>("/api/macro/monetary"),
};

export type ForecastModel = "naive" | "momentum" | "ols" | "curve" | "ecm" | "blend";

/** One out-of-sample backtest prediction. A simulation, not the published log. */
export interface BacktestPredictionRow {
  auction_date: string; model: ForecastModel;
  actual_yield: number | null; pred_yield: number | null;
}
/** A Phase-4 statistical test result. */
export interface DiagnosticRow {
  tenor: string; test: string; subject: string;
  statistic: number | null; pvalue: number | null;
  lag: number | null; conclusion: string | null;
}

export interface ForecastRow {
  tenor: string; instrument: string | null; model: ForecastModel;
  target_auction_date: string | null;
  point_yield: number; lo_yield: number; hi_yield: number;
  last_actual_yield: number | null; last_auction_date: string | null;
}
/** Rolling out-of-sample skill. dir_acc is null for naive — it calls no direction. */
export interface BacktestRow {
  tenor: string; model: ForecastModel;
  mae_bps: number | null; rmse_bps: number | null;
  /** RMSE over the recent slice — what the published band is actually built from. */
  rmse_recent_bps: number | null;
  dir_acc: number | null; hit_5bps: number | null; n_obs: number;
  /** Diebold-Mariano vs naive, Harvey-Leybourne-Newbold small-sample corrected. */
  dm_pvalue: number | null;
  /** Bootstrap 95% CI for this model's own MAE, in bps. */
  mae_lo: number | null; mae_hi: number | null;
  /** Bootstrap 95% CI for (naive MAE − this model's MAE), bps. Contains 0 = no proven edge. */
  gap_lo: number | null; gap_hi: number | null;
  /** Share of backtested prints inside the band as it would have been drawn just before each one (sequential,
   *  not in-sample). The band is a normal-theory 95% one; this is how often it really held. */
  coverage: number | null;
  /** First-half vs second-half MAE — mae_recent is what today actually looks like. */
  mae_first: number | null; mae_recent: number | null;
  verdict: "established" | "unproven" | "worse" | "benchmark" | "exploratory" | null;
  /** Survived Benjamini-Hochberg across the pre-specified primary family.
   *  null for exploratory models, which are never promoted. */
  dm_fdr_pass: boolean | null;
  /** Published band half-width in bps (EWMA volatility-scaled). */
  band_bps: number | null;
  /** Economic value vs naive at an equal fill rate. Established models only. */
  ev_pickup_bps: number | null;
  ev_shade_bps: number | null;
  ev_bench_shade_bps: number | null;
  ev_fill_target: number | null;
  /** The curve model's pass-through applied to this run's live forecast (curve rows only). Absent until the API
   *  and the weekly job have the column; null on older rows. */
  curve_lambda?: number | null;
}
export interface TrackRecordRow {
  tenor: string; model: ForecastModel;
  target_auction_date: string; forecast_run_date: string;
  point_yield: number; lo_yield: number; hi_yield: number; actual_yield: number;
}
export interface ForecastPayload {
  run_date: string | null;
  forecasts: ForecastRow[];
  metrics: BacktestRow[];
  /** The latest 200 scored ROWS, for display only: never count them (use track_summary). */
  track_record: TrackRecordRow[];
  /** Scored AUCTIONS and overdue-unscored ones. Absent when the API predates it: show a dash, not a guess. */
  track_summary?: TrackSummary | null;
}
export interface TrackSummary {
  scored_auctions: number; overdue_unscored: number; overdue_tenors: string[];
}
/** One tenor of the live trust scoreboard. Figures are null (status "insufficient") below min_scored auctions. */
export interface ScoreboardRow {
  tenor: string; scored_auctions: number; min_scored: number; status: "ok" | "insufficient";
  recommended_model: ForecastModel;
  live_mae_bps: number | null; naive_mae_bps: number | null;
  win_rate: number | null; win_rate_n: number;
  inside_band: number | null; claimed_coverage: number | null;
}
export interface Scoreboard {
  min_scored: number | null; tenors: ScoreboardRow[]; as_of: string | null;
}

export interface MonetaryRow {
  month: string;
  cpi_p2p: number | null; cpi_12mo_avg: number | null;
  m2_growth: number | null; reserve_money_growth: number | null; private_credit_growth: number | null;
  wavg_deposit: number | null; wavg_lending: number | null;
  note?: string;
}
export interface ReserveRequirement {
  effective_date: string; crr: number | null; slr: number | null; note?: string;
}
export interface MonetaryData {
  monthly: MonetaryRow[];
  latest: MonetaryRow | null;
  reserve_requirements: { current: ReserveRequirement | null; history: ReserveRequirement[] };
}

export interface MacroRow {
  month: string;
  gross_reserves_usd_bn: number | null;
  net_reserves_bpm6_usd_bn: number | null;
  remittance_usd_mn: number | null;
  note?: string;
}
export interface MacroSeries {
  series: MacroRow[];
  latest: MacroRow | null;
}

export interface PolicyRateSnapshot {
  effective_date: string;
  repo: number | null; slf: number | null; sdf: number | null;
  bank_rate: number | null; note?: string;
  crr?: number | null; slr?: number | null;
  source?: string; verified?: boolean; last_checked?: string | null;
  source_last_update?: string | null;
}
export interface PolicyCorridor {
  current: PolicyRateSnapshot | null;
  history: PolicyRateSnapshot[];
  verified?: boolean;
}

export interface DatasetStatus {
  label: string;
  ingested: string | null;
  latest_data: string | null;
  rows: number;
  current?: boolean;        // cadence-aware: up to date for what BB has published
  kind?: "daily" | "event"; // daily series vs auction/operation series
  /** When this dataset's refresh step last RAN (found something new or not), from the step ledger. */
  last_run?: string | null;
  last_run_status?: string | null;
  last_run_machine?: string | null;
  last_ok_run?: string | null;
}
export interface DataHealth {
  ok: boolean | null;
  issue_count?: number;
  issues?: string[];
  by_table?: Record<string, number>;
  /** Steps failing to READ BB right now (engines/step_ledger.open_failures), recorded with the verdict. */
  open_failures?: { step: string; class: string; machine?: string; attempts?: number; first_failed_utc?: string; owner_action?: string }[] | null;
}
export interface ExportEntry {
  key: string;
  label: string;
  path: string;
  /** What the file contains, in enough words to choose between workbooks. */
  what: string;
  /** The query parameters the route accepts, so the page builds URLs from
   *  this rather than keeping a second copy of each export's arguments. */
  args: string[];
  sheets: string;
  unit: string;
  source_table: string | null;
  date_column: string | null;
  /** Read from the data as the page loads: what the export can really cover
   *  today, not a figure written down once and left to go stale. */
  coverage: { rows?: number; earliest?: string | null; latest?: string | null;
    error?: string };
}

export interface ExportCatalog {
  as_of: string;
  count: number;
  exports: ExportEntry[];
}

export interface BgiibAuction {
  auction_date: string;
  tenor_label: string;          // 3M | 6M
  tenor_months: number | null;
  bids_offered: number | null;
  offered_crore: number | null;
  bids_accepted: number | null;
  accepted_crore: number | null;
  /** The profit-sharing ratio with the government, e.g. "90:10". A SPLIT, not
   *  a rate — never averaged, never charted as a yield. */
  psr: string | null;
  /** Weighted-average Expected Profit Rate: the Islamic counterpart of a
   *  yield, and what a T-Bill cut-off is compared against. */
  war_epr_pct: number | null;
  base_rate_range: string | null;
  epr_range: string | null;
  source_serial: string | null;
  source: string | null;
  comparable_tbill_tenor: string | null;
  comparable_tbill_cutoff_pct: number | null;
  /** Which auction that cut-off came from: BGIIB is Tuesday, T-Bills Sunday,
   *  so it is never the same day and the date must travel with the figure. */
  comparable_tbill_date: string | null;
  epr_minus_tbill_bps: number | null;
}

export interface SukukIssue {
  isin: string; project: string; tenor_label: string | null; contract: string | null;
  issue_date: string; maturity_date: string; profit_rate_pct: number | null;
  profit_frequency: string | null; tradability: string | null; outstanding_crore: number;
  profit_derivable: boolean;
}
export interface SukukBlock {
  as_of?: string; count?: number; total_outstanding_crore?: number; note?: string;
  outstanding?: SukukIssue[];
  /** Auctions announced in BB's own press releases (BB's sukuk table lists an issue only after it settles). */
  announced?: { source_serial: string; source_url: string | null; name: string; series_no: number | null;
    auction_date: string; issue_date: string; maturity_date: string; tenor_days: number;
    face_crore: number; rent_crore: number; rate_pct: number; status: "ANNOUNCED" | "HELD" | "LISTED" }[];
  upcoming?: { isin: string; project: string; date: string; kind: "PRINCIPAL" | "PROFIT"; amount_crore: number }[];
  documents?: { doc_key: string; kind: "NOTICE" | "PROSPECTUS"; doc_date: string; ref: string | null; title: string; url: string }[];
  /** Present instead of the above when the sukuk query failed; the BGIIB half still renders. */
  error?: string;
}

export interface IslamicWindow {
  sukuk?: SukukBlock;
  as_of: string;
  weeks: number;
  count: number;
  latest_auction: string | null;
  by_tenor: { tenor_label: string; auctions: number; accepted_crore: number;
    latest_epr_pct: number | null; latest_date: string | null }[];
  auctions: BgiibAuction[];
}

export interface DeskMark {
  auction_date: string;
  tenor_label: string;
  security_type: string | null;
  /** What the DESK saw. Never BB's figure, never written to BB's table. */
  cutoff_yield_pct: number;
  accepted_crore: number | null;
  entered_by: string | null;
  entered_utc: string | null;
  updated_utc: string | null;
  note: string | null;
  bb_cutoff_yield_pct: number | null;
  bb_accepted_crore: number | null;
  bb_issue_date: string | null;
  confirmed: boolean;
  /** Signed basis points: positive means the desk marked ABOVE BB's print. */
  diff_bps: number | null;
  shown_cutoff_pct: number;
  shown_source: string;
}

export interface DeskMarks {
  as_of: string;
  window_days: number;
  count: number;
  unconfirmed: number;
  worst_diff_bps: number | null;
  /** False when DESK_WRITE_SECRET is unset on the API: the form must say so
   *  rather than accept a figure and drop it. */
  configured: boolean;
  tenors: string[];
  marks: DeskMark[];
  /** Optional: an older deployed API omits it. Provisional; never in a total. */
  buybacks?: DeskBuyback[];
}

export interface NewsEvent {
  id: number; kind: string; direction: "INJECT" | "ABSORB" | "NEUTRAL";
  amount_crore: number | null; amount_unverified: boolean;
  event_date: string | null; announced_date: string | null; when: string | null;
  status: string | null; channel: string | null; counterparty: string | null;
  summary: string; evidence_quote: string; confidence: number | null; matters: boolean;
  redundant_with: string | null; verified_by: string; is_cumulative?: boolean;
  /** ACT = cash moved / a decision; FACILITY = a scheme's size; BACKGROUND = an old fact restated. Older APIs omit it (= ACT). */
  nature?: "ACT" | "FACILITY" | "ENROLMENT" | "BACKGROUND";
  sources: { url: string; source: string; title: string; published?: string }[];
}
export interface NewsFeed {
  as_of: string; window_days: number; fiscal_year_start: string; count: number; note: string;
  totals: {
    month_inject_crore: number; month_absorb_crore: number; fy_inject_crore: number;
    fy_absorb_crore: number; events_counted: number; events_without_amount: number;
    events_cumulative?: number; events_unconfirmed?: number;
  };
  monthly: { month: string; inject_crore: number; absorb_crore: number; events: number }[];
  hidden: { redundant: number; minor: number; background?: number };
  health: { last_fetch_utc: string | null; articles_waiting_for_claude: number;
            articles_by_status: Record<string, number>; reader?: "rules" | "claude" | "llm" | "none yet";
            /** the latest run of every source, from both machines (older APIs omit it) */
            sources?: { source: string; last_run_utc: string; machine: string | null; ok: boolean; items: number;
                        error: string | null; last_ok_utc: string | null; newest_item_utc: string | null }[] };
  events: NewsEvent[];
  /** banks that joined a scheme, grouped by the scheme: allocations, not cash; never counted. Older APIs omit it. */
  enrolments?: { instrument: string; limit_crore: number | null;
                 banks: { id: number; bank: string | null; when: string | null; evidence_quote: string;
                          sources: { url: string; source: string }[] }[] }[];
  /** read only by the free rule reader: leads, never counted, announced or summed. Older APIs omit it. */
  unconfirmed?: NewsEvent[]; unconfirmed_note?: string;
}

export interface InsightStatement {
  id: string; severity: "alert" | "watch" | "info"; headline: string; detail: string;
  numbers: Record<string, number | null | undefined>; evidence: { label: string; href: string }[];
}
export interface InsightDay {
  date: string; weekday: string; holiday: boolean; securities_net_crore: number | null;
  govt_inflow_crore: number | null; auction_out_crore: number | null; omo_rolloff_crore: number | null;
  basis: string; events: { id: number; summary?: string; amount_crore?: number | null }[];
}
export interface Insights {
  as_of: string; unit: string; sign_convention: string;
  regime: {
    label: "TIGHT" | "BALANCED" | "SURPLUS" | "UNKNOWN"; rule: { tight: string; surplus: string; otherwise: string };
    why: string[]; position_in_corridor_pct: number | null; segmented: boolean;
    inputs: {
      call: { rate: number; date: string; provisional: boolean } | null;
      corridor: { repo: number | null; slf: number | null; sdf: number | null; effective_date: string } | null;
      fresh: { date: string; injection_crore: number; sdf_crore: number } | null;
    };
  };
  drivers: {
    bb_net_lending_now_crore: number | null; bb_lending_maturing_7d_crore: number | null; bb_net_lending_change_crore: number | null;
    movers: { instrument: string; change_crore: number; now_crore: number | null; then_crore: number }[];
    securities: { crore: number | null; days: number; confirmed_days: number };
    fx: { crore: number | null; items: unknown[]; unknown_types: string[] };
    call_change_bp: number | null;
  };
  calendar: InsightDay[];
  /** the brief for EXACTLY the current facts; null until one is written (the ranked statements are shown alone) */
  brief?: { text: string; model: string; by: "code" | "an AI model"; generated_utc: string; hash: string } | null;
  news: { events: NewsEvent[]; unconfirmed: number; note?: string };
  knowledge: { omo_known_to: string | null; auction_calendar_to: string | null; last_fx_auction: string | null };
  insights: InsightStatement[];
}

export interface DeskBuyback {
  isin: string; settlement_date: string; accepted_face_crore: number;
  cash_paid_crore: number | null; price_per_100: number | null;
  entered_by: string | null; note: string | null;
  confirmed: boolean; shown_source: string; diff_face_crore: number | null;
  bb_accepted_face_crore: number | null;
}

export interface PressRelease {
  serial: string;
  published_date: string;
  /** The date the release is ABOUT — "as on 13 October" posted on the 14th. */
  subject_date: string | null;
  title: string;
  url: string;
  category: string | null;
  isin: string | null;
  /** Built from figures we hold for this release, never a paraphrase of BB's PDF. */
  headline?: string | null;
  /** table = our stored figures · title = BB's own title only · not_parsed · ambiguous */
  headline_basis?: "table" | "title" | "not_parsed" | "ambiguous" | null;
}

export interface PressFeed {
  as_of: string;
  window_days: number;
  count: number;
  by_category: { category: string; label: string; total: number; last_7_days: number }[];
  latest_by_category: Record<string, PressRelease>;
  /** Computed by comparing the listing with the data we hold — not a summary
   *  of BB's words. A paraphrase would be a new source of error in front of
   *  the real one. */
  follow_ups: { severity: "defect" | "notice"; text: string }[];
  releases: PressRelease[];
}

export interface MetaStatus {
  datasets: Record<string, DatasetStatus>;
  last_run: string | null;
  last_run_errors: string[];
  data_health?: DataHealth | null;
  cadence: string;
  /** set only by api.status() when the call FAILED: the datasets/last_run above are then placeholders, not facts. */
  unreachable?: boolean;
  checked_recently?: boolean;
  /** false = the refresh itself has stopped; every figure is at least run_age_hours old. */
  pipeline_alive?: boolean;
  run_age_hours?: number | null;
  /** data_health is the verdict recorded by that run — this is when it was taken. */
  health_as_of?: string | null;
  health_stale?: boolean;
  /** Things Bangladesh Bank has not published yet. NOT defects in our data and
   *  never a build failure — but shown, with an age, so they cannot be forgotten. */
  waiting?: WaitingItem[];
  /** BB changed the SHAPE of a page and the parse is still clean. Columns are
   *  read by header text, so figures are not silently wrong — but the layout
   *  moved and somebody should confirm it means what we think it means. */
  notices?: WaitingItem[];
  /** Findings past their dataset's tolerance: a feed that has been dead long
   *  enough that "BB is late" no longer explains it. These lead the page. */
  escalations?: string[];
  /** Bangladesh Bank's own website is serving its maintenance page, as probed
   *  by the last refresh. Every BB-fed series is then frozen at its last value:
   *  not our fetch failing and not BB being late, and the page must say so. */
  bb_outage?: { state: "maintenance" | "partial"; probed_utc: string | null } | null;
  as_of?: string;
  last_working_day?: string;
}

/** The issue ledger: the guardian's memory. */
export interface LedgerIssue {
  fingerprint: string;
  table: string;
  severity: "defect" | "waiting" | "notice";
  message: string;
  first_seen: string | null;
  last_seen: string | null;
  occurrences: number | null;
  age_hours: number | null;
}
export interface LedgerResolved {
  table: string; severity: string; message: string;
  first_seen: string | null; resolved_at: string | null;
  resolution: string | null; occurrences: number | null;
}
export interface LedgerRepair {
  changed_utc: string | null; change_class: string; detail: string;
}
export interface GuardianLedger {
  as_of: string;
  open: LedgerIssue[];
  open_defects: number;
  open_waiting: number;
  /** All-time counts; the lists below stop at the request's limit. Absent from an older API. */
  resolved_total?: number | null; repairs_total?: number | null;
  resolved: LedgerResolved[];
  repairs: LedgerRepair[];
}

export interface WaitingItem {
  table: string;
  message: string;
  since: string | null;
  age_days: number | null;
  occurrences: number | null;
}

export type FreshnessKey =
  | "securities" | "yields" | "secondary" | "omo"
  | "fx" | "callmoney" | "refrate" | "flows"
  | "fxmarket" | "fxrates" | "repo";
export type Freshness = Record<FreshnessKey, string | null>;

const EMPTY_FRESHNESS: Freshness = {
  securities: null, yields: null, secondary: null, omo: null,
  fx: null, callmoney: null, refrate: null, flows: null,
  fxmarket: null, fxrates: null, repo: null,
};

/** One treasury auction.
 *
 *  `notified_crore` and `bids_crore` are DIFFERENT numbers from different BB
 *  pages — what BB offered, and what the market bid. They are never merged.
 *  `status` PLANNED means BB's calendar target, not a settled amount: never sum
 *  a planned row together with confirmed ones as if it had happened. */
export interface AuctionRow {
  auction_date: string | null;
  settlement_date: string | null;
  month: string | null;
  fiscal_year: string | null;
  auction_no: string | null;
  product: Product;
  tenor_label: string | null;
  notified_crore: number | null;
  bids_crore: number | null;
  accepted_crore: number | null;
  cutoff_yield_pct: number | null;
  /** Null when bids are unknown, and also when bids equal accepted — in the
   *  earlier era BB published a fixed target in the bids column, so a ratio of
   *  exactly 1.00 is an artefact rather than a covered auction. */
  bid_to_cover: number | null;
  status: string | null;
  has_results: boolean;
  duplicate_results: boolean;
  roll_reason: string | null;
  is_past: boolean;
}

/** One auction in the desk's own spreadsheet layout.
 *
 *  One row per AUCTION, never per security: a re-issue is the same ISIN sold
 *  again at a later date with its own cut-off, so an ISIN appears several
 *  times with different issue dates. That is correct, not a duplicate. */
export interface AuctionSheetRow {
  isin: string | null;
  issue_date: string | null;
  maturity_date: string | null;
  /** True when the ISIN is not in the security master and the maturity was
   *  derived from issue date + tenor. */
  maturity_is_derived: boolean;
  /** 91 / 182 / 364 for bills, whole years for bonds — as the desk writes it.
   *  A bill quoted as 0.2491 years is correct and useless on a dealing sheet. */
  tenure: number | null;
  tenure_unit: "days" | "years" | null;
  tenure_years: number | null;
  tenor_label: string | null;
  security_type: Product;
  /** Bids accepted, FACE value (par). */
  auctioned_amount_crore: number | null;
  /** Bids accepted, SALE value — the cash the market actually paid. Differs
   *  materially from face on a premium re-issue. */
  successful_market_bid_crore: number | null;
  /** Always null: BB publishes a devolvement YIELD, not an amount. Blank means
   *  not published, NOT zero devolved. */
  devolvement_on_bb_crore: number | null;
  coupon_pct: number | null;
  /** The FRTB coupon resets each period, so this is the current reset and not
   *  necessarily the rate that applied at this auction. */
  coupon_is_current_reset: boolean;
  /** T-Bills are zero-coupon discount instruments — a coupon would be fiction. */
  coupon_not_applicable: boolean;
  auction_date: string | null;
  cutoff_yield_pct: number | null;
  bids_received_crore: number | null;
  bids_received_count: number | null;
  bids_accepted_count: number | null;
  weighted_avg_price: number | null;
  devolvement_yield_pct: number | null;
  is_reissue: boolean;
  reissue_remaining: string | null;
  security_name: string | null;
}

export interface AuctionSheet {
  from: string; to: string; unit: string; as_of: string;
  count: number;
  with_isin: number;
  with_sale_value: number;
  reissue_count: number;
  isins_auctioned_more_than_once: string[];
  rows: AuctionSheetRow[];
  /** present only when the API was asked for one page of `rows`; every total above is the whole window's */
  offset?: number; limit?: number; returned?: number;
}

export interface AuctionRollup {
  auctions: number;
  confirmed: number;
  planned: number;
  notified_crore: number;
  accepted_crore: number;
  accepted_share: number | null;
  /** Weighted by amount accepted: a 35,000 cr bill and a 500 cr FRTB are not
   *  equal observations of "the average yield". */
  avg_cutoff_pct: number | null;
}

export interface AuctionBook {
  as_of: string; from: string; to: string; unit: string;
  products: Product[];
  /** Nothing exists past this date because BB has not announced it — absence
   *  of rows is not absence of auctions. */
  calendar_published_to: string | null;
  count: number;
  auctions: AuctionRow[];
  by_product: Record<string, AuctionRollup>;
  months: (AuctionRollup & { month: string })[];
  totals: { auctions: number; notified_crore: number; accepted_crore: number;
            planned: number; confirmed: number };
}

/** The forward schedule, split by product. Amounts are BDT crore.
 *
 *  `auction.status` carries the one distinction that matters: BB publishes its
 *  auction calendar about a year ahead, and past the end of it a 0 would assert
 *  "no auction" when the truth is "BB has not said yet". Never render
 *  `not_published` as a number. */
export type Product = "T_BOND" | "T_BILL" | "FRTB" | "OTHER";
export type AuctionCoverage = "published" | "partial" | "not_published";
export type ProductSplit = Record<Product, number> & { total: number };

/** One product's own side of the ledger. `outflow` and `net` are null when BB
 *  has not published auctions for the period - netting a real inflow against an
 *  absent outflow would report a surplus that is an artefact. */
export interface ProductLedger {
  redemption: number; coupon: number; inflow: number;
  outflow: number | null; net: number | null;
  net_comparable?: boolean;
}

export interface ScheduleMonth {
  month: string;                 // YYYY-MM
  fiscal_year: string;           // e.g. "2026-27" (Jul–Jun)
  redemption: ProductSplit;
  /** T_BILL is always 0: bills are zero-coupon discount instruments. */
  coupon: ProductSplit;
  auction: ProductSplit & { status: AuctionCoverage };
  inflow_total: number;
  net_borrowing: number;
  by_product: Record<Product, ProductLedger>;
}

export interface ScheduleSummary {
  redemption: ProductSplit;
  coupon: ProductSplit;
  auction: ProductSplit;
  inflow_total: number;
  net_borrowing: number;
  months: number;
  auction_months_published: number;
  /** False when the span reaches past BB's calendar, so inflows cover more
   *  months than outflows and net_borrowing is not a like-for-like figure. */
  net_borrowing_comparable: boolean;
  by_product: Record<Product, ProductLedger>;
  fiscal_year?: string;
}

export interface ScheduleByProduct {
  from: string; to: string; years: number; unit: string;
  products: Product[];
  /** Which products can carry a coupon at all — the rest are structurally 0. */
  coupon_products: Product[];
  auction_calendar_to: string | null;
  last_month_with_flows: string | null;
  months: ScheduleMonth[];
  fy_subtotals: ScheduleSummary[];
  totals: ScheduleSummary;
}

export interface ScheduleDetailRow {
  kind: "REDEMPTION" | "COUPON" | "AUCTION";
  direction: "INFLOW" | "OUTFLOW";
  month: string; payment_date: string; scheduled_date: string | null;
  product: Product; isin: string | null; security: string | null;
  coupon_rate_pct: number | null;
  tenor_label: string | null;
  /** PLANNED is BB's calendar target, not a settled amount. */
  status: string | null;
  offered_crore: number | null;
  amount_crore: number; amount_mill: number;
}

export interface ScheduleDetail {
  from: string; to: string; years: number; unit: string;
  count: number; rows: ScheduleDetailRow[];
}

const EMPTY_SPLIT: ProductSplit = { T_BOND: 0, T_BILL: 0, FRTB: 0, OTHER: 0, total: 0 };
const EMPTY_LEDGER: ProductLedger = { redemption: 0, coupon: 0, inflow: 0, outflow: null, net: null };
const EMPTY_BY_PRODUCT: Record<Product, ProductLedger> = {
  T_BOND: EMPTY_LEDGER, T_BILL: EMPTY_LEDGER, FRTB: EMPTY_LEDGER, OTHER: EMPTY_LEDGER,
};
const EMPTY_SUMMARY: ScheduleSummary = {
  redemption: EMPTY_SPLIT, coupon: EMPTY_SPLIT, auction: EMPTY_SPLIT,
  inflow_total: 0, net_borrowing: 0, months: 0, auction_months_published: 0,
  net_borrowing_comparable: false, by_product: EMPTY_BY_PRODUCT,
};
const EMPTY_SCHEDULE: ScheduleByProduct = {
  from: "", to: "", years: 0, unit: "crore",
  products: ["T_BOND", "T_BILL", "FRTB", "OTHER"], coupon_products: ["T_BOND", "FRTB"],
  auction_calendar_to: null, last_month_with_flows: null,
  months: [], fy_subtotals: [], totals: EMPTY_SUMMARY,
};

/** Interbank FX turnover. Rates are SPOT-only — BB publishes none for
 *  forward or swap, so those arrive null rather than copied from spot. */
export interface InterbankFxRow {
  trade_date: string;
  segment: "SPOT" | "FORWARD" | "SWAP";
  num_deals: number | null;
  volume_usd_mn: number | null;
  high_rate: number | null;
  low_rate: number | null;
  war_rate: number | null;
}

/** BB's published exchange rate of the Taka.
 *  `rate_date` is the trading day the rates DESCRIBE; `published_date` is when
 *  BB put them up — one business day apart, and not interchangeable. */
export interface FxRateRow {
  rate_date: string;
  published_date: string | null;
  currency: string;
  bid_rate: number | null;
  ask_rate: number | null;
  war_rate: number | null;
  mid_rate: number | null;
}

export interface InterbankRepoRow {
  trade_date: string;
  num_deals: number | null;
  amount_crore: number | null;
  tenor_min_days: number | null;
  tenor_max_days: number | null;
  rate_min_pct: number | null;
  rate_max_pct: number | null;
  war_pct: number | null;
}

/** One scheduled auction day from BB's published calendar. */
export interface UpcomingAuction {
  auction_date: string;
  settlement_date: string | null;
  tenors: string[];
  security_types: string[];
  offered_total_crore: number;
  days_away: number;
  /** The scheduled day is a known closure — BB will move it, and we do not guess where. */
  is_holiday: boolean;
  holiday_name: string | null;
}
export interface NextAuctionResult {
  as_of: string;
  /** The last auction date BB's calendar reaches — how far ahead they have published. */
  calendar_through: string | null;
  published: boolean;
  next: UpcomingAuction | null;
  following: UpcomingAuction[];
}

export interface OmoOutstandingRow {
  date: string; instrument: string; outstanding_bdt_crore: number;
  direction?: string;
}
/** BB's injection through OMO, by facility. A STOCK of unmatured tranches measured
 *  on the last day BB published — not today, and not a sum of what was dealt. */
export interface OmoInjectionRow {
  instrument: string; direction: "INJECTION" | "ABSORPTION"; islamic: boolean;
  outstanding_crore: number; tranches: number; share_of_injected_pct: number | null;
  dealt_window_crore: number; deals_window: number; wtd_rate_pct: number | null;
  next_maturity: string | null; maturing_7d_crore: number; maturing_30d_crore: number;
}
export interface OmoInjection {
  as_of: string | null; window_days: number; since?: string; unit?: string;
  instruments: OmoInjectionRow[];
  totals: {
    injected_crore: number; absorbed_crore: number; net_injected_crore: number;
    islamic_injected_crore: number; conventional_injected_crore: number;
    dealt_injected_window_crore: number; dealt_absorbed_window_crore: number;
    injected_maturing_7d_crore: number; injected_maturing_30d_crore: number;
  } | null;
  note?: string;
}

export interface OmoTxnRow {
  transaction_date: string; maturity_date: string; instrument: string;
  tenor_label: string; accepted_bdt_crore: number; rate_pct: number | null;
  rate_range: string | null; direction: string;
}
export interface SecondaryYieldRow {
  isin: string; settlement_date: string; market_yield_pct: number;
  outstanding_bdt_mill: number; security_name_norm: string;
  security_type: string; maturity_date: string; remaining_years: number;
}

export interface YieldRow {
  tenor_label: string; tenor_years: number; security_type: string;
  cutoff_yield_pct: number; auction_date: string;
  /** Issue/settlement date BB prints (T+1 working day after the auction). */
  issue_date?: string | null;
  offered_bdt_crore?: number; accepted_bdt_crore?: number;
  /** Days between this tenor's last auction and the newest auction of any tenor (curve endpoints only). */
  age_days?: number;
}
/** A desk cut-off mark for an auction BB has not published yet. Never BB data. */
export interface ProvisionalYield {
  tenor_label: string; tenor_years: number; security_type: string;
  cutoff_yield_pct: number; auction_date: string;
  bb_yield_pct: number; bb_auction_date: string; diff_bps_vs_bb_latest: number;
  source: string; entered_by?: string | null;
}
export interface CurveSlopeRow {
  date: string;
  y_91d: number | null; y_2y: number | null; y_10y: number | null;
  two_ten: number | null; short_ten: number | null;
}
export interface Security {
  isin: string; security_name_norm: string; security_type: string;
  issue_date: string; maturity_date: string; coupon_rate_pct: number;
  /** "HALF_YEARLY" | "YEARLY" | "NONE" — /api/securities returns this; the
   *  type was missing it, which broke PortfolioTool's coupon-schedule logic. */
  coupon_frequency?: string | null;
  outstanding_bdt_mill: number;
}
export interface FlowRow {
  flow_date: string; coupon_inflow_bdt_mill: number; principal_inflow_bdt_mill: number;
  total_inflow_bdt_mill: number; auction_outflow_planned_mill: number;
  auction_outflow_confirmed_mill: number; net_borrowing_bdt_mill: number;
  coupon_payment_count: number; inflow_security_count: number; data_complete: boolean;
  buyback_inflow_bdt_mill?: number | null; sukuk_inflow_bdt_mill?: number | null; auction_outflow_best_mill?: number | null;
  /** false beyond BB's published auction calendar: the outflow there is unknown, not zero. Absent from an older API. */
  auction_known?: boolean | number | null;
}

/** Cash banks pay at auction that day, in BDT mn: the figure net_borrowing is computed from (sale value, else allotted, else offered). */
export const auctionCash = (r: FlowRow): number =>
  r.auction_outflow_best_mill ?? (r.auction_outflow_confirmed_mill || r.auction_outflow_planned_mill);
/** Whether BB's calendar reaches this day (an API that does not say is treated as knowing). */
export const auctionKnown = (r: FlowRow): boolean => r.auction_known == null || Boolean(r.auction_known);

/** An OMO tranche maturing. `direction` is the ORIGINAL operation;
 *  `liquidity_effect` is what it does to the market on the maturity date, and
 *  the two are opposite: an SDF (absorption) maturing pays cash back to banks,
 *  a repo (injection) maturing takes cash out. Always read the effect. */
export interface OmoMaturityItem {
  instrument: string;
  direction: "INJECTION" | "ABSORPTION" | string;
  liquidity_effect: "INFLOW" | "OUTFLOW";
  crore: number;
}

/** Where each BB series starts and stops. Carried in every liquidity payload so
 *  the UI reads the blind spots from data instead of a constant that will rot. */
export interface SourceHorizons {
  omo_data_from?: string | null;
  /** Last day BB's operations are published. After this the fresh-deal leg is
   *  unknown, so a day's net is roll-off only. */
  omo_dealt_to?: string | null;
  omo_data_to?: string | null;
  auction_horizon?: string | null;
  flows_data_from?: string | null;
  flows_data_to?: string | null;
}

/** Whether the FRESH-DEAL leg is known for a day. `awaiting_publication` will
 *  resolve when BB publishes; `future` never will. Neither may render as 0. */
export type OmoCoverage = "complete" | "awaiting_publication" | "future" | "no_data";

export interface LiquidityForecastDay {
  date: string; weekday: string;
  /** maturity legs */
  omo_return_crore: number; omo_repay_crore: number;
  /** deal-date legs - a new repo injects, a new SDF absorbs */
  omo_new_inflow_crore: number; omo_new_outflow_crore: number;
  /** maturity legs only: the funding cliff, NOT a liquidity net */
  omo_roll_net_crore: number;
  /** all four legs: what actually happened to liquidity */
  omo_net_crore: number;
  omo_coverage: OmoCoverage;
  govt_inflow_crore: number; auction_out_crore: number;
  net_crore: number; cum_net_crore: number;
  omo_items: OmoMaturityItem[];       // maturing
  omo_new_items: OmoMaturityItem[];   // dealt
  flows_confirmed: boolean;
  /** False when the day predates OMO data - figures ABSENT, not zero. */
  omo_known: boolean;
  /** True only when BOTH legs are known, so net_crore is a liquidity net
   *  rather than a roll-off figure. */
  omo_complete: boolean;
  is_past: boolean;
}
export interface LiquidityForecast extends SourceHorizons {
  as_of: string; days: LiquidityForecastDay[]; unit: string;
  from?: string; to?: string;
}

export interface OmoLadderDay {
  date: string; weekday: string;
  /** maturing */
  inflow_crore: number; outflow_crore: number;
  /** dealt that day */
  new_inflow_crore: number; new_outflow_crore: number;
  /** maturity legs only - the funding cliff */
  roll_net_crore: number;
  /** all four legs - the liquidity flow */
  net_crore: number; cum_net_crore: number;
  by_instrument: Record<string, number>;
  new_by_instrument: Record<string, number>;
  items: OmoMaturityItem[];
  new_items: OmoMaturityItem[];
  omo_coverage: OmoCoverage;
  is_past: boolean;
}
export interface OmoMaturityLadder extends SourceHorizons {
  as_of: string; from: string; to: string; unit: string;
  days: OmoLadderDay[];
  instruments: string[];
  instrument_totals: Record<string, number>;
  new_instrument_totals: Record<string, number>;
  total_inflow_crore: number; total_outflow_crore: number;
  total_new_inflow_crore: number; total_new_outflow_crore: number;
  total_roll_net_crore: number; total_net_crore: number;
}

export interface CallMoneyDailySummary {
  trade_date: string;
  total_volume_crore: number;
  total_deals: number;
  overnight_volume_crore: number | null;
  overnight_deals: number | null;
  overnight_wavg_rate: number | null;
  overnight_high: number | null;
  overnight_low: number | null;
}
export interface CallMoneyBreakdownRow {
  trade_date: string; product: string; maturity_days: number | null;
  amount_crore: number; highest_rate_pct: number | null;
  lowest_rate_pct: number | null; average_rate_pct: number | null;
  num_deals: number | null;
}
export interface CallMoneyResult {
  daily_summary: CallMoneyDailySummary[];
  latest_breakdown: CallMoneyBreakdownRow[];
  latest_date: string | null;
  /** true while latest_date is the current Dhaka day: BB's table is still running. */
  latest_is_provisional?: boolean;
}

export interface RefRateRow {
  trade_date: string; rate_type: string; product: string;
  amount_crore: number | null; rate_pct: number | null; num_deals: number | null;
}

/** A dollar sale the press reports, read against BB's FX auction table. News is shown, never stored as BB data. */
export interface FxNewsCheckRow {
  verdict: "WAITING" | "UNCONFIRMED" | "CONFLICT";
  side: "sell" | "buy";
  date: string;
  amount_usd_mn: number;
  bb_amount_usd_mn: number | null;
  bb_date: string | null;
  urls: string[];
  titles: string[];
  note: string;
}
export interface FxNewsCheck { checks: FxNewsCheckRow[]; matched: number; error?: string }
export interface FxAuctionRow {
  auction_date: string; settlement_date: string | null; auction_type: string;
  num_bids: number | null; bid_amount_usd_mill: number | null;
  bid_range: string | null; num_accepted: number | null;
  accepted_amount_usd_mill: number | null;
  cutoff_rate: number | null; weighted_avg_rate: number | null;
}

export interface DrilldownResult {
  date: string;
  /** By BB's calendar (holidays and declared working Saturdays). Optional: an older deployed API omits them. */
  prev_workday?: string;
  next_workday?: string;
  /** Why the banks were closed that day ("Victory Day", "weekend"); null on a working day. */
  closed_reason?: string | null;
  summary: {
    maturity_inflow_mill: number; coupon_inflow_mill: number;
    total_inflow_mill: number; auction_outflow_mill: number; net_borrowing_mill: number;
    /** Early principal repaid through a buyback. Optional: an older deployed
     *  API build omits it, and the page must degrade, not crash. */
    buyback_inflow_mill?: number;
    /** BGIS sukuk principal and half-yearly profit paid that day. Optional for the same reason. */
    sukuk_inflow_mill?: number;
  };
  maturities: { isin: string; security_name_norm: string; security_type: string;
    payment_date: string; principal_bdt_mill: number; roll_days: number }[];
  coupons: { isin: string; security_name_norm: string; coupon_rate_used_pct: number;
    payment_date: string; amount_bdt_mill: number; formula_string: string }[];
  auctions: { auction_date: string; security_type: string; tenor_label: string;
    offered_amount_bdt_mill: number; accepted_amount_bdt_mill: number;
    weighted_avg_yield_pct: number; outflow_status: string; roll_days: number }[];
  /** Government buybacks of its own bonds settling on this date — an early
   *  principal repayment. `cash_paid_crore` is null when BB published no
   *  price, in which case the face value is what the ladder used. */
  /** From the press, not BB data. Listed, never summed. */
  news_events?: NewsEvent[];
  desk_buybacks?: { isin: string; accepted_face_crore: number; cash_paid_crore: number | null;
    price_per_100: number | null; entered_by: string | null }[];
  buybacks?: { isin: string; security_name_norm: string | null;
    security_type: string | null; announced_date: string | null;
    auction_date: string | null; settlement_date: string;
    bids_received_count: number | null; offered_face_crore: number | null;
    accepted_face_crore: number | null; cash_paid_crore: number | null;
    source: string | null; notes: string | null }[];
  /** Added later and optional on purpose: the deployed API may still be the
   *  older build, and the page degrades rather than crashing. */
  omo?: (OmoMaturityItem & { leg: "DEALT" | "MATURING"; tenor_label: string | null;
    rate_pct: number | null; transacted_from: string | null })[];
  omo_by_instrument?: { instrument: string; leg: "DEALT" | "MATURING";
    liquidity_effect: "INFLOW" | "OUTFLOW"; crore: number }[];
  liquidity?: {
    unit: string;
    omo_new_inflow_crore: number; omo_new_outflow_crore: number;
    omo_inflow_crore: number; omo_outflow_crore: number;
    omo_roll_net_crore: number; omo_net_crore: number;
    coupon_inflow_crore: number; principal_inflow_crore: number;
    govt_inflow_crore: number;
    auction_outflow_crore: number; auction_net_crore: number;
    total_net_crore: number;
    omo_coverage: OmoCoverage;
    omo_known: boolean; omo_complete: boolean; auction_known: boolean;
  };
  omo_data_from?: string | null;
  auction_horizon?: string | null;
  /** Optional: an older deployed API omits it. */
  cumulative?: { mtd: CumulativeBlock; window?: CumulativeBlock };
}

/** Net liquidity summed over a window. `net_crore` is null — never 0 — when any
 *  day's OMO is not yet known; the known part is `net_complete_through_crore`. */
export interface CumulativeBlock {
  from: string; to: string; days: number; unit: string;
  net_crore: number | null;
  net_excl_omo_crore: number;
  omo_complete: boolean;
  omo_incomplete_days: string[];
  complete_through: string | null;
  net_complete_through_crore: number | null;
}
