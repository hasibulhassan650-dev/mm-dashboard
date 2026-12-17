from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import text
from db import get_session

router = APIRouter()

XLSX_MEDIA = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.get("")
def get_flows(months: int = Query(6, ge=1, le=120)):   # 120: 'Export all (full history)'
    """Daily net flows — coupon inflows, principal inflows, auction outflows."""
    import datetime
    since = datetime.date.today() - datetime.timedelta(days=months * 30)
    ahead = datetime.date.today() + datetime.timedelta(days=120)
    session = get_session()
    try:
        rows = session.execute(text("""
            SELECT flow_date, coupon_inflow_bdt_mill, principal_inflow_bdt_mill,
                   total_inflow_bdt_mill, auction_outflow_planned_mill,
                   auction_outflow_confirmed_mill, net_borrowing_bdt_mill,
                   coupon_payment_count, data_complete,
                   inflow_security_count,
                   -- the rest of total_inflow (sukuk, buyback) and the outflow net_borrowing actually uses: without
                   -- them maturity + coupon != inflow on the page (audit A3-07)
                   buyback_inflow_bdt_mill, sukuk_inflow_bdt_mill, auction_outflow_best_mill,
                   -- beyond BB's published calendar a 0 outflow is 'not published', not 'no auction'
                   flow_date <= (SELECT MAX(settlement_date) FROM auction_events) AS auction_known
            FROM daily_net_flow
            WHERE flow_date BETWEEN :since AND :ahead
            ORDER BY flow_date
        """), {"since": str(since), "ahead": str(ahead)}).fetchall()
        return [dict(r._mapping) for r in rows]
    finally:
        session.close()


@router.get("/forecast")
def get_forecast(
    days: int = Query(None, ge=1, le=400,
                      description="Forward horizon in days (legacy; ignored when a range is given)"),
    date_from: str = Query(None, description="YYYY-MM-DD; may be in the past"),
    date_to: str = Query(None, description="YYYY-MM-DD"),
):
    """
    Day-by-day known liquidity ladder for the banking system, in BDT crore.
    Only contracted, dated flows -- no modelling of future BB operations:
      + OMO absorption maturing (SDF)             -> cash returns to banks
      - OMO injection maturing (repo/AR/IBLF/...)  -> banks repay BB
      + G-sec coupon + maturity payments           -> govt pays banks
      - Auction settlements                        -> banks pay for new issuance

    Pass date_from/date_to to look at ANY window, including the past. `days`
    keeps working for callers that predate the range, and reproduces the old
    forward window exactly.
    """
    from .liquidity_logic import liquidity_ladder
    session = get_session()
    try:
        return liquidity_ladder(session, days=days, date_from=date_from, date_to=date_to)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    finally:
        session.close()


