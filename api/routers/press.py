"""What Bangladesh Bank announced, and what it means for our data.

The listing is stored by the daily fetch (see fetchers/press.py). This serves
it back with a summary that is COMPUTED, never written: counts by category,
the latest release of each kind that matters to the desk, and — the part worth
having — which announcements our own data does not yet reflect.

No model is involved. The categories come from BB's own title text and the
"what this means" lines come from comparing the listing against the tables we
hold. A summary that paraphrased BB would be a new source of error sitting in
front of the real one.
"""
import datetime

from fastapi import APIRouter, Query
from sqlalchemy import text

from db import get_session

router = APIRouter()

# Categories the desk acts on, in the order it reads them.
_HEADLINE = ("BUYBACK", "AUCTION_NOTICE", "TBILL_RESULT", "TBOND_RESULT",
             "BGIIB", "OMO", "POLICY", "FX", "SUKUK", "OTHER")

_LABELS = {
    "BUYBACK":        "Bond buyback",
    "AUCTION_NOTICE": "Auction notice",
    "TBILL_RESULT":   "T-Bill auction result",
    "TBOND_RESULT":   "T-Bond auction result",
    "BGIIB":          "Islamic window (BGIIB)",
    "SUKUK":          "Sukuk",
    "OMO":            "Open market operations",
    "POLICY":         "Policy rate",
    "FX":             "FX / remittance",
    "OTHER":          "Other",
}


@router.get("")
def get_press(days: int = Query(60, ge=1, le=400), limit: int = Query(300, ge=1, le=1000)):
    """BB's press releases, newest first, with a computed summary."""
    session = get_session()
    try:
        today = datetime.date.today()
        since = today - datetime.timedelta(days=days)
        rows = session.execute(text("""
            SELECT serial, published_date, subject_date, title, url, category, isin
            FROM press_releases
            WHERE published_date >= :since
            ORDER BY published_date DESC, serial DESC
            LIMIT :limit
        """), {"since": str(since), "limit": limit}).fetchall()
        releases = [dict(r._mapping) for r in rows]

        # One line per release from figures we hold. Updates the dicts in
        # place, so latest_by_category (same objects) carries it too.
        from .press_logic import build_headlines
        try:
            heads = build_headlines(session, releases)
        except Exception:
            session.rollback()       # a failed query must not take the listing down
            heads = {}
        for r in releases:
            h = heads.get(r["serial"]) or {}
            r["headline"] = h.get("headline")
            r["headline_basis"] = h.get("headline_basis")

        week = today - datetime.timedelta(days=7)
        by_cat, latest = {}, {}
        for r in releases:
            c = r["category"] or "OTHER"
            pub = r["published_date"]
            if hasattr(pub, "isoformat"):
                pub_d = pub
            else:
                try:
                    pub_d = datetime.date.fromisoformat(str(pub)[:10])
                except ValueError:
                    pub_d = None
            b = by_cat.setdefault(c, {"category": c, "label": _LABELS.get(c, c),
                                      "total": 0, "last_7_days": 0})
            b["total"] += 1
            if pub_d and pub_d >= week:
                b["last_7_days"] += 1
            if c not in latest:
                latest[c] = r

        # What the listing says we should hold, against what we do hold. This
        # is the only part of a "news summary" worth automating: BB announced
        # its first bond buyback twice and nothing in this system reacted.
        follow_ups = []
        bb = session.execute(text(
            "SELECT COUNT(*) FROM press_releases WHERE category = 'BUYBACK' "
            "AND LOWER(title) NOT LIKE '%notice%'")).scalar() or 0
        bb_events = session.execute(text(
            "SELECT COUNT(*) FROM buyback_events")).scalar() or 0
        if bb > bb_events:
            follow_ups.append({
                "severity": "defect",
                "text": f"{bb} buyback result release(s) announced and {bb_events} buyback "
                        f"event(s) recorded — cash moved on a day the ladder does not know "
                        f"about."})
        # The Islamic window is parsed now, so this is a real gap check rather
        # than a standing notice: it must only speak when a release has no
        # stored auction. Left as written, it kept announcing a coverage gap
        # that had been closed — a banner that is wrong is worse than none.
        # BGIIB only: a Sukuk release never has a bgiib_auctions row (it has its own table and its own check in validate.py), and
        # counting two of them told the desk to act on 3 releases when one was short, and that one is BB's: it lists the 10-Nov
        # result and never served the PDF, which the Doctor proved and recorded.
        try:
            holes = {str(r[0])[:10] for r in session.execute(text("SELECT absent_date FROM data_absences WHERE dataset = 'bgiib'"))}
        except Exception:
            session.rollback()
            holes = set()
        missing = [str(r[0] or r[1])[:10] for r in session.execute(text("""
            SELECT p.subject_date, p.published_date FROM press_releases p
            WHERE p.category = 'BGIIB'
              AND LOWER(p.title) NOT LIKE '%notice%'
              AND NOT EXISTS (SELECT 1 FROM bgiib_auctions b
                              WHERE b.source_serial = p.serial OR b.auction_date = p.subject_date)
            ORDER BY p.published_date
        """)).fetchall()]
        ours, theirs = [d for d in missing if d not in holes], [d for d in missing if d in holes]
        if ours:
            follow_ups.append({
                "severity": "defect",
                "text": f"{len(ours)} BGIIB result(s) have no stored auction figures ({', '.join(ours)}), so "
                        f"those weeks are missing from the BGIIB series."})
        if theirs:
            follow_ups.append({
                "severity": "gap",
                "text": f"BB lists the BGIIB result of {', '.join(theirs)} but has never served its PDF, so that week is missing "
                        f"from the BGIIB series. It is recorded as BB's gap and nothing needs doing."})

        return {
            "as_of": str(today),
            "window_days": days,
            "count": len(releases),
            "by_category": [by_cat[c] for c in _HEADLINE if c in by_cat],
            "latest_by_category": {c: latest[c] for c in _HEADLINE if c in latest},
            "follow_ups": follow_ups,
            "releases": releases,
        }
    finally:
        session.close()
