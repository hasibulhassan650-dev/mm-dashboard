"""
engines/repair.py — self-healing pass for the deterministic breakage classes.

Detection alone is not enough: in Sep-2026 the integrity gate correctly flagged
32 bad yield rows and they sat there for two weeks, because every fix needed a
human. This pass runs at the start of every refresh and repairs the classes
whose correct value is *derivable with certainty* from data we already hold:

  * a yield row with no issue_date          → derive it from the auction date
  * a yield row dated on a non-working day  → move it to the real trading day
  * a coupon/maturity payment on a closed day → re-roll under the live calendar
  * a PLANNED auction settling on a closed day → re-derive T+1
  * a DERIVED OMO maturity on a closed day     → re-roll from txn + tenor
  * an FX-page row dated off the live calendar → re-date from published_date
  * a CONFIRMED auction event with no sale value  → copy the cash BB published

Anything ambiguous (a move that would collide with an existing row, a date the
calendar cannot resolve) is left ALONE and reported, so a human sees it instead
of the code guessing. Every change is logged with its before/after.

Precedent: the coupon self-heal already inside engines/pipeline.py::_upsert_coupon.
"""
import datetime
import logging

import calendar_utils
from engines.auction_figures import settle
from db import (PrimaryYieldSnapshot, CouponEvent, MaturityEvent, AuctionEvent,
                OMOTransaction, FxRateDaily)

log = logging.getLogger(__name__)


def _last_working_day_on_or_before(d: datetime.date) -> datetime.date:
    """The trading day a date belongs to: itself, or the working day before it."""
    return calendar_utils.previous_working_day(d + datetime.timedelta(days=1))


def interbank_closed_day_target(session, trade_date, low, high, war):
    """The working day an interbank-FX day BB printed on a CLOSED day belongs to, or None.

    Proven, never inferred: the exchange-rate page's USD bid/ask/WAR for the working day before must equal the printed
    spot low/high/WAR (both BB pages quote the same market). An open day, or no such proof, gives None."""
    if calendar_utils.is_working_day(trade_date):
        return None
    want = calendar_utils.previous_working_day(trade_date)
    usd = session.query(FxRateDaily).filter(FxRateDaily.rate_date == want, FxRateDaily.currency == "USD").first()
    same = lambda a, b: a is not None and b is not None and abs(a - b) < 0.005
    if usd is None or not (same(usd.bid_rate, low) and same(usd.ask_rate, high) and same(usd.war_rate, war)):
        return None
    return want


def _ibfx_day(rows):
    """One printed interbank day as {segment: figures}, for an identical-day comparison."""
    g = (lambda r, k: r.get(k)) if rows and isinstance(rows[0], dict) else getattr
    rnd = lambda v: None if v is None or v != v else round(float(v), 4)
    return {g(r, "segment"): (g(r, "num_deals"), rnd(g(r, "volume_usd_mn")), rnd(g(r, "high_rate")),
                              rnd(g(r, "low_rate")), rnd(g(r, "war_rate"))) for r in rows}


def interbank_rows_on_open_days(session, rows: list) -> tuple:
    """BB's interbank page prints the odd day on a CLOSED day (Sat 10-Oct-2026 carried Thu 08-Oct's figures). The
    self-heal moved it, and the next hourly re-read of that month wrote the phantom straight back. So the page's rows are
    put right before they are stored: a closed-day day PROVEN (interbank_closed_day_target) to be the working day before
    is stored on that day, or dropped when the page also prints that day with the same figures. Anything unproven is
    kept as printed, for the integrity check to raise. Returns (rows, notes)."""
    by_date: dict = {}
    for r in rows:
        by_date.setdefault(r["trade_date"], []).append(r)
    out, notes = [], []
    for d, rs in by_date.items():
        spot = next((r for r in rs if r.get("segment") == "SPOT"), None)
        want = interbank_closed_day_target(session, d, spot.get("low_rate"), spot.get("high_rate"),
                                           spot.get("war_rate")) if spot else None
        if want is None:
            out.extend(rs)
        elif want in by_date:
            if _ibfx_day(by_date[want]) == _ibfx_day(rs):
                notes.append(f"{d} dropped: BB printed {want}'s figures on it as well")
            else:
                out.extend(rs)
        else:
            out.extend({**r, "trade_date": want} for r in rs)
            notes.append(f"{d} stored on {want} (exchange-rate page USD proves it)")
    return out, notes