@router.get("/drilldown")
def get_drilldown(date: str = Query(..., description="YYYY-MM-DD"),
                  cum_from: str = Query(None, description="YYYY-MM-DD, optional window start")):
    """All events (maturities, coupons, auctions) for a specific date, plus the
    cumulative net liquidity month-to-date (and from `cum_from` when given)."""
    session = get_session()
    try:
        from .liquidity_logic import _d, cumulative_window
        try:
            day = _d(date)
            frm = _d(cum_from) if cum_from else None
        except ValueError as e:
            raise HTTPException(status_code=422, detail=f"bad date: {e}")
        if frm is not None and frm > day:
            raise HTTPException(status_code=422, detail="cum_from is after the date")
        if frm is not None and (day - frm).days > 366:
            raise HTTPException(status_code=422, detail="cumulative window exceeds 366 days")
        cumulative = {"mtd": cumulative_window(session, day.replace(day=1), day)}
        if frm is not None:
            cumulative["window"] = cumulative_window(session, frm, day)

        maturities = session.execute(text("""
            SELECT m.isin, s.security_name_norm, s.security_type,
                   m.scheduled_date, m.payment_date, m.principal_bdt_mill, m.roll_days
            FROM maturity_events m
            LEFT JOIN securities s ON m.isin = s.isin
            WHERE m.payment_date = :date
            ORDER BY m.principal_bdt_mill DESC
        """), {"date": date}).fetchall()

        coupons = session.execute(text("""
            SELECT c.isin, s.security_name_norm, s.security_type,
                   c.scheduled_date, c.payment_date, c.amount_bdt_mill,
                   c.coupon_rate_used_pct, c.formula_string
            FROM coupon_events c
            LEFT JOIN securities s ON c.isin = s.isin
            WHERE c.payment_date = :date
            ORDER BY c.amount_bdt_mill DESC
        """), {"date": date}).fetchall()

        auctions = session.execute(text("""
            SELECT auction_date, settlement_date, security_type, tenor_label,
                   offered_amount_bdt_mill, accepted_amount_bdt_mill,
                   sale_value_bdt_mill,
                   weighted_avg_yield_pct, outflow_status, roll_days, roll_reason
            FROM auction_events
            WHERE settlement_date = :date
            ORDER BY security_type, tenor_label
        """), {"date": date}).fetchall()

        # Buybacks: early principal repayments BB settles outside the maturity
        # schedule. Bangladesh's first was 12-Oct-2026, and without this the
        # day showed 1,716.14 crore of cash arriving with nothing to explain
        # it. `cash_paid_crore` is NULL when BB publishes no price, so the face
        # value is used and the row carries both figures — the desk can see
        # which one it is looking at.
        buybacks = session.execute(text("""
            SELECT b.isin, s.security_name_norm, s.security_type,
                   b.announced_date, b.auction_date, b.settlement_date,
                   b.bids_received_count, b.offered_face_crore,
                   b.accepted_face_crore, b.cash_paid_crore, b.source, b.notes
            FROM buyback_events b
            LEFT JOIN securities s ON b.isin = s.isin
            WHERE b.settlement_date = :date
            ORDER BY b.accepted_face_crore DESC
        """), {"date": date}).fetchall()

        # A buyback the desk knows of that BB has not yet resulted. Listed for the
        # day, labelled provisional, and NEVER added to any total below.
        desk_bb = [dict(r._mapping) for r in session.execute(text("""
            SELECT d.isin, d.accepted_face_crore, d.cash_paid_crore, d.price_per_100, d.entered_by
            FROM desk_buyback_marks d
            WHERE d.settlement_date = :date
              AND NOT EXISTS (SELECT 1 FROM buyback_events b
                              WHERE b.isin = d.isin AND b.settlement_date = d.settlement_date)
        """), {"date": date}).fetchall()]
        # Liquidity events the press reported for this day that BB's data does not hold.
        # Listed for context and NEVER added to any total below. A failure here must
        # not take the day page down, so it degrades to an empty list.
        try:
            from .news_logic import events_on
            news_events = events_on(session, date)
        except Exception:
            session.rollback()
            news_events = []
        # BGIS sukuk cash for the day (principal + half-yearly profit), as stored
        # by the daily aggregation; it has no per-security rows of its own here.
        sk = session.execute(text(
            "SELECT sukuk_inflow_bdt_mill FROM daily_net_flow WHERE flow_date = :date"),
            {"date": date}).scalar() or 0.0
        mat_total  = sum(r.principal_bdt_mill or 0 for r in maturities)
        coup_total = sum(r.amount_bdt_mill    or 0 for r in coupons)
        # Sale value first: the cash paid, not the face value allotted. Same
        # precedence as engines/outflow.py best_outflow() and schedule_logic's
        # _AMT — duplicated because the API cannot import engines, so all three
        # change together or the same auction gets three different sizes.
        # 1 crore = 10 million. Cash when BB published it, face when not —
        # the same precedence as an auction's outflow and as
        # engines/aggregation.buyback_amount().
        bb_total   = sum(float(r.cash_paid_crore if r.cash_paid_crore is not None
                               else (r.accepted_face_crore or 0)) * 10.0
                         for r in buybacks)
        auc_total  = sum((r.sale_value_bdt_mill or r.accepted_amount_bdt_mill
                          or r.offered_amount_bdt_mill or 0) for r in auctions)

        # Additive only: every *_mill field below predates this and is relied on
        # by the existing page, so OMO and the netted crore lines arrive beside
        # them rather than replacing anything.
        from .liquidity_logic import day_detail
        extra = day_detail(session, date)
        # Prev / Next step by BB's calendar, so they never land on a bank holiday (they used to skip Friday and Saturday only).
        from .freshness_logic import load_calendar, next_working_day, previous_working_day
        closed, open_days = load_calendar(session)
        holiday = session.execute(text("SELECT holiday_name FROM holiday_calendar WHERE calendar_date = :d"),
                                  {"d": date}).scalar() if day in closed else None

        return {
            **extra,
            "cumulative": cumulative,
            "date": date,
            "prev_workday": str(previous_working_day(day, closed, open_days)),
            "next_workday": str(next_working_day(day, closed, open_days)),
            "closed_reason": (holiday or "bank holiday") if day in closed
                             else "weekend" if day.weekday() in (4, 5) and day not in open_days else None,
            "summary": {
                "maturity_inflow_mill":  round(mat_total, 2),
                "coupon_inflow_mill":    round(coup_total, 2),
                "buyback_inflow_mill":   round(bb_total, 2),
                "sukuk_inflow_mill":     round(float(sk), 2),
                "total_inflow_mill":     round(mat_total + coup_total + bb_total + float(sk), 2),
                "auction_outflow_mill":  round(auc_total, 2),
                "net_borrowing_mill":    round(auc_total - mat_total - coup_total
                                               - bb_total - float(sk), 2),
            },
            "maturities": [dict(r._mapping) for r in maturities],
            "coupons":    [dict(r._mapping) for r in coupons],
            "auctions":   [dict(r._mapping) for r in auctions],
            "buybacks":   [dict(r._mapping) for r in buybacks],
            "desk_buybacks": desk_bb,
            "news_events": news_events,
        }
    finally:
        session.close()


