"""A desk entry exists to be seen NOW: the desk reads the cut-off at the auction and BB prints it a day later.
The site caches API data for 5 minutes and pages for 5 more, and a saved mark used to wait that out ("I put
the entry and it is not on the yield curve"). Every write route must expire the cache, and every API read must
carry the tag it expires."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def test_every_desk_write_route_expires_the_cache_on_success():
    for rel in ("frontend/app/api/desk/mark/route.ts", "frontend/app/api/desk/buyback/route.ts"):
        src = _read(rel)
        assert 'revalidateTag("api", { expire: 0 })' in src, f"{rel} must expire the cache after a stored entry"
        assert src.index("if (r.ok)") < src.index('revalidateTag("api"'), f"{rel}: only a stored entry may expire it"


def test_api_reads_carry_the_tag_the_write_routes_expire():
    # Since 09-Dec-2026 (audit A1-01) every API read is uncached, which satisfies this more strongly than a tag: there is
    # nothing for a saved mark to wait out. A cached read must still carry the tag the write routes expire.
    api = _read("frontend/lib/api.ts")
    assert 'tags: ["api"]' in api or 'await fetch(url.toString(), { cache: "no-store" })' in api


def test_what_the_desk_types_is_never_served_from_a_cache():
    """Entries can arrive from another device or straight to the API, where no route handler of ours runs to
    expire anything. So the reads of desk data are uncached and the pages that draw them render per request."""
    api = _read("frontend/lib/api.ts")
    for call in ('"/api/yields/curve/provisional", undefined, true', "/api/desk/marks?days=${days}`, undefined, true",
                 "cum_from: cumFrom } : { date }, true"):
        assert call in api, f"{call} must be a fresh (uncached) read"
    for rel in ("frontend/app/yields/page.tsx", "frontend/app/page.tsx", "frontend/app/drilldown/page.tsx"):
        assert "export const revalidate = 0;" in _read(rel), f"{rel} draws desk entries, so it cannot be a cached page"
