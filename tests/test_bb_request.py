"""BB's F5 challenge must not stop a refresh from a data-centre address (GitHub's runners): one headless Chrome visit clears it
and its cookies let the plain requests through (verified from a GitHub runner, 7-Dec-2026). On the desk PC the plain request
already works, so no browser may start there."""
import os
import re
import sys
import types

import pytest

from fetchers import bb_session as B

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHALLENGE = "<html>Please enable JavaScript to view the page content. Your support ID is: 123</html>"
PAGE = "<html><table><tr><td>EUR</td></tr></table></html>"


class _Resp:
    def __init__(self, text):
        self.text, self.status_code, self.content = text, 200, text.encode()


def _fake_curl(monkeypatch, answer):
    """answer(session_has_cookies) -> page text. Records every request."""
    calls = []

    class Session:
        def __init__(self, impersonate=None):
            self.headers, self.jar = {}, {}
            self.cookies = types.SimpleNamespace(set=lambda k, v, domain=None: self.jar.__setitem__(k, v))

        def get(self, url, timeout=None):
            calls.append(("GET", url, bool(self.jar)))
            return _Resp(answer(bool(self.jar)))

        def post(self, url, data=None, timeout=None):
            calls.append(("POST", url, bool(self.jar)))
            return _Resp(answer(bool(self.jar)))

    mod = types.ModuleType("curl_cffi.requests")
    mod.Session = Session
    pkg = types.ModuleType("curl_cffi")
    pkg.requests = mod
    monkeypatch.setitem(sys.modules, "curl_cffi", pkg)
    monkeypatch.setitem(sys.modules, "curl_cffi.requests", mod)
    monkeypatch.setattr(B, "_HOP_COOKIES", {})
    return calls


def test_on_the_pc_a_plain_request_is_enough_and_no_browser_starts(monkeypatch):
    calls = _fake_curl(monkeypatch, lambda has: PAGE)
    monkeypatch.setattr(B, "get_f5_cookies", lambda url: pytest.fail("Chrome must not start when BB lets the request through"))
    assert B.bb_request("https://www.bb.org.bd/x").text == PAGE and len(calls) == 1


def test_a_challenged_address_clears_once_and_reuses_the_cookies_for_gets_and_posts(monkeypatch):
    calls = _fake_curl(monkeypatch, lambda has: PAGE if has else CHALLENGE)
    hops = []
    monkeypatch.setattr(B, "get_f5_cookies", lambda url: hops.append(url) or ({"TS01": "x"}, "UA"))
    assert B.bb_request("https://www.bb.org.bd/a").text == PAGE
    assert B.bb_request("https://www.bb.org.bd/b", data={"date_picker": "November, 2026"}).text == PAGE
    assert len(hops) == 1, "one Chrome visit per run, not one per page"
    assert ("POST", "https://www.bb.org.bd/b", True) in calls


def test_when_the_challenge_cannot_be_cleared_the_blocked_page_is_returned_for_the_caller_to_report(monkeypatch):
    _fake_curl(monkeypatch, lambda has: CHALLENGE)

    def boom(url):
        raise RuntimeError("F5 did not clear")
    monkeypatch.setattr(B, "get_f5_cookies", boom)
    assert B.bb_request("https://www.bb.org.bd/a").text == CHALLENGE


def test_no_such_file_and_a_small_file_are_answers_not_a_challenge(monkeypatch):
    # BB's 404 page is short, so asking for a release number BB never used read as "blocked" and started Chrome on it.
    _fake_curl(monkeypatch, lambda has: "<html>404 Page Not Found</html>")
    monkeypatch.setattr(B, "get_f5_cookies", lambda url: pytest.fail("no browser for a file that does not exist"))
    monkeypatch.setattr(_Resp, "__init__", lambda self, t: self.__dict__.update(text=t, status_code=404, content=t.encode()))
    assert B.bb_request("https://www.bb.org.bd/mediaroom/press_release/press/pr14002_20260401.pdf").status_code == 404
    monkeypatch.setattr(_Resp, "__init__", lambda self, t: self.__dict__.update(text="%PDF-1.7 short", status_code=200, content=b"%PDF-1.7 short"))
    assert B.bb_request("https://www.bb.org.bd/mediaroom/press_release/press/pr14002_20260401.pdf").content[:4] == b"%PDF"


def test_the_challenge_for_a_pdf_is_cleared_on_a_page_not_on_the_pdf(monkeypatch):
    _fake_curl(monkeypatch, lambda has: PAGE if has else CHALLENGE)
    hops = []
    monkeypatch.setattr(B, "get_f5_cookies", lambda url: hops.append(url) or ({"TS01": "x"}, "UA"))
    B.bb_request("https://www.bb.org.bd/mediaroom/press_release/press/pr14002_20260401.pdf")
    assert hops == ["https://www.bb.org.bd/en/index.php/mediaroom/press_release"], "a PDF has no table to wait for"


def test_the_fetchers_that_github_could_not_read_all_go_through_bb_request():
    """exchange rates, interbank FX, repo, monetary and circulars failed (holidays has its own browser fallback, headless now) on every GitHub run: each was a plain
    request with no way past the challenge."""
    for f in ("fxrates", "interbank_repo", "interbank_fx", "monetary", "circulars"):
        src = open(os.path.join(_ROOT, "fetchers", f + ".py"), encoding="utf-8").read()
        assert "bb_request(" in src, f
        assert not re.search(r"\b(creq|cr|session)\.(get|post)\(", src), f"{f}: a plain request that cannot clear the challenge"