def self_heal(session, limit_log: int = 40) -> dict:
    """Repair what can be derived with certainty. Returns a report dict."""
    repaired: dict = {}
    skipped: list = []
    changes: list = []

    def _did(cls: str, msg: str):
        repaired[cls] = repaired.get(cls, 0) + 1
        if len(changes) < limit_log:
            changes.append(f"{cls}: {msg}")

    # ── 1 & 2. yield rows: the trading day, then the issue date ───────────────
    # BB's results page prints the ISSUE date; auction_date is the working day
    # before it. A writer that skipped the canonical upsert (reconcile.py, until
    # Sep-2026) left issue_date NULL and — because it never loaded the holiday
    # calendar — parked auction_date on closures like Victory Day.
    rows = session.query(PrimaryYieldSnapshot).filter(
        PrimaryYieldSnapshot.auction_date.isnot(None)).all()
    taken = {(r.tenor_label, r.auction_date) for r in rows}
    by_key = {(r.tenor_label, r.auction_date): r for r in rows}
    for r in rows:
        ad = r.auction_date
        try:
            if not calendar_utils.is_working_day(ad):
                true_ad = _last_working_day_on_or_before(ad)
                twin = by_key.get((r.tenor_label, true_ad))
                if twin is not None:
                    # The same auction stored twice: once on its real trading day
                    # and once on a closure, because the writer computed the date
                    # with no holiday calendar loaded. Identical cut-off proves
                    # they are one auction, so drop the bogus copy — two points
                    # for one auction also double-plots the yield chart.
                    same = (twin.cutoff_yield_pct is not None and r.cutoff_yield_pct is not None
                            and abs(twin.cutoff_yield_pct - r.cutoff_yield_pct) < 1e-9)
                    if same:
                        _did("yield_duplicate_removed",
                             f"{r.tenor_label} {ad} dropped — duplicate of {true_ad} @{r.cutoff_yield_pct}")
                        taken.discard((r.tenor_label, ad))
                        session.delete(r)
                        continue
                    skipped.append(f"yield {r.tenor_label} {ad}: real trading day {true_ad} holds a "
                                   f"DIFFERENT cut-off ({twin.cutoff_yield_pct} vs {r.cutoff_yield_pct}) "
                                   f"— needs a human")
                    continue
                taken.discard((r.tenor_label, ad))
                taken.add((r.tenor_label, true_ad))
                _did("yield_auction_date", f"{r.tenor_label} {ad} -> {true_ad} (was a closed day)")
                r.auction_date = ad = true_ad
            if r.issue_date is None:
                r.issue_date = calendar_utils.get_next_working_day(
                    ad + datetime.timedelta(days=1))["result_date"]
                _did("yield_issue_date", f"{r.tenor_label} {ad} issue_date -> {r.issue_date}")
        except Exception as exc:                       # calendar cannot resolve it
            skipped.append(f"yield {r.tenor_label} {ad}: {exc}")

    # ── 3. coupon / maturity payments must land on a working day ─────────────
    for model, label in ((CouponEvent, "coupon"), (MaturityEvent, "maturity")):
        for e in session.query(model).filter(model.scheduled_date.isnot(None)).all():
            try:
                want = calendar_utils.get_next_working_day(e.scheduled_date)["result_date"]
            except Exception as exc:
                skipped.append(f"{label} {e.isin} {e.scheduled_date}: {exc}")
                continue
            if e.payment_date != want:
                _did(f"{label}_payment_date", f"{e.isin} {e.scheduled_date}: {e.payment_date} -> {want}")
                e.payment_date = want

    # ── 4. PLANNED auctions settle T+1 working day ───────────────────────────
    # CONFIRMED rows carry BB's actual issue date and must never be recomputed.
    for a in session.query(AuctionEvent).filter(AuctionEvent.auction_date.isnot(None)).all():
        if a.outflow_status == "CONFIRMED":
            continue
        try:
            want = calendar_utils.get_next_working_day(
                a.auction_date + datetime.timedelta(days=1))["result_date"]
        except Exception as exc:
            skipped.append(f"auction {a.tenor_label} {a.auction_date}: {exc}")
            continue
        if a.settlement_date != want:
            _did("auction_settlement", f"{a.tenor_label} {a.auction_date}: {a.settlement_date} -> {want}")
            a.settlement_date = want

    # ── 5. a DERIVED OMO maturity must land on a working day ─────────────────
    # fetchers/omo.py computes a deal's maturity as transaction + tenor, rolled
    # forward, AT WRITE TIME — so any row written before the calendar learned
    # about a holiday still points at it. Three 7-day tranches dealt 13-14 Oct
    # 2026, 15,464.92 crore in all, were shown returning across the two Durga
    # Puja days; fixing them by hand lasted a day, because the next CI refresh
    # re-derived them from a process whose calendar had not been loaded. A
    # report alone is not a fix when the write path runs where nobody is
    # watching.
    #
    # Deal lines ONLY. A maturity-only line (accepted = 0) carries BB's own
    # printed statement of what expired that day; it is evidence, not
    # arithmetic, and the OMO tranche ledger reconciles against exactly those
    # dates.
    for t in session.query(OMOTransaction).filter(
            OMOTransaction.accepted_bdt_crore > 0,
            OMOTransaction.maturity_date.isnot(None)).all():
        try:
            if calendar_utils.is_working_day(t.maturity_date):
                continue
            if not t.tenor_days or not t.transaction_date:
                skipped.append(f"omo {t.instrument} maturing {t.maturity_date} on a closed "
                               f"day with no tenor to re-derive from")
                continue
            want = calendar_utils.get_next_working_day(
                t.transaction_date + datetime.timedelta(days=int(t.tenor_days)))["result_date"]
            if want == t.maturity_date:
                continue
            _did("omo-maturity-roll",
                 f"{t.instrument} {t.accepted_bdt_crore:,.2f} cr dealt {t.transaction_date} "
                 f"{t.maturity_date} → {want}")
            t.maturity_date = want
        except Exception as exc:
            skipped.append(f"omo {t.instrument} {t.maturity_date}: {exc}")

    # ── 6. an FX-page row must be dated by the CURRENT calendar ──────────────
    # BB's exchange-rate page describes the PREVIOUS business day, so a row's
    # rate_date is previous_working_day(published_date). That is a function of
    # the calendar, and the calendar learns things late: 17-Oct-2026 was a
    # declared working Saturday we did not know about, so the row published on
    # the 18th was dated 15-Oct — two days out, on top of the real 15-Oct
    # figures — and the cross-source USD check compared two different trading
    # days and (correctly) reported three disagreements.
    #
    # Moves only; never overwrites. If the target date already holds a row for
    # that currency the two are in conflict and a human should look, so it is
    # reported and left alone.
    for r in session.query(FxRateDaily).filter(FxRateDaily.published_date.isnot(None)).all():
        try:
            want = calendar_utils.previous_working_day(r.published_date)
            if want == r.rate_date:
                continue
            clash = session.query(FxRateDaily).filter(
                FxRateDaily.rate_date == want, FxRateDaily.currency == r.currency,
                FxRateDaily.id != r.id).first()
            if clash is not None:
                skipped.append(f"fx {r.currency} published {r.published_date}: belongs on "
                               f"{want} but that date already holds another row")
                continue
            _did("fx-rate-date", f"{r.currency} published {r.published_date}: "
                                 f"{r.rate_date} → {want}")
            r.rate_date = want
        except Exception as exc:
            skipped.append(f"fx {r.currency} {r.rate_date}: {exc}")

    # ── 6b. an interbank-FX day printed on a closed day, PROVEN to be the working day before it ──
    # BB's interbank page printed Sat 10-Oct-2026 (not a working day) for the figures of Thu 08-Oct, which then had no
    # row: the hole and the phantom both sat in the FX Market page for two months (audit A2-02). The re-date is proven,
    # never inferred: the exchange-rate page's USD bid/ask/WAR for the target day must equal the row's low/high/WAR (the
    # two BB pages quote the same market). No proof, or a target day already holding that segment: report, leave alone.
    from db import InterbankFx, DataAbsence

    def _retire_ibfx_omission(day):
        # A 'BB omitted this day' record for the day the proof just filled is false from now on: its own reason says
        # "carries no row for this working day and nor do we" (08-Oct-2026, recorded 09-Dec). Only bb_omission goes;
        # a 'lost' record is about OUR history and stays.
        for a in session.query(DataAbsence).filter_by(dataset="fxmarket", absent_date=day, kind="bb_omission").all():
            _did("interbank-fx-absence-retired", f"fxmarket {day}: not omitted, BB printed it under a closed day after it")
            session.delete(a)

    for r in session.query(InterbankFx).filter(InterbankFx.segment == "SPOT").all():
        try:
            if calendar_utils.is_working_day(r.trade_date):
                continue
            want = interbank_closed_day_target(session, r.trade_date, r.low_rate, r.high_rate, r.war_rate)
            if want is None:
                skipped.append(f"interbank fx {r.trade_date} is not a working day and the exchange-rate page does not "
                               f"prove which working day it belongs to")
                continue
            day = session.query(InterbankFx).filter(InterbankFx.trade_date == r.trade_date).all()
            held = session.query(InterbankFx).filter(InterbankFx.trade_date == want).all()
            if held:
                # The move already happened once and BB's re-read wrote the phantom back (10-Oct on 09/13-Dec): the
                # closed day is a proven copy of the held day only when every segment's figures are the same.
                if _ibfx_day(held) == _ibfx_day(day):
                    for x in day:
                        _did("interbank-fx-duplicate", f"{x.segment} {x.trade_date} deleted: the same figures are "
                                                       f"stored on {want}, which the exchange-rate page proves")
                        session.delete(x)
                    _retire_ibfx_omission(want)
                else:
                    skipped.append(f"interbank fx {r.trade_date}: proven to be {want}, but {want} holds other figures")
                continue
            for x in day:                       # the whole printed day moves: spot, forward and swap
                _did("interbank-fx-date", f"{x.segment} {x.trade_date} → {want} (proven by the exchange-rate "
                                          f"page's USD bid/ask/WAR)")
                x.trade_date = want
            _retire_ibfx_omission(want)
        except Exception as exc:
            skipped.append(f"interbank fx {r.trade_date}: {exc}")

    # ── 6b. a sale value in BB's wrong unit, or a yield in the price column ───
    # The parser settles these as it reads; the rows stored before it did are settled here by the same rule.
    for r in rows:
        if r in session.deleted or r not in session:
            continue                                     # dropped above as a duplicate
        sale, price, told = settle(r.sale_value_bdt_crore, r.weighted_avg_price, r.accepted_bdt_crore, r.offered_bdt_crore)
        if told:
            r.sale_value_bdt_crore, r.weighted_avg_price = sale, price
            _did("auction-figure", f"{r.tenor_label} {r.auction_date}: " + "; ".join(told))

    # ── 7. an auction event must carry the cash BB published ─────────────────
    # The treasury refetch fills primary_yield_snapshots.sale_value; the ladder
    # reads auction_events. The value is derivable with certainty from a row we
    # already hold, so there is no reason to leave 116 events booking par until
    # someone notices. Exactly ONE matching result or nothing: two results for
    # one event is an ambiguity to report, not a coin to flip.
    from config import CRORE_TO_MILLION
    for e in session.query(AuctionEvent).filter(
            AuctionEvent.outflow_status == "CONFIRMED",
            AuctionEvent.sale_value_bdt_crore.is_(None)).all():
        try:
            hits = session.query(PrimaryYieldSnapshot).filter(
                PrimaryYieldSnapshot.tenor_label == e.tenor_label,
                PrimaryYieldSnapshot.issue_date == e.settlement_date,
                PrimaryYieldSnapshot.sale_value_bdt_crore.isnot(None)).all()
            if not hits:
                continue
            if len(hits) > 1:
                skipped.append(f"auction {e.settlement_date} {e.tenor_label}: "
                               f"{len(hits)} results carry a sale value; not guessing which")
                continue
            sale = float(hits[0].sale_value_bdt_crore)
            _did("auction-sale-value", f"{e.settlement_date} {e.tenor_label}: face "
                                       f"{e.accepted_amount_bdt_crore} → cash {sale:,.2f} cr")
            e.sale_value_bdt_crore = sale
            e.sale_value_bdt_mill = round(sale * CRORE_TO_MILLION, 4)
        except Exception as exc:
            skipped.append(f"auction {e.settlement_date} {e.tenor_label}: {exc}")

    session.flush()
    total = sum(repaired.values())
    if total:
        log.warning("SELF-HEAL repaired %d row(s): %s", total, repaired)
        for c in changes:
            log.info("  repaired %s", c)
    if skipped:
        log.warning("SELF-HEAL left %d row(s) for review: %s", len(skipped), skipped[:10])
    return {"repaired": repaired, "total": total, "skipped": skipped, "changes": changes}


if __name__ == "__main__":          # python -m engines.repair
    import json
    from db import get_session, init_db
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    init_db()
    s = get_session()
    try:
        rep = self_heal(s)
        s.commit()
        print(json.dumps(rep, indent=2, default=str))
    finally:
        s.close()