@router.get("/model/export")
def export_model(days: int = Query(90, ge=7, le=400),
                 date_from: str = Query(None), date_to: str = Query(None)):
    """The liquidity model: a workbook that RECALCULATES.

    Every other export is a report — the numbers as they stand. This one the
    desk drives: the Assumptions sheet holds the rollover ratio, acceptance,
    prices and a rate stress, and every forward figure on the Model sheet is
    an Excel formula over those cells. Change one offline and the whole ladder
    moves, with no call back here.

    Published figures are written as VALUES and are not touched by any
    assumption. If a cell has a formula it is an opinion; if it has a number,
    BB printed it.
    """
    import datetime as _dt

    from .export_logic import filename
    from .model_logic import build_model, model_data

    try:
        lo = (_dt.date.fromisoformat(date_from) if date_from
              else _dt.date.today() - _dt.timedelta(days=30))
        hi = (_dt.date.fromisoformat(date_to) if date_to
              else lo + _dt.timedelta(days=days))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=f"bad date: {e}")
    if hi < lo:
        raise HTTPException(status_code=422, detail="date_to is before date_from")

    session = get_session()
    try:
        data = model_data(session, lo, hi)
    finally:
        session.close()

    body = build_model(data)
    return Response(content=body, media_type=XLSX_MEDIA, headers={
        "Content-Disposition":
            f'attachment; filename="{filename("bd_liquidity_model", lo, hi)}"'})


@router.get("/by-product")
def get_by_product(years: int = Query(2, ge=1, le=20)):
    """Forward monthly schedule of redemptions, coupons and auction settlements,
    split T-Bond / T-Bill / FRTB, with Bangladesh FY subtotals. BDT crore."""
    from .schedule_logic import monthly_by_product
    session = get_session()
    try:
        return monthly_by_product(session, years)
    finally:
        session.close()


@router.get("/by-product/detail")
def get_by_product_detail(years: int = Query(2, ge=1, le=20)):
    """Every coupon and maturity behind /by-product — one row each, so any
    month's figure can be traced back to the securities paying it."""
    from .schedule_logic import event_detail
    session = get_session()
    try:
        return event_detail(session, years)
    finally:
        session.close()


# ── Formatted Excel exports ──────────────────────────────────────────────────
# Built server-side with openpyxl: bold frozen headers, number formats, sized
# columns, autofilter and a cover sheet. Unknown values are written as EMPTY
# cells, never 0 -- a zero in a spreadsheet is a number someone will sum.

