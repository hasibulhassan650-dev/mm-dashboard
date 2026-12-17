"""The F5 cookie capture must read BB's page through DevTools, never through the page's own JavaScript.

From 08-Dec-2026 (between 14:36 and 15:33 Dhaka) BB's pages broke WebDriver's in-page commands: every capture died in
its wait with "invalid argument: Unsupported locator strategy: null", on the PC and on GitHub's runner alike - GitHub's
run an hour earlier, on the same image and the same Chrome, had worked. Call money, OMO, treasury, reference rates,
reserves and remittance went unread on both machines for more than a day, and the FX-auction step, which swallowed the
same error, kept writing "FX OK | fetched 0" and an 'ok' ledger row. WebDriver's find/execute/cookie commands run
inside the page, so a page that overrides built-ins breaks them; the DevTools protocol asks the browser itself.

The fake browser below has WebDriver commands that RAISE (as BB's pages make them do) and DevTools commands that work.
Every test that passes here is a capture that would have worked on 08-Dec.
"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fetchers.bb_session as bbs

BROKEN = "BB's pages break WebDriver's in-page commands (08-Dec-2026): the capture must not depend on them"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/158.0.0.0 Safari/537.36"


class _Opts:
    def add_argument(self, *_):
        pass


class _BBPage:
    """A browser on one of BB's post-08-Dec pages."""
    page_source = "<html><body><table><tr><td>rates</td></tr></table></body></html>"
    reload_errors = 0                  # DevTools reads that fail first, as a document being replaced does

    def __init__(self, *a, **k):
        self.cdp = []

    def get(self, *_):
        pass

    def quit(self):
        pass

    # WebDriver's in-page commands: what BB's pages broke
    def find_elements(self, *_):
        raise AssertionError(BROKEN)

    find_element = find_elements

    def execute_script(self, *_):
        raise AssertionError(BROKEN)

    def get_cookies(self):
        raise AssertionError(BROKEN)

    # DevTools: answered by the browser, not the page
    def execute_cdp_cmd(self, cmd, params):
        self.cdp.append(cmd)
        if cmd == "DOM.getDocument":
            if type(self).reload_errors:
                type(self).reload_errors -= 1
                raise RuntimeError("Could not find node with given id")
            return {"root": {"nodeId": 1}}
        if cmd == "DOM.querySelector":
            return {"nodeId": 7 if params["selector"] == "table" else 0}
        if cmd == "Network.getCookies":
            assert params == {"urls": ["https://www.bb.org.bd/en/index.php/monetaryactivity/call_money_market"]}
            return {"cookies": [{"name": "TS01", "value": "x"}, {"name": "f5avr", "value": "y"}]}
        if cmd == "Runtime.evaluate":
            return {"result": {"type": "string", "value": UA}}
        raise AssertionError(f"unexpected DevTools command {cmd}")


class _PollingWait:
    """Polls the real condition, like selenium's WebDriverWait does."""
    def __init__(self, driver, timeout):
        self.driver = driver

    def until(self, cond):
        for _ in range(5):
            got = cond(self.driver)
            if got:
                return got
        raise TimeoutError("")


@pytest.fixture
def chrome(monkeypatch):
    uc = types.ModuleType("undetected_chromedriver")
    uc.ChromeOptions, uc.Chrome = _Opts, _BBPage
    ui = types.ModuleType("selenium.webdriver.support.ui")
    ui.WebDriverWait = _PollingWait
    for name in ("selenium", "selenium.webdriver", "selenium.webdriver.support"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "undetected_chromedriver", uc)
    monkeypatch.setitem(sys.modules, "selenium.webdriver.support.ui", ui)
    monkeypatch.setattr(bbs, "_precheck", lambda url: None)        # the network; never in tests
    monkeypatch.setattr(bbs, "_plain_pass", lambda url: False)   # also the network
    monkeypatch.setattr(bbs, "get_chrome_version", lambda: 158)
    monkeypatch.setattr("time.sleep", lambda *_: None)
    _BBPage.reload_errors = 0
    bbs.reset_f5_breaker()
    yield uc
    bbs.reset_f5_breaker()


