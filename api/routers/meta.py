import datetime
from fastapi import APIRouter, Query
from sqlalchemy import text
from db import get_session

router = APIRouter()

# Datasets BB publishes every working day → "current" means we hold the last
# working day's data. Event datasets (auctions) only exist on
# the days BB actually transacts, so "current" means the job has *checked*
# recently — there may simply be nothing newer to fetch.
# The refresh runs HOURLY (cloud clock + the desk PC; full refreshes 3x/day), every day; missing ~14 of them means
# the automation is broken, not that Bangladesh Bank published nothing.
RUN_STALE_HOURS = 14

# The same series validate.py judges by date (freshness_logic.DAILY_KEYS, guarded by a test), plus our own computed ladder.
# OMO is one of them: BB operates every working day, and calling it "an event" here let this panel say Current for a
# stopped OMO feed while the integrity check was reporting it (audit A1-09).
_DAILY_SERIES = {"callmoney", "refrate", "secondary", "flows",
                 "fxmarket", "fxrates", "repo", "omo"}
_EVENT_SERIES = {"yields", "fx"}             # auctions / FX interventions — not daily
# (securities is master data → treated like an event series: fresh if checked)


def _last_working_day(today: datetime.date, closed=frozenset(), open_days=frozenset()) -> datetime.date:
    from .freshness_logic import previous_working_day
    return previous_working_day(today, closed, open_days)


def _run_facts(key: str, runs: dict) -> dict:
    from .status_logic import for_dataset            # lazy: tests import this module top-level
    return for_dataset(key, runs)


def _event_current(last_ok_run, checked_recently: bool, hours: float = 14.0) -> bool:
    """An event series is current when its step last READ its page (an ok step_runs row) within `hours`; a step that
    has never reported falls back to 'a run happened recently'."""
    if not last_ok_run:
        return checked_recently
    return _hours_since(datetime.datetime.fromisoformat(str(last_ok_run)[:19])) < hours


def _hours_since(ts) -> float:
    if ts is None:
        return float("inf")
    return (datetime.datetime.utcnow() - ts).total_seconds() / 3600.0


# dataset key -> (table, ingest-timestamp column, data-date column | None, label)
_SOURCES = {
    "yields":     ("primary_yield_snapshots", "ingested_utc",    "auction_date",    "Treasury Yields"),
    "omo":        ("omo_transactions",        "ingested_utc",    "transaction_date","OMO Operations"),
    "callmoney":  ("call_money_rates",        "ingested_utc",    "trade_date",      "Call Money"),
    "fx":         ("fx_auction_results",      "ingested_utc",    "auction_date",    "FX Auctions"),
    "refrate":    ("ref_rates",               "ingested_utc",    "trade_date",      "Reference Rates"),
    "secondary":  ("mtm_snapshots",           "ingested_utc",    "settlement_date", "Secondary (GSOM)"),
    "securities": ("securities",              "last_updated_utc", None,             "Securities Master"),
    "flows":      ("daily_net_flow",          "computed_utc",    "flow_date",       "Cash Flows"),
    "fxmarket":   ("interbank_fx",           "ingested_utc",    "trade_date",      "Interbank FX"),
    "fxrates":    ("fx_rates_daily",         "ingested_utc",    "rate_date",       "Exchange Rates"),
    "repo":       ("interbank_repo",         "ingested_utc",    "trade_date",      "Interbank Repo"),
}


@router.get("/freshness")
def get_freshness():
    """Max ingest/compute timestamp per dataset (legacy shape: {key: iso})."""
    session = get_session()
    out: dict = {}
    try:
        # ONE round trip, as get_status does: nearly every page asks for this, and eleven sequential
        # queries to a database a network hop away made each of those pages wait ~3.6 s.
        union = " UNION ALL ".join(
            f"SELECT '{k}' AS k, CAST(MAX({c}) AS TEXT) AS ts FROM {t}"                # noqa: S608
            for k, (t, c, _d, _l) in _SOURCES.items())
        got = dict(session.execute(text(union)).fetchall())
        for key in _SOURCES:
            out[key] = datetime.datetime.fromisoformat(got[key]).isoformat() if got.get(key) else None
        return out
    finally:
        session.close()


