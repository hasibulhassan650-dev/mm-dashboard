"""A call that failed, a session that ended and a wrong password are three different facts, and the site must say which.

Audit A4-07/08/09: eight getters turned a failed call into an empty payload, so "the service is down" read as "no auctions",
"nothing matures" or "no forecast"; every failed sign-in was "Incorrect password"; and an expired session's desk entry was
redirected to the login page, whose HTTP 200 the form reported as "recorded".
"""
import pathlib
import re

import pytest

from tests.ts_run import run_ts

FRONT = pathlib.Path(__file__).resolve().parent.parent / "frontend"


def src(rel):
    return (FRONT / rel).read_text(encoding="utf-8")


# ---- a failed call ----

def test_no_getter_turns_a_failed_call_into_an_empty_answer():
    """Allowed to catch: those whose fallback says so itself (null, or unreachable / all-null that the page prints as unknown)."""
    api = src("lib/api.ts")
    api = api[api.index("export const api = {"):]
    api = api[:api.index("\n};")]
    fallbacks = re.findall(r"catch\s*\{\s*return\s+([^;]+);", api)
    allowed = {"null", "EMPTY_FRESHNESS"}
    odd = [f for f in fallbacks if f not in allowed and "unreachable: true" not in f]
    assert not odd, f"a failed call is returned as data: {odd}"
    assert len(fallbacks) == len(re.findall(r"\bcatch\b", api)), "a catch this test cannot read"


def test_a_page_names_the_source_that_failed():
    for page, source in {"app/auction-data/page.tsx": "auction data", "app/auctions/page.tsx": "auction list",
                         "app/schedule/page.tsx": "redemption and coupon schedule", "app/omo/page.tsx": "OMO maturity ladder",
                         "app/research/page.tsx": "forecasts"}.items():
        s = src(page)
        assert f'.soft("{source}"' in s and "<Unavailable" in s, page
    for f in FRONT.glob("app/**/page.tsx"):
        assert "deployed yet" not in f.read_text(encoding="utf-8") and "API project redeployed" not in f.read_text(encoding="utf-8"), (
            f"{f.name}: a reader at a desk cannot act on a deployment note")


def test_the_explorer_and_the_freshness_badge_admit_a_failure():
    ex = src("components/terminal/AuctionExplorer.tsx")
    assert "setFailed(true)" in ex and "!loading && !failed && (" in ex, "'No auctions in this window' shown for a failed call"
    assert "Update time unknown" in src("components/Freshness.tsx"), "the badge vanished, which reads as nothing to worry about"


def test_a_stored_warning_prints_dates_like_the_rest_of_the_site():
    assert run_ts("lib/format", "T.datesIn('result (held 2026-11-10) never served')") == "result (held 10 Nov 26) never served"
    assert run_ts("lib/format", "T.datesIn('seen 2026-11-10T03:21:00Z')") == "seen 2026-11-10T03:21:00Z"


# ---- signing in ----

@pytest.mark.parametrize("asked,goes", [
    ("/callmoney?range=3M", "/callmoney?range=3M"),
    ("/omo#ladder", "/omo#ladder"),
    ("", "/"), ("callmoney", "/"),
    ("//evil.example/x", "/"), ("/\\evil.example", "/"), ("/\t/evil.example", "/"), ("/.//evil.example", "/"),
    ("https://evil.example", "/"), ("javascript:alert(1)", "/"),
    ("/login", "/"), ("/api/desk/ping", "/"),
])
def test_after_signing_in_the_reader_returns_to_the_page_asked_for_and_never_leaves_the_site(asked, goes):
    import json
    got = run_ts("lib/nextPath", f"T.nextPath('?next=' + encodeURIComponent({json.dumps(asked)}))")
    assert got == goes


def test_only_a_wrong_password_is_called_a_wrong_password():
    say = run_ts("lib/nextPath", "[401, 429, 500, null].map(T.signInError)")
    assert say[0] == "Incorrect password"
    assert "10 minutes" in say[1]
    assert all("ncorrect" not in s for s in say[1:]), say
    login = src("app/api/auth/login/route.ts")
    assert "429" in login and re.search(r"10 \* 60", login), "the lock-out is no longer ten minutes: correct signInError()"


_REQ = "new (require('next/server').NextRequest)"


def _gate(url, method="GET"):
    return run_ts("proxy", f"T.proxy({_REQ}('http://site.test{url}', {{ method: '{method}' }}))"
                           ".then(async (r) => ({ status: r.status, to: r.headers.get('location'), body: await r.text() }))")


def test_the_gate_remembers_the_page_and_refuses_an_api_call_with_401():
    r = _gate("/callmoney?range=3M&_rsc=abc12")
    assert r["status"] == 307 and r["to"] == "http://site.test/login?next=%2Fcallmoney%3Frange%3D3M"
    assert _gate("/")["to"] == "http://site.test/login"
    api = _gate("/api/desk/mark", "POST")
    assert api["status"] == 401 and api["to"] is None, "a redirected POST lands on the login page and gets its 200"
    assert '"ok":false' in api["body"]
    assert _gate("/login")["status"] == 200


def test_signing_out_drops_the_cookie():
    c = run_ts("app/api/auth/logout/route", "T.POST().then((r) => r.headers.get('set-cookie'))")
    from_login = re.search(r'AUTH_COOKIE = "([^"]+)"', src("lib/auth.ts")).group(1)
    assert c.startswith(f"{from_login}=;") and "Max-Age=0" in c
    assert 'fetch("/api/auth/logout", { method: "POST" })' in src("components/terminal/AppShell.tsx")


# ---- desk entries ----

def _desk(fetch):
    return run_ts("lib/deskPost", f"(globalThis.fetch = {fetch}, T.deskPost('/api/desk/mark', {{}}))")


def _res(status, body, redirected="false", url="http://site.test/api/desk/mark"):
    return (f"async () => ({{ status: {status}, ok: {'true' if status < 300 else 'false'}, redirected: {redirected}, url: '{url}', "
            f"json: async () => {body} }})")


def test_an_entry_is_recorded_only_when_the_api_says_so():
    assert _desk(_res(200, "({ ok: true, action: 'recorded' })")) == {"ok": True, "action": "recorded"}
    login_page = _desk(_res(200, "{ throw new SyntaxError('<!DOCTYPE') }", "true", "http://site.test/login"))
    assert login_page["ok"] is False and "expired" in login_page["text"], "the login page's 200 was announced as 'recorded'"
    assert _desk(_res(200, "{ throw new SyntaxError('html') }"))["ok"] is False
    assert _desk(_res(200, "({ ok: false, error: 'x' })")) == {"ok": False, "text": "x"}
    assert "expired" in _desk(_res(401, "({ ok: false })"))["text"]
    assert _desk(_res(422, "({ detail: [{ msg: 'cut-off must be below 25' }] })"))["text"] == "cut-off must be below 25"
    dropped = _desk("async () => { throw new Error('Failed to fetch') }")
    assert dropped["ok"] is False and "not known" in dropped["text"], "a dropped line may have stored it: do not claim either"


def test_both_desk_forms_use_it_and_the_api_confirms_every_entry():
    for f in ("DeskMarkForm", "DeskBuybackForm"):
        s = src(f"components/{f}.tsx")
        assert "await deskPost(" in s and "fetch(" not in s, f
    desk = (FRONT.parent / "api" / "routers" / "desk.py").read_text(encoding="utf-8")
    writes = re.findall(r"@router\.post\(\"(/(?:mark|buyback))\"", desk)
    assert writes and len(re.findall(r'"ok": True, "action"', desk)) >= len(writes), "deskPost() waits for ok + action"