URL = "https://www.bb.org.bd/en/index.php/monetaryactivity/call_money_market"


def test_capture_works_on_a_page_that_breaks_webdriver(chrome):
    cookies, ua = bbs.get_f5_cookies(URL, attempts=1)
    assert cookies == {"TS01": "x", "f5avr": "y"}
    assert ua == UA, "the replay must present the agent the cookies were issued to (same as navigator.userAgent)"
    assert bbs._F5_EXHAUSTED == 0


def test_a_page_read_error_while_the_challenge_reloads_is_polled_again(chrome):
    """The F5 challenge replaces the document; a node id read before that is gone. That is a moment, not a failure."""
    _BBPage.reload_errors = 2
    cookies, _ = bbs.get_f5_cookies(URL, attempts=1)
    assert cookies["TS01"] == "x"


def test_the_wait_looks_up_the_selector_through_devtools(chrome):
    seen = []
    orig = _BBPage.execute_cdp_cmd

    def spy(self, cmd, params):
        seen.append((cmd, params.get("selector")))
        return orig(self, cmd, params)

    chrome.Chrome = type("Spy", (_BBPage,), {"execute_cdp_cmd": spy})
    bbs.get_f5_cookies(URL, attempts=1)
    assert ("DOM.querySelector", "table") in seen


def test_a_page_without_the_table_still_fails_loudly(chrome):
    """DevTools must not turn a challenge that never clears into a silent success."""
    chrome.Chrome = type("NoTable", (_BBPage,), {"page_source": "<html>Please enable JavaScript</html>"})
    with pytest.raises(TimeoutError):
        bbs.get_f5_cookies(URL, wait_selector="div.never-there", attempts=1)
    assert bbs._F5_EXHAUSTED == 1


# ── FX auctions: same page family, its own browser ─────────────────────────────

@pytest.fixture
def fx(chrome, monkeypatch):
    import fetchers.fx as fx
    monkeypatch.setattr(fx, "_chrome_major_version", lambda: 158)
    return fx


def test_fx_reads_its_page_through_devtools(fx):
    assert fx.fetch_fx_auctions() == []          # the fake table holds no auction rows; no exception, no in-page find


def test_an_fx_fetch_failure_is_raised_so_the_step_is_recorded_failed(fx, chrome):
    """It used to log and return [] - weekly_fetch then wrote 'FX OK | fetched 0' and an ok ledger row for a day
    on which every read had failed."""
    class _Down(_BBPage):
        def execute_cdp_cmd(self, cmd, params):
            raise RuntimeError("Could not find node with given id")

    chrome.Chrome = _Down
    with pytest.raises(RuntimeError, match="never showed its table"):
        fx.fetch_fx_auctions()


# ── Last way in: when no browser method clears the challenge, a plain request BB lets through still reads the page ──

def test_when_every_capture_fails_a_plain_request_bb_lets_through_is_used(chrome, monkeypatch):
    """08-Dec-2026 broke the browser capture on BB's side. On the PC, BB lets a plain request through, so a broken
    capture must not stop the read: no cookies, no agent of our own (curl_cffi's matches its TLS fingerprint)."""
    chrome.Chrome = type("NoTable", (_BBPage,), {"page_source": "<html>challenge</html>"})
    monkeypatch.setattr(bbs, "_plain_pass", lambda url: True)
    assert bbs.get_f5_cookies(URL, wait_selector="div.never-there", attempts=1) == ({}, None)
    assert bbs._F5_EXHAUSTED == 1, "the broken capture still counts against the breaker"


def test_with_the_breaker_open_the_plain_request_is_tried_without_launching_chrome(chrome, monkeypatch):
    launches = []
    chrome.Chrome = type("Counting", (_BBPage,), {"__init__": lambda self, *a, **k: launches.append(1)})
    bbs._F5_EXHAUSTED = 2
    monkeypatch.setattr(bbs, "_plain_pass", lambda url: True)
    assert bbs.get_f5_cookies(URL) == ({}, None) and launches == []
    monkeypatch.setattr(bbs, "_plain_pass", lambda url: False)
    with pytest.raises(bbs.F5Unavailable):
        bbs.get_f5_cookies(URL)