def _waiting_items(session) -> list:
    """Open "waiting on Bangladesh Bank" items, with how long we have waited.

    These are NOT defects in our data: BB simply has not published yet, so they
    never fail a build. They are surfaced anyway — with an age — because the
    difference between BB being a day late and BB having stopped publishing is
    exactly the age, and the consequence (a missing auction calendar means the
    cash-flow ladder has no outflow for those auctions) is real either way.
    """
    try:
        rows = session.execute(text(
            "SELECT table_name, message, first_seen, occurrences FROM data_issues "
            "WHERE resolved_at IS NULL AND severity = 'waiting' "
            "ORDER BY first_seen")).fetchall()
    except Exception:
        return []                       # ledger table not created yet
    out = []
    now = datetime.datetime.utcnow()
    for table_name, message, first_seen, occurrences in rows:
        age_h = _hours_since(first_seen)
        out.append({
            "table": table_name, "message": message,
            "since": first_seen.isoformat() if first_seen is not None else None,
            "age_days": int(age_h // 24) if age_h != float("inf") else None,
            "occurrences": occurrences,
        })
    return out


def _notice_items(session) -> list:
    """Open "BB changed the shape of a page" items, with how long ago.

    A third kind, and it needs its own treatment. Not a defect: columns are
    read by header text, so a reworded header or an inserted column does not
    corrupt a figure. Not waiting on BB either: somebody should look at it.
    Shown in its own colour so neither of the other two meanings is diluted.
    """
    try:
        rows = session.execute(text(
            "SELECT table_name, message, first_seen, occurrences FROM data_issues "
            "WHERE resolved_at IS NULL AND severity = 'notice' "
            "ORDER BY first_seen")).fetchall()
    except Exception:
        return []
    out = []
    for table_name, message, first_seen, occurrences in rows:
        age_h = _hours_since(first_seen)
        out.append({
            "table": table_name, "message": message,
            "since": first_seen.isoformat() if first_seen is not None else None,
            "age_days": int(age_h // 24) if age_h != float("inf") else None,
            "occurrences": occurrences,
        })
    return out


def _bb_outage(data_health, run_age_hours):
    """{state, probed_utc} if the last refresh found BB's site down, else None."""
    if not isinstance(data_health, dict):
        return None
    st = data_health.get("bb_status")
    if not isinstance(st, dict) or st.get("state") not in ("maintenance", "partial"):
        return None
    if run_age_hours is None or run_age_hours >= 36:
        return None
    return {"state": st["state"], "probed_utc": st.get("probed_utc")}


@router.get("/status")
def get_status():
    """
    Rich freshness for the 'Updated' panel: per dataset the last ingest time,
    the latest data date, and row count — plus the last refresh-run time so the
    UI can honestly show 'auto-refreshed, last run X' rather than 'live'.
    """
    session = get_session()
    try:
        # ── When did the refresh job last RUN (regardless of whether data changed)? ──
        last_run = None
        last_run_dt = None
        last_errors = []
        data_health = None
        import json
        try:
            row = session.execute(text(
                "SELECT run_utc, errors, quality FROM pipeline_runs ORDER BY run_utc DESC LIMIT 1"
            )).fetchone()
            if row:
                last_run_dt = row[0]
                last_run = row[0].isoformat() if row[0] is not None else None
                if row[1]:
                    try: last_errors = json.loads(row[1])
                    except Exception: last_errors = []
                if row[2]:
                    try: data_health = json.loads(row[2])
                    except Exception: data_health = None
        except Exception:
            # quality column or pipeline_runs may not exist yet
            try:
                row = session.execute(text("SELECT run_utc FROM pipeline_runs ORDER BY run_utc DESC LIMIT 1")).fetchone()
                if row:
                    last_run_dt = row[0]
                    last_run = row[0].isoformat() if row[0] is not None else None
            except Exception:
                pass

        # Errors shown as 'what the last run hit' come from the step ledger, PC-first: GitHub's runs are blocked by BB's
        # firewall and their errors described the backup, not the desk's data.
        from .status_logic import current_problems
        _problems = current_problems(session)
        if _problems is not None:
            last_errors = _problems

        from .freshness_logic import dhaka_today, load_calendar
        today = dhaka_today()
        try:
            _closed, _open = load_calendar(session)
        except Exception:
            session.rollback()   # a failed read must not abort the rest of this status query
            _closed, _open = frozenset(), frozenset()   # calendar unreadable: fall back to the weekend-only rule
        lwd = _last_working_day(today, _closed, _open)
        checked_recently = _hours_since(last_run_dt) < 14   # ≥1 of the 3 daily runs landed

        # ── Per-dataset freshness, cadence-aware ──────────────────────────────
        datasets = {}
        # ONE round trip for every dataset (UNION ALL), not one each: the database is a network hop away and
        # sequential queries made this endpoint take ~9 s. Values come back as text and are parsed here, so
        # the output is the same as when each was read natively.
        union = " UNION ALL ".join(
            f"SELECT '{k}' AS k, CAST(MAX({c}) AS TEXT) AS ing, COUNT(*) AS n, "  # noqa: S608
            f"CAST({'MAX(' + d + ')' if d else 'NULL'} AS TEXT) AS d FROM {t}"
            for k, (t, c, d, _l) in _SOURCES.items())
        got = {r[0]: r[1:] for r in session.execute(text(union)).fetchall()}
        from .status_logic import last_runs
        runs = last_runs(session)
        for key, (table, col, datecol, label) in _SOURCES.items():
            ing_t, n, d_t = got[key]
            ing = datetime.datetime.fromisoformat(ing_t) if ing_t else None
            latest_d = datetime.date.fromisoformat(d_t[:10]) if (datecol and d_t) else None
            latest = str(latest_d) if latest_d is not None else None

            # "current" = up to date for what BB has actually published.
            if key in _DAILY_SERIES:
                # daily series: current iff we hold at least the last working day
                from .freshness_logic import required_date
                current = latest_d is not None and latest_d >= required_date(key, today, _closed, _open)
            else:
                # event/master series: nothing is "due" daily — current iff the job READ its page recently (so anything
                # published would be captured). 'A run happened' is not that: on 08/09-Dec every run read nothing for
                # ~30 h and these rows stayed green beside a reads defect (audit A1-02). The step's last ok read decides
                # when the ledger has one; a step that has never reported keeps the old run-based rule.
                current = _event_current(_run_facts(key, runs).get("last_ok_run"), checked_recently)

            datasets[key] = {
                **_run_facts(key, runs),
                "label": label,
                "ingested": ing.isoformat() if ing is not None else None,
                "latest_data": latest,
                "rows": n,
                "current": bool(current),
                "kind": "daily" if key in _DAILY_SERIES else "event",
            }

        # data_health is the verdict RECORDED BY THE LAST RUN — when the pipeline
        # dies it freezes, and the UI kept presenting that frozen opinion as
        # current (Sep-2026: a five-day-old "32 issues" banner while the real
        # state was "nothing has run at all"). Always ship its age so the page
        # can lead with the outage instead of the stale detail.
        run_age = _hours_since(last_run_dt)
        return {"datasets": datasets, "last_run": last_run, "last_run_errors": last_errors,
                "data_health": data_health, "cadence": "Refreshed hourly from BB",
                "checked_recently": checked_recently,
                "pipeline_alive": bool(run_age < RUN_STALE_HOURS),
                "run_age_hours": None if run_age == float("inf") else round(run_age, 1),
                "health_as_of": last_run,
                "health_stale": bool(data_health is not None and run_age >= RUN_STALE_HOURS),
                "waiting": _waiting_items(session),
                "notices": _notice_items(session),
                # Escalated findings, named separately from the rest of
                # data_health: the whole lesson of the eleven-day outage is that
                # a finding which reads like every other finding gets scrolled
                # past. The site leads with these.
                "escalations": [i for i in ((data_health or {}).get("issues") or [])
                                if "ESCALATED" in i],
                # Is Bangladesh Bank's own website down? Recorded by every refresh
                # (fetchers/bb_health.py) in the run's quality JSON. Read here
                # rather than imported: the API deploys rooted at api/ and cannot
                # import engines/, so this mirrors engines/bb_outage.py's rule -
                # a probe older than 36h describes a world that may have changed.
                "bb_outage": _bb_outage(data_health, run_age),
                "as_of": str(today), "last_working_day": str(lwd)}
    finally:
        session.close()


@router.get("/guardian")
def get_guardian(limit: int = Query(40, ge=1, le=500)):
    """The issue ledger: what is open, what was resolved, what was auto-repaired.

    `integrity_check()` only ever answers "what is wrong now" and is overwritten
    each run. This is the memory behind it — every problem with a first-seen
    date, an age and how long it took to clear — because age is what separates
    "Bangladesh Bank is a day late" from "Bangladesh Bank has stopped
    publishing", and a fault that keeps coming back from one that happened once.
    """
    from .doctor_logic import doctor_sentence
    session = get_session()
    now = datetime.datetime.utcnow()
    try:
        def _rows(sql, **p):
            try:
                return session.execute(text(sql), p).fetchall()
            except Exception:
                return []          # ledger tables not created yet

        def _age(ts):
            h = _hours_since(ts)
            return None if h == float("inf") else round(h, 1)

        open_rows = []
        for r in _rows("SELECT fingerprint, table_name, severity, message, first_seen, "
                       "last_seen, occurrences FROM data_issues WHERE resolved_at IS NULL"):
            open_rows.append({
                "fingerprint": r[0], "table": r[1], "severity": r[2], "message": r[3],
                "first_seen": r[4].isoformat() if r[4] else None,
                "last_seen": r[5].isoformat() if r[5] else None,
                "occurrences": r[6], "age_hours": _age(r[4]),
            })
        # defects first, then longest-standing
        open_rows.sort(key=lambda x: (x["severity"] != "defect", -(x["age_hours"] or 0)))

        resolved = [{
            "table": r[0], "severity": r[1], "message": r[2],
            "first_seen": r[3].isoformat() if r[3] else None,
            "resolved_at": r[4].isoformat() if r[4] else None,
            "resolution": r[5], "occurrences": r[6],
        } for r in _rows(
            "SELECT table_name, severity, message, first_seen, resolved_at, resolution, occurrences "
            "FROM data_issues WHERE resolved_at IS NOT NULL ORDER BY resolved_at DESC LIMIT :n",
            n=limit)]

        repairs = [{
            "changed_utc": r[0].isoformat() if r[0] else None,
            "change_class": r[1], "detail": doctor_sentence(r[1], r[2], r[3]),
        } for r in _rows("SELECT changed_utc, change_class, detail, id FROM data_changes "
                         "ORDER BY changed_utc DESC LIMIT :n", n=limit)]

        return {
            "as_of": now.isoformat(),
            "open": open_rows,
            "open_defects": sum(1 for r in open_rows if r["severity"] == "defect"),
            "open_waiting": sum(1 for r in open_rows if r["severity"] == "waiting"),
            # the lists stop at `limit`; the page's counts must not ("Resolved 40" was the limit, not the number)
            "resolved_total": next((r[0] for r in _rows("SELECT COUNT(*) FROM data_issues WHERE resolved_at IS NOT NULL")), None),
            "repairs_total": next((r[0] for r in _rows("SELECT COUNT(*) FROM data_changes")), None),
            "resolved": resolved,
            "repairs": repairs,
        }
    finally:
        session.close()
