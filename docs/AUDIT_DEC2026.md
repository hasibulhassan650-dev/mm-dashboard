# Five-lane audit, 09-Dec-2026: ledger

Five read-only auditors covered A1 freshness/cadence, A2 accuracy, A3 presentation, A4 functionality and A5 wording. They worked from an evidence pack: 45 API GETs, 27 rendered pages, a DB backup and the status payload.

Severity scale: S1 wrong number · S2 missing/stale data · S3 misleading text · S4 broken function · S5 formatting · S6 cosmetic.

Decision values:
- **fixed** `<commit>`
- **todo**: queued, in the order below
- **pending**: needs a BB source or a live check
- **won't fix** (with a reason)

**Evidence caveat.** The rendered pages in the pack came from a local `.next/cache` that still held 26-Oct entries, served stale-while-revalidate. Some figures were October values:
- the Overview body (next auction "28 Oct", OMO "18 Oct", KPI deltas);
- the Auction Explorer "to 25-Oct".

Findings resting only on those figures (A2-03, A5-12, A3-03's "Δ1W = Δ1M on every row") are re-checked after a clean re-capture. The mechanism behind them is real (A1-01) and is fixed on its own merits.

## Done

| id | sev | finding | decision |
|---|---|---|---|
| A4-01 / A3-15 / A5-22 (F7) | S4 | Export all asked `flows(120)` and `omoTransactions`/`omoOutstanding(3650)` above the API caps, so it got a 422 and three sheets were never included | fixed 4c7d1c5 |
| A4-02 | S4 | The cap guard read one page; now every literal `api.x(N)` and every default is checked against the router's `Query(ge, le)` | fixed 4c7d1c5 |
| A4-05 | S4 | Liquidity Watch linked `/call-money`, which is a 404; now a guard checks every API-emitted href | fixed 4c7d1c5 |
| A3-01 | S1 | Securities "Total Outstanding" (1,186k cr) and the "active" counts included 116 matured securities; the live figure is about 871k | fixed 32eff9f |
| A2-01 | S1 | `/omo/outstanding` ran to today, so the OMO cards read SLF/SDF 0.0k beside a panel reading 622/2,600 | fixed 32eff9f |
| A3-06 (part) | S5 | T-Bill coupon showed "—%"; now shows "discount" | fixed 32eff9f |
| A4-03 / A5-11 | S2 | Overview "Securities Auctions" was always empty (`/yields/curve` has no amounts) | fixed c087fb9 |
| A4-04 / A3-04 / A1-10 | S2 | FX Reserve showed "—" beside a +0.31 chip; now shows the newest month that has reserves (Overview, /macro, ticker) | fixed c087fb9 |

## Queue (in order)

| id | sev | finding | decision |
|---|---|---|---|
| A3-02 | S1/S3 | /schedule labels two opposite signs "Net"; the `schedule_logic` docstring contradicts its code | todo |
| A3-03 | S3 | Curve Δ1W/Δ1M fallbacks turn "no history" into 0 bps; the ticker's `diff()` shows unknown as unchanged (A4-12). The snapshot semantics themselves (the curve as it stood 7/30 days ago) are correct. | todo |
| A1-07 | S3 | Freshness treats only Fri/Sat as closed and judges by the UTC date, so 17-Dec (after Victory Day) would read "Behind" and alarm | todo, before 16-Dec |
| A1-01 / A2-03 / A4-06 / A5-12 | S2 | Page data cached with `revalidate: 300` (stale-while-revalidate): the first view after idle shows the previous visit's data | todo |
| A1-14 / A3-14 (F2) | S2 | Open tabs never refresh; 7+ status pollers per tab | todo (blueprint first) |
| A2-02 | S2 | Interbank FX row dated Sat 10-Oct, with a hole on Thu 08-Oct; proof: exchange-rate USD bid/ask/WAR for 08-Oct equals it. Re-date through the repair engine; guardian must not auto-clear while the hole exists. | todo |
| A1-08 | S2 | The light run never rebuilds the cash-flow ladder (lags up to ~7 h); flows "Current" can never fail | todo |
| A1-02 | S2 | Event series show "Current" from `checked_recently` (a run happened), not from a run that read rows | todo |
| A2-07 | S2 | Auction 08-Dec 5Y shows PLANNED although its result is stored | todo |
| A1-05 / A5-10 (F3) | S3 | "3×/day" is wrong (refresh is hourly); thresholds of 10 h, 14 h, 36 h and 50 min disagree | todo |
| A1-12 / A3-08 / A5-07 / A5-09 (F4) | S3 | Raw error text and step ids leak; "all checks pass" sits beside an error; banner cut at 60 characters; "explained with evidence" is false for 2 of 3 items | todo |
| A5-15 / A3-17 / A3-07 / A5-14 (F5) | S3 | Cash Flows "data to 13 Jan 28" (a forward schedule); "kmn" units; KPIs mix the banks' and government's perspective | todo |
| A1-06 | S3 | `ingested_utc` is overwritten on every re-read, so "Updated" moves without new data | todo |
| A1-13 | S3 | `/auction-data` and `/auctions` still pin `to=`; Cash Flows presets are anchored to the end of the schedule | todo |
| A5-01..04, A5-06, A5-18, A5-19 | S3 | Brief and forecast wording: "fresh money" is gross dealing; unsupported causal claim; DRAINING/FLUSH has no neutral state and contradicts the brief; "seven working days" | todo |
| A5-08 / A1-11 | S3 | 2027 holiday list: two contradictory statements; the list is published (29-Nov) but not loaded | todo (load via the calendar_notices path) |
| A2-04 | S3 | `/api/omo/summary` is a second "current stock" at today; no caller | todo (delegate to `injection_summary`) |
| A2-05 | S3 | "Offered" means bids received on Yields but the notified amount on the auction calendar | todo (rename to "Bids") |
| A2-11 | S3 | "All segments" adds swap notional to spot turnover | todo |
| A5-13, A5-16, A5-20, A5-21, A5-23, A3-09 | S3/S5 | Colour convention, Assured Repo glossary, raw instrument keys, jargon headers | todo |
| A4-09 | S3 | Swallowing getters show "Nothing in this window" for a failed call | todo |
| A4-07 | S3 | Login says "Incorrect password" on 429 or network error; no logout | todo |
| A3-05 / A4-13 / A1-16 (F6), A3-10, A3-13, A2-10, A5-05 | S5 | 95 `toLocaleString`/`toFixed` sites; date formats; rounding drift; "cr cr" | todo |
| A3-16 | S5 | Server xlsx dates stored as text; float noise; client exports are raw dumps | todo |
| A3-12, A4-14 | S6 | Ticker overlap, axis colour; drilldown Prev/Next lands on holidays | todo |
| A4-10 | S4 | OMO Chrome fallback still uses WebDriver `find_element` (dead since 08-Dec; loud, never succeeds) | todo |

## Pending (needs a BB source or a live check)

| id | finding |
|---|---|
| A1-03 | The hour BB's call-money table becomes final; a blocked day's mid-afternoon snapshot is shown as final |
| A2-08 | OMO 31-Mar-2026 has no rows and no recorded absence |
| A2-09 | `fx_rates_daily` working-day holes since 25-Oct: four recorded, four to confirm |
| A5-17 | Policy corridor effective date: 09-Aug vs the 02-Aug circular (BB box: last update 15-Feb-2026) |
| A4-08 | Desk forms may say "recorded" after session expiry (not tested: needs a write) |

## Won't fix

| id | reason |
|---|---|
| A2-06 | `auction_events.weighted_avg_yield_pct` holds the cut-off yield. Every UI label already says cut-off. Renaming a production column is a schema change for no visible gain, so this is documented here instead. |
| A4-11 | `/api/yields?date_from=garbage` returns 500, not 422. No page sends a free-text date. |
| A1-15 | Day windows differ per series. Informational only; each page states its own range. |
| A1-04 | The PC not running hourly, and GitHub's blocked reads. Known; alarmed since 2e2f41c. |