def test_no_agent_means_no_user_agent_header_of_our_own(monkeypatch):
    """A None agent must not be sent as a header: curl_cffi's impersonation supplies one that matches its TLS handshake."""
    sent = {}

    class _Resp:
        text = "<table></table>"
        content = b"%PDF"
        status_code = 200

    class _Session:
        def __init__(self, *a, **k):
            self.headers, self.cookies = {}, types.SimpleNamespace(set=lambda *a, **k: None)

        def get(self, url, **k):
            sent["get"] = dict(self.headers)
            return _Resp()

        def post(self, url, **k):
            sent["post"] = dict(self.headers)
            return _Resp()

    cf = types.ModuleType("curl_cffi.requests")
    cf.Session = _Session
    pkg = types.ModuleType("curl_cffi")
    pkg.requests = cf
    monkeypatch.setitem(sys.modules, "curl_cffi", pkg)
    monkeypatch.setitem(sys.modules, "curl_cffi.requests", cf)
    bbs.bb_get(URL, {}, None)
    bbs.bb_post(URL, {"a": "1"}, {}, None)
    assert "User-Agent" not in sent["get"] and "User-Agent" not in sent["post"]
    bbs.bb_get(URL, {}, "UA-1")
    assert sent["get"]["User-Agent"] == "UA-1"


# ── the OMO listing's own Chrome fallback (audit A4-10) ──────────────────────

class _OmoListing(_BBPage):
    """BB's press-release listing, two pages, on a page that breaks WebDriver."""
    page = 1
    current_url = None

    def get(self, url, *_):
        if self.current_url:           # undetected_chromedriver's get() first runs JavaScript in the page it is leaving
            raise AssertionError(BROKEN)
        self.current_url = url

    @property
    def page_source(self):
        n = self.page
        return (f"<table><tr><td>Open Market Operations as on {16 - n} December 2026 "
                f"<a class='pdf-list' onclick=\"loadPDFDynamically('https://bb/pr{n}_202612{16 - n}.pdf')\">more....</a></td></tr></table>")

    def execute_cdp_cmd(self, cmd, params):
        if cmd == "DOM.querySelector":
            return {"nodeId": 7 if "a.pdf-list" in params["selector"] else 0}
        if cmd == "Network.getCookies":
            return {"cookies": [{"name": "TS01", "value": "x"}]}
        if cmd == "Runtime.evaluate" and "data_table_next" in params["expression"]:
            if self.page == 2:
                return {"result": {"value": "last"}}
            type(self).page = 2
            return {"result": {"value": "next"}}
        return super().execute_cdp_cmd(cmd, params)


def test_the_omo_fallback_reads_every_page_and_release_on_a_page_that_breaks_webdriver(chrome, monkeypatch):
    """It is the last way left to read OMO when the plain route fails, and from 08-Dec it could not succeed: its wait, its
    paging and its downloads all ran inside BB's page."""
    from fetchers import omo
    _OmoListing.page = 1
    chrome.Chrome = _OmoListing
    monkeypatch.setattr(bbs, "quiet_chrome", lambda o: True)
    monkeypatch.setattr(omo, "_chrome_major_version", lambda: 158)
    asked = []

    def download(url, cookies, ua):
        asked.append((url, cookies, ua))
        return b"%PDF-1.4" if "pr1_" in url else b"<html>challenge</html>"
    monkeypatch.setattr(bbs, "bb_get_bytes", download)
    monkeypatch.setattr(omo, "parse_omo_pdf", lambda b, d, u: [{"transaction_date": d}])
    got = omo.fetch_omo_data(days_back=3650)
    assert [a[0] for a in asked] == ["https://bb/pr1_20261215.pdf", "https://bb/pr2_20261214.pdf"], "both pages are read"
    assert all(a[1] == {"TS01": "x"} and a[2] == UA for a in asked), "the browser's own cookies and agent go with the request"
    assert got == [{"transaction_date": __import__("datetime").date(2026, 12, 15)}], "a challenge page is never parsed as a release"