@router.get("/by-product/export")
def export_by_product(years: int = Query(2, ge=1, le=20)):
    from .export_logic import build_workbook, filename
    from .schedule_logic import event_detail, monthly_by_product
    session = get_session()
    try:
        p = monthly_by_product(session, years)
        d = event_detail(session, years)
    finally:
        session.close()

    label = {"T_BOND": "T-Bond", "T_BILL": "T-Bill", "FRTB": "FRTB", "OTHER": "Other"}
    has_other = any(m["redemption"]["OTHER"] or m["coupon"]["OTHER"] or m["auction"]["OTHER"]
                    for m in p["months"])
    products = [x for x in p["products"] if x != "OTHER" or has_other]

    monthly, cum = [], 0.0
    for m in p["months"]:
        unknown = m["auction"]["status"] == "not_published"
        row = {"Month": m["month"], "Fiscal Year": m["fiscal_year"]}
        for k in products:
            row[f"Redemption {label[k]}"] = m["redemption"][k]
        row["Redemption Total"] = m["redemption"]["total"]
        for k in products:
            row[f"Coupon {label[k]}"] = m["coupon"][k] if k in p["coupon_products"] else None
        row["Coupon Total"] = m["coupon"]["total"]
        row["Inflow Total"] = m["inflow_total"]
        for k in products:
            row[f"Auction {label[k]}"] = None if unknown else m["auction"][k]
        row["Auction Total"] = None if unknown else m["auction"]["total"]
        row["Auction Data"] = "BB has not published" if unknown else m["auction"]["status"]
        # Per-product net: inflow (principal + coupon) minus auction outflow.
        # Withheld on an unpublished month -- netting a real inflow against an
        # absent outflow would report a surplus that is an artefact.
        for k in products:
            row[f"Net {label[k]}"] = m["by_product"][k]["net"]
        row["Net Borrowing"] = None if unknown else m["net_borrowing"]
        if not unknown:
            cum += m["net_borrowing"]
        row["Cumulative Net Borrowing"] = None if unknown else round(cum, 2)
        monthly.append(row)

    fy = []
    for f in p["fy_subtotals"]:
        row = {"Fiscal Year": f["fiscal_year"], "Months": f["months"]}
        for k in products:
            row[f"Redemption {label[k]}"] = f["redemption"][k]
        row["Redemption Total"] = f["redemption"]["total"]
        row["Coupon Total"] = f["coupon"]["total"]
        row["Inflow Total"] = f["inflow_total"]
        row["Auction Total"] = f["auction"]["total"]
        row["Auction Months Published"] = f"{f['auction_months_published']} of {f['months']}"
        for k in products:
            row[f"Net {label[k]}"] = f["by_product"][k]["net"]
        row["Net Borrowing"] = f["net_borrowing"] if f["net_borrowing_comparable"] else None
        fy.append(row)

    KIND = {"REDEMPTION": "Redemption (principal)", "COUPON": "Coupon",
            "AUCTION": "Auction settlement"}
    detail = [{
        "Kind": KIND.get(r["kind"], r["kind"]),
        "In / Out": "Inflow" if r["direction"] == "INFLOW" else "Outflow",
        "Month": r["month"], "Payment Date": r["payment_date"],
        "Scheduled / Auction Date": r["scheduled_date"],
        "Product": label.get(r["product"], r["product"]),
        "Tenor": r["tenor_label"], "ISIN": r["isin"], "Security": r["security"],
        "Rate / Yield %": r["coupon_rate_pct"],
        "Status": r["status"],
        "Offered (crore)": r["offered_crore"],
        "Amount (crore)": r["amount_crore"], "Amount (mn)": r["amount_mill"],
    } for r in d["rows"]]

    # One row per product over the whole horizon -- the category view.
    tbp = p["totals"]["by_product"]
    category = [{
        "Product": label[k],
        "Principal Redemption In (crore)": tbp[k]["redemption"],
        "Coupon In (crore)": tbp[k]["coupon"] if k in p["coupon_products"] else None,
        "Total Inflow (crore)": tbp[k]["inflow"],
        "Auction Outflow (crore)": tbp[k]["outflow"],
        "Net (crore)": tbp[k]["net"],
        "Net Comparable": "yes" if tbp[k]["net_comparable"] else "no - auctions part-published",
    } for k in products]

    body = build_workbook(
        f"Bangladesh G-Sec Schedule — {p['years']}-year horizon",
        [("Category summary", category), ("Monthly by product", monthly),
         ("Fiscal year summary", fy), ("Every event", detail)],
        facts=[("Window", f"{p['from']} to {p['to']}"), ("Unit", "BDT crore"),
               ("Horizon", f"{p['years']} years"),
               ("Auction calendar published to", p["auction_calendar_to"]),
               ("Last month with scheduled flows", p["last_month_with_flows"]),
               ("Source", "Bangladesh Bank — auction calendar, treasury results, GSOM")],
        caveats=[
            "T-Bill coupon cells are blank because T-Bills are zero-coupon discount "
            "instruments. The return is the discount, and it appears in the redemption column.",
            f"Auction cells are BLANK after {p['auction_calendar_to']} because BB has not "
            "published a calendar that far ahead. Blank means unknown, NOT zero — do not "
            "read or sum it as no borrowing.",
            "Net borrowing -- and every per-product Net -- is left blank wherever auction "
            "coverage is partial: netting full inflows against partial outflows would show a "
            "surplus that is an artefact of the missing calendar.",
            "Cash is dated to SETTLEMENT, not the contractual due date. The scheduled date is "
            "kept on every row of the detail sheet.",
        ],
        notes={"Every event":
               "One row per underlying event -- every coupon, every maturity AND every auction "
               "settlement -- so any figure on the monthly sheet can be traced on both sides. "
               "A PLANNED auction is BB's calendar target, not a settled amount.",
               "Category summary":
               "Each product's own inflow, outflow and net over the horizon. Net is blank where "
               "BB has not published auctions for part of the window."},
    )
    return Response(content=body, media_type=XLSX_MEDIA, headers={
        "Content-Disposition": f'attachment; filename="{filename("bd_gsec_schedule", str(p["years"]) + "y", p["from"], p["to"])}"'})


