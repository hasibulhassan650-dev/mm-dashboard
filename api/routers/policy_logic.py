"""When the corridor BB shows today took effect.

BB's homepage box states the rates but not since when, and its own "last update" is older than the rates (15-Feb-2026 beside the
cut of 2-Aug-2026). The day WE first read the new rates (9-Aug) was shown as "eff. 09 Aug 26". The date is in the MPD circular."""
from typing import Dict, Iterable, Optional

_LEGS = ("repo", "slf", "sdf")


def effective_from(circulars: Iterable[Dict], live: Dict) -> Optional[str]:
    """The date of the newest circular, when it set exactly the rates BB shows now. None when it did not: the corridor has then
    changed and the circular is not on record, so since when is not known."""
    rows = sorted((r for r in circulars if r.get("effective_date")), key=lambda r: str(r["effective_date"]))
    if not rows or any(live.get(k) is None or rows[-1].get(k) is None for k in _LEGS):
        return None
    same = all(abs(float(rows[-1][k]) - float(live[k])) < 0.005 for k in _LEGS)
    return str(rows[-1]["effective_date"])[:10] if same else None
