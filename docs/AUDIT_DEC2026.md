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
| A4-03 / A5-11 | S2 | Overview "Securities Auctions" was always empty (`/yields/curve` has no amounts) | fixed c087fb9 |
| A4-04 / A3-04 / A1-10 | S2 | FX Reserve showed "—" beside a +0.31 chip; now shows the newest month that has reserves (Overview, /macro, ticker) | fixed c087fb9 |
| A1-07 | S3 | Freshness treated only Fri/Sat as closed and judged by the UTC date (17-Dec after Victory Day would have read "Behind") | fixed 92384bf |
| A3-02 | S1/S3 | /schedule labelled two opposite signs "Net"; the docstring stated net borrowing's sign backwards | fixed 272f661 |
| A3-03 / A4-12 | S3 | Curve Δ1W/Δ1M turned "no print that old" into 0 bps | fixed 272f661 |
| A1-01 / A2-03 / A4-06 / A5-12 | S2 | Pages served the previous visit's data (`revalidate: 300` stale-while-revalidate) | fixed 757129e |
| A1-08 / A2-07 | S2 | The light run never booked a new auction result into the ladder (08-Dec 5Y read PLANNED) | fixed 604856d |
| A1-02 / A1-05 / A5-10 (F3) | S2/S3 | Event series read "Current" whenever any run happened; "3×/day" cadence text (refresh is hourly) | fixed 44094cc |
| A2-02 | S2 | Interbank FX printed by BB on Sat 10-Oct (Thu 08-Oct's figures). Self-heal moved it (bbaea2a), then the hourly re-read of October wrote it back on 09 and 13-Dec. The store now puts a proven closed day on its working day, and self-heal deletes an identical closed-day copy and retires the now-false "BB omitted 08-Oct" record | fixed bbaea2a + df914ed + 47b38da; **live-proven** on the PC run of 14-Dec 16:32 Dhaka (10-Oct gone, 08-Oct holds 3 segments, absence retired). The store-side rule runs when a full run re-reads October |
| A5-15 / A3-17 / A3-07 / A5-14 (F5) | S3 | Cash Flows: sukuk + buyback had no column, "kmn" units, mixed perspectives | fixed 701c8c2 |
| A5-01..05, A5-18..20 | S3 | "Fresh money" for gross dealing; an unsupported causal claim; DRAINING/FLUSH with no neutral state; "cr cr"; raw instrument keys | fixed 515d43d |
| A1-14 / A3-14 (F2) | S2 | Open tabs never refreshed; 8–9 status pollers per tab (now 1, paused while hidden) | fixed fa4cfa6 |
| A3-08 / A5-07 / A5-09 | S3 | On-record banner leaked step ids and URLs, was cut at 60 characters, and claimed every item was "explained with evidence" | fixed 38cafc2 |
| A5-08 / A1-11 | S3 | The 2027 holiday status contradicted itself; it now says the circular is on record but BB's holiday page has not posted the list | fixed ad52c67 (the list loads by itself when the page posts it; the calendar rule fires on 01-Jan if it hasn't) |
| A1-06 | S3 | `ingested_utc` was re-stamped on every re-read, so "Updated" moved without new data | fixed ab1b57b |
| A2-04 / A2-05 / A2-11 | S3 | A second "current stock" route (`/api/omo/summary`) removed; "Offered" → "Bids" for bids received; "All Segments (gross)" says it adds notionals | fixed 0b9202e |
| A5-13 / A5-16 | S3 | OMO flow arrow in a neutral colour; Assured Repo described as the data shows it (overnight to 180 days) | fixed a9fdf2c |
| A1-13 | S3 | Cash Flows presets counted back from the end of the schedule; Auction Data page links pinned `to=` | fixed d776695 |
| A3-05 / A4-13 / A1-16 (F6), A3-06, A3-10 (part) | S5 | Numbers formatted in the reader's browser locale (Bengali digits or lakh grouping, hydration mismatch); "5,441" beside "4,377.91" in one column; "—%" for a missing rate; the Liquidity brief stamped in UTC | fixed 68d91c4, e062461. **Partial:** the locale is pinned on all 84 sites, and BB-printed amount columns show 2 dp (checked: none of about 74,000 stored values in them has more than 2 real decimals). Drilldown, schedule, fxmarket and chart tooltips still use `toLocaleString("en-US")`, which drops trailing zeros; see A3-13 |
| A1-12 / F4 | S3 | "Data integrity: all checks pass" sat beside a feed failing to read BB for 18 days | fixed e062461 |
| L-01 (found in Phase 5) | S2 | Sukuk notices/prospectuses read as "not served" since 08-Dec, on both machines, for 40 runs (issue #77). BB's real 45 kB page has no table, and its F5 scripts tripped the challenge-word rule. A page carrying the rows we came for is now BB's page. **Second, hidden cause:** BB's result release pr14422 (01-Dec, "Issuance of 2nd Short-Term BGIS-182 Days (Oversubscription …)") was parsed as an announcement and refused on every run from 09-Dec 18:25 (33 runs). The "not served" error was printed first and masked it. A result is now matched to its stored announcement (same series and tenor, auction ≤7 days before), and reported when none is stored | page fix e62690c **live-proven** on GitHub's 14-Dec 11:00Z full run (12 documents read, the "not served" error gone). Result-release fix 84ac164. **Both causes live-proven:** the PC's 14-Dec 13:14Z full run read sukuk ok (12 documents, no error) and the live status shows `open_failures: []`. #77 closes at the next GitHub gate run (see L-02) Open wording point: the amber status line says "failing to read Bangladesh Bank" even when BB was read and our parser refused a release |

**Phase 5 verification (14-Dec).**
- Done:
  - `validate.py`: ok, 0 issues.
  - `audit.py --window 180`: 0 defects, 6 waiting.
  - Every dataset's latest date: deployed `/api/meta/status` = DB.
  - Vercel builds green for every commit.
- **Not done then:** the clean re-capture of the rendered pages. **Done 17-Dec**, see below.

## Finished 16/17-Dec-2026: the queue and the pending list

Nothing is left in either. Each row was tested, mutation-checked where it is a guard, and pushed.

| id | sev | finding | decision |
|---|---|---|---|
| A2-02 (rest) | S2 | A gap that had only been written off was reported as cleared | fixed 34ce24d |
| A4-10 | S4 | OMO Chrome fallback could never succeed (WebDriver commands inside BB's page) | fixed e3f3dfe |
| L-02 | S3 | Alerts and announcements waited for a full refresh | fixed 5f4a730 |
| A5-06 | S3 | Forecast built desk alerts from days it said were not a liquidity net | fixed 0e9c6ea |
| A3-09, A3-13, A5-21, A5-23, A2-10 | S3/S5 | Raw codes, mixed rounding and units, bare deltas | fixed 87c8573 + 260635e |
| A3-12, A4-14 | S6 | Ticker overlap, volume axis, drilldown Prev/Next onto holidays; axis labels that read "1k 1k 2k" | fixed 87c8573 + 260635e, 79aad25 |
| A4-07, A4-08, A4-09 | S3 | Wrong-password text for every failure, no sign-out; a desk entry "recorded" after the session ended; a failed call shown as "nothing" | fixed 91442cb |
| A3-16 | S5 | Excel files: dates as text, float noise, raw field names, UTC stamps | fixed 1a825db |
| A2-08 | S2 | OMO 31-Mar-2026 not held | searched under BB's own file numbers: 3d55f0c, and the follow-up in this commit (a missing file is an answer; the cloud's blocked try no longer cancels the PC's). BB's answer decides: stored, or recorded as BB's omission |
| A2-09 | S2 | Exchange-rate holes since 25-Oct | verified: all nine days are on record as lost, with evidence. No change |
| A5-17 | S3 | Corridor date | fixed a62ca8b: 02-Aug-2026, from BB's circular |
| A1-03 | S2 | A day's call-money snapshot shown as final at midnight | fixed 89919fc: provisional until BB's table has been read on a later day |
| A1-09, A1-12 (rest), A4-11 | S3 | Two rules for the OMO feed; step ids shown to readers; a bad yield date answered 500 | fixed 79aad25 |
| A1-11 / A5-08 (rest) | S2 | 2027 holidays | fixed a8a91ee + 1a869c9, **live-proven** 17-Dec 04:32Z: 30 dates loaded from BB's circular, 31 coupons and 8 maturities re-dated, no OMO maturity left on a closure |
| A1-06 (rest) | S3 | Auction, reserves, remittance and monetary rows re-stamped without a change | fixed fd974f2, 785afeb |

### Found on the way (not in the five reports)

| id | sev | finding | decision |
|---|---|---|---|
| N-01 | S2 | Two overlapping runs crashed each other's pipeline step (08, 10, 15 and 16-Dec) | fixed c064390 |
| N-02 | S1 | The liquidity ladder booked the face value of an auction, not the cash paid: the drain was overstated by a net 25,650 cr over 154 settled days | fixed 0e9c6ea |
| N-03 | S1 | Twelve database columns kept six digits: 12 OMO bid totals up to 0.05 cr off, 223 prices off in the fourth decimal | fixed fd974f2, **live-proven** 17-Dec (08-Dec repo bids read 19,822.71) |
| N-04 | S1 | Ten auction rows held another unit or another column (13-Oct-2011 91D: taka for crore) | fixed fd974f2, **live-proven** |
| N-05 | S3 | The corridor on the Overview was drawn on a fixed 8-12% scale, so the 7.50% floor stood at 8.00% | fixed 785afeb |
| N-06 | S3 | Schedule advised "use the 1Y horizon" for a net figure; that horizon has the same gap | fixed 4ddb890 |
| N-07 | S5/S6 | Page faults seen only by eye: touching panels, cut gauge labels, Guardian messages off the edge, phone KPI rows cutting figures | fixed 91442cb, 4ddb890 |

**Process fault.** 87c8573 went to `main` with one failing test and the previous commit's message, because the commit was not chained to the test result. 260635e corrected both; nothing wrong reached the site. Commits now go out only after the typecheck and the whole suite pass.

**Page check (17-Dec).** Every page was rendered on a clean cache against the live API at 1440 px, and the main ones at phone width: all 200, no sideways overflow, no console error. Most rows under "Found on the way" came from reading those captures.

## Won't fix

| id | reason |
|---|---|
| A2-06 | `auction_events.weighted_avg_yield_pct` holds the cut-off yield. Every UI label already says cut-off. Renaming a production column is a schema change for no visible gain, so this is documented here instead. |
| A1-15 | Day windows differ per series. Informational only; each page states its own range. |
| A1-04 | The PC not running hourly, and GitHub's blocked reads. Known; alarmed since 2e2f41c. |