@router.get("/forecast/export")
def export_forecast(days: int = Query(None, ge=1, le=400),
                    date_from: str = Query(None), date_to: str = Query(None)):
    from .export_logic import build_workbook, filename
    from .liquidity_logic import liquidity_ladder
    session = get_session()
    try:
        p = liquidity_ladder(session, days=days, date_from=date_from, date_to=date_to)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    finally:
        session.close()

    COVER = {"complete": "complete", "awaiting_publication": "not published yet",
             "future": "BB has not acted yet", "no_data": "no data"}
    ladder = [{
        "Date": d["date"], "Day": d["weekday"],
        "New Injection (BB lends)": d["omo_new_inflow_crore"] if d["omo_complete"] else None,
        "New Absorption (SDF taken)": d["omo_new_outflow_crore"] if d["omo_complete"] else None,
        "Maturing In (SDF returns)": d["omo_return_crore"] if d["omo_known"] else None,
        "Maturing Out (banks repay)": d["omo_repay_crore"] if d["omo_known"] else None,
        "OMO Net Roll-off": d["omo_roll_net_crore"] if d["omo_known"] else None,
        "OMO Net Flow": d["omo_net_crore"] if d["omo_known"] else None,
        "Govt Inflow (coupon + maturity + buyback)": d["govt_inflow_crore"],
        "Auction Outflow": d["auction_out_crore"],
        "Net": d["net_crore"], "Cumulative Net": d["cum_net_crore"],
        "OMO Coverage": COVER.get(d["omo_coverage"], d["omo_coverage"]),
        "Net Basis": "full liquidity net" if d["omo_complete"] else "roll-off only",
        "Flows Confirmed": "yes" if d["flows_confirmed"] else "no",
    } for d in p["days"]]

    items = [{
        "Date": d["date"], "Day": d["weekday"], "Leg": leg,
        "Instrument": i["instrument"],
        "Original Direction": i["direction"],
        "Effect That Day": "Inflow (cash to banks)" if i["liquidity_effect"] == "INFLOW"
                           else "Outflow (cash to BB)",
        "Amount (crore)": i["crore"],
    } for d in p["days"]
      for leg, src in (("Dealt", d["omo_new_items"]), ("Maturing", d["omo_items"]))
      for i in src]

    body = build_workbook(
        "Bangladesh Known Liquidity Ladder",
        [("Daily ladder", ladder), ("OMO operations by product", items)],
        facts=[("Window", f"{p['from']} to {p['to']}"), ("Unit", "BDT crore"),
               ("As of", p["as_of"]), ("OMO data from", p["omo_data_from"]),
               ("OMO operations published to", p["omo_dealt_to"]),
               ("OMO maturities known to", p["omo_data_to"]),
               ("Auction calendar published to", p["auction_horizon"]),
               ("Source", "Bangladesh Bank — OMO press releases, auction calendar, GSOM")],
        caveats=[
            "Every OMO tranche moves liquidity TWICE, with opposite signs: on its deal date "
            "(a new repo injects; a new SDF absorbs) and again at maturity (the repo is repaid, "
            "so cash leaves; the SDF is returned, so cash arrives).",
            f"Both legs are known only up to {p['omo_dealt_to']}, the last published OMO press "
            "release. After that the 'Net Basis' column reads 'roll-off only': the maturity leg "
            "is real but BB's fresh operations for that day are not known, so the Net is NOT a "
            "liquidity net. Forward days can never have it — those operations react to this "
            "ladder.",
            f"OMO columns are BLANK before {p['omo_data_from']} because there is no OMO data "
            "that far back. Blank means unknown, not that BB ran no operations.",
            f"Auction outflows after {p['auction_horizon']} are missing from Net, because BB "
            "has not published the calendar. Net on those days overstates liquidity.",
        ],
    )
    return Response(content=body, media_type=XLSX_MEDIA, headers={
        "Content-Disposition": f'attachment; filename="{filename("bd_liquidity_ladder", p["from"], p["to"])}"'})
