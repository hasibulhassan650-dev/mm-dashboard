"""
fetchers/bb_session.py — Shared F5/TSPD bypass utilities for BB pages.

All BB pages use F5/TSPD bot protection that fingerprints both the browser
JS environment and the TLS handshake (JA3/JA4). Selenium alone fails because:
  - Direct form POSTs from automated Chrome trigger CAPTCHA
  - Cookie replay via `requests` fails due to TLS fingerprint mismatch

Solution: Chrome clears the JS challenge and captures session cookies;
curl_cffi replays them with Chrome's exact TLS fingerprint.
"""
import logging
import os
from typing import Optional

log = logging.getLogger(__name__)


def get_chrome_version() -> Optional[int]:
    """Return Chrome's major version number from the Windows registry or filesystem."""
    import re as _re
    try:
        import winreg
        for hive, path in [
            (winreg.HKEY_CURRENT_USER,  r"Software\Google\Chrome\BLBeacon"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Google\Chrome\BLBeacon"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Google\Chrome\BLBeacon"),
        ]:
            try:
                key = winreg.OpenKey(hive, path)
                ver, _ = winreg.QueryValueEx(key, "version")
                m = _re.match(r"(\d+)\.", str(ver))
                if m:
                    return int(m.group(1))
            except OSError:
                continue
    except Exception:
        pass
    try:
        import subprocess
        out = subprocess.check_output(
            ["powershell", "-c",
             r"(Get-Item 'C:\Program Files\Google\Chrome\Application\chrome.exe').VersionInfo.ProductVersion"],
            text=True, timeout=8, stderr=subprocess.DEVNULL,
        )
        m = _re.match(r"(\d+)\.", out.strip())
        if m:
            return int(m.group(1))
    except Exception:
        pass
    # Linux / macOS — parse `<chrome> --version` so undetected_chromedriver
    # downloads a driver matching the installed browser (critical in CI).
    try:
        import subprocess
        for binname in ("google-chrome", "google-chrome-stable",
                        "chromium-browser", "chromium", "chrome"):
            try:
                out = subprocess.check_output(
                    [binname, "--version"], text=True, timeout=8,
                    stderr=subprocess.DEVNULL,
                )
                m = _re.search(r"(\d+)\.", out)
                if m:
                    return int(m.group(1))
            except Exception:
                continue
    except Exception:
        pass
    return None


def _cleanup_chrome() -> None:
    """
    Kill stray Chrome/chromedriver processes left behind by a fetcher.

    A full refresh launches ~8 separate Chrome instances back-to-back; on the
    CI runner the leftovers from earlier launches starve later ones until Chrome
    fails to start at all. pkill frees those resources between fetchers.

    NO-OP on Windows — never kill the user's own Chrome on their local machine.
    """
    import sys
    if sys.platform == "win32":
        return
    try:
        import subprocess
        for pat in ("chromedriver", "chrome", "google-chrome"):
            subprocess.run(["pkill", "-9", "-f", pat],
                           capture_output=True, timeout=10)
    except Exception:
        pass


class F5Unavailable(RuntimeError):
    """The F5 challenge has stopped clearing for this process.

    Raised instead of launching yet another Chrome. From 23-Oct-2026 every
    hourly refresh was killed by its 30-minute timeout: Chrome started fine,
    the page never produced a table, and each page spent three attempts x ~95s
    waiting for it — four pages, ~20 minutes of a 30-minute budget. Seven
    consecutive runs.

    The cause turned out to be BB's own website serving a maintenance page
    (see fetchers/bb_health.py) — which is now detected directly and fails in
    seconds, as BBMaintenance. This breaker stays as the backstop for the
    OTHER way a page can fail to clear: a genuine F5 block, a challenge that
    changed, Chrome misbehaving. An earlier version of this docstring said BB
    was "refusing the runner"; that was a misreading of the maintenance page,
    and the breaker's rationale is only that retrying a page that will not
    clear is wasted time and wasted traffic, whatever the reason.
    """


# Per-process breaker. One page that exhausts its attempts means the challenge
# is not clearing; the remaining pages get ONE short probe (in case the block
# is path-specific, which BB's cookies sometimes are), and a second exhaustion
# means it is domain-wide and everything after fails instantly.
_F5_EXHAUSTED = 0
_F5_PROBE_WAIT = 35          # seconds, for the single probe after a failure
_F5_FULL_WAIT = 90


def _precheck(url: str) -> None:
    """Ask BB, in plain HTTP and in two seconds, whether it is down.

    Run BEFORE Chrome is launched. If BB is serving its maintenance page there
    is no challenge to clear and no table to wait for, and launching a browser
    to find that out cost ninety seconds per attempt. Any other outcome — a
    challenge page, a block, a network error — returns quietly and lets Chrome
    do its job: only BB's own maintenance words short-circuit anything.
    """
    from fetchers.bb_health import BBMaintenance, BBUnreachable, classify, unreachable_now
    try:
        from curl_cffi import requests as cf
        r = cf.get(url, impersonate="chrome", timeout=15)
        kind = classify(r.status_code, r.text)
    except Exception as exc:
        # A network error alone proves nothing, so by itself it lets Chrome try.
        # But when this run's own probes already found BB answering NOWHERE, a
        # second silence is not worth 3 x 120s of browser: fail in seconds.
        if unreachable_now():
            raise BBUnreachable(f"BB's website did not respond at {url} "
                                f"({type(exc).__name__}); every probe this run timed out") from exc
        return
    if kind == "maintenance":
        raise BBMaintenance(f"BB's website is serving its maintenance page at {url}")


def fetch_via_chrome(url: str, wait_selector: str = "table", cookies=None) -> tuple:
    """(html, (cookies, user_agent)): a BB page the way a real browser gets it.

    BB's F5 serves a plain-HTTP client from a datacenter address a 45 kB 'Please enable
    JavaScript ... support ID ...' challenge instead of the page (seen from GitHub's runners on
    26-Oct-2026 for the holiday and sukuk pages). A real Chrome clears the challenge once and
    hands back cookies that plain HTTP then reuses - so pass the cookies a previous call returned
    and a run that needs three pages launches the browser once, not three times."""
    if cookies is None:
        cookies = get_f5_cookies(url, wait_selector)
    ck, ua = cookies
    return bb_get(url, ck, ua), cookies


def reset_f5_breaker() -> None:
    """For tests, and for a long-lived process that wants a fresh start."""
    global _F5_EXHAUSTED
    _F5_EXHAUSTED = 0


# ── Reading the page through DevTools, not through the page's own JavaScript ──
# From 08-Dec-2026 (between 14:36 and 15:33 Dhaka) every capture died in its wait with WebDriver's
# "invalid argument: Unsupported locator strategy: null" - on the PC (Chrome 158.0.8127.108) AND on
# GitHub's runner, whose run an hour earlier on the SAME image and Chrome 158.0.8127.88 had worked. So
# BB's pages changed, not Chrome or this code, and call money, OMO, treasury, reference rates, reserves
# and remittance went unread on both machines. WebDriver's find/execute/cookie commands run JavaScript
# INSIDE the page; a page that overrides built-ins (JSON.stringify, Object.prototype.hasOwnProperty)
# breaks every one of them - reproduced offline. The DevTools protocol asks the browser itself for the
# DOM, the cookies and the user agent, so nothing the page does can break it. Each helper falls back to
# the WebDriver command only when DevTools itself fails (tests/test_f5_capture_cdp.py).

def cdp_has(driver, selector: str) -> bool:
    """True when `selector` matches an element. Reads the document afresh on every call: the F5
    challenge reloads the page, and a reload invalidates every node id taken before it."""
    root = driver.execute_cdp_cmd("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
    found = driver.execute_cdp_cmd("DOM.querySelector", {"nodeId": root, "selector": selector})
    return bool(found.get("nodeId"))


def cdp_cookies(driver, url: str) -> dict:
    """The cookies the browser would send to `url` (the scope WebDriver's get_cookies() has on that page)."""
    try:
        got = driver.execute_cdp_cmd("Network.getCookies", {"urls": [url]})["cookies"]
    except Exception as exc:
        log.warning("DevTools cookie read failed (%s); falling back to WebDriver's", exc)
        got = driver.get_cookies()
    return {c["name"]: c["value"] for c in got}


def cdp_user_agent(driver) -> str:
    """navigator.userAgent as the page sees it - it carries undetected_chromedriver's headless override,
    and the curl_cffi replay must present the same agent the cookies were issued to."""
    try:
        r = driver.execute_cdp_cmd("Runtime.evaluate",
                                   {"expression": "navigator.userAgent", "returnByValue": True})
        ua = (r.get("result") or {}).get("value")
        if isinstance(ua, str) and ua:
            return ua
    except Exception as exc:
        log.warning("DevTools user-agent read failed (%s)", exc)
    try:
        return driver.execute_cdp_cmd("Browser.getVersion", {})["userAgent"].replace("HeadlessChrome", "Chrome")
    except Exception:
        return driver.execute_script("return navigator.userAgent")


def _page_ready(driver, selector: str, errors: list) -> bool:
    """The wait condition: the selector is on the page, or BB says it is down. A DevTools error
    mid-navigation (the document is being replaced) is remembered for the log and polled again."""
    from fetchers.bb_health import looks_like_maintenance
    try:
        if cdp_has(driver, selector):
            return True
    except Exception as exc:
        errors[:] = [exc]
    try:
        return looks_like_maintenance(driver.page_source or "")
    except Exception as exc:
        errors[:] = [exc]
        return False


def get_f5_cookies(url: str, wait_selector: str = "table",
                   attempts: int = 3) -> tuple[dict, str]:
    """
    Open Chrome invisibly, load `url`, wait for the F5 JS challenge to clear
    (detected by `wait_selector` appearing), capture and return (cookies, user_agent).

    Retries the launch up to `attempts` times — Chrome occasionally fails to
    start in CI (resource pressure after many sequential launches). Stray
    processes are reaped after every attempt so the next one starts clean.

    Raises the last exception if all attempts fail — caller treats as empty.
    """
    import time
    import undetected_chromedriver as uc
    from selenium.webdriver.support.ui import WebDriverWait

    from fetchers.bb_health import BBMaintenance, looks_like_maintenance
    from fetchers.bb_proxy import add_chrome_proxy
    global _F5_EXHAUSTED
    _precheck(url)                      # BBMaintenance here costs ~2s, not ~5min
    if _F5_EXHAUSTED >= 2:
        if _plain_pass(url):
            return {}, None
        raise F5Unavailable(
            "the F5 challenge did not clear on two separate pages in this run, so no "
            "further Chrome launches are being attempted — retrying a page that will "
            "not clear only wastes the run's time and adds traffic to BB")
    probe = _F5_EXHAUSTED >= 1
    if probe:
        attempts = 1                       # one look, not three
    wait_s = _F5_PROBE_WAIT if probe else _F5_FULL_WAIT

    last_exc: Optional[Exception] = None
    for i in range(attempts):
        options = uc.ChromeOptions()
        options.add_argument("--window-position=-10000,-10000")
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-gpu")
        add_chrome_proxy(options)
        quiet_chrome(options)

        driver = None
        wait_errors: list = []
        try:
            driver = uc.Chrome(options=options, version_main=get_chrome_version())
            driver.get(url)
            # Wait for the table OR for BB to say it is down, whichever comes
            # first. Waiting only for the table meant a maintenance page —
            # fully loaded in the first second — was waited on for ninety.
            # Looked up through DevTools, never WebDriver's in-page find (see cdp_has).
            WebDriverWait(driver, wait_s).until(
                lambda d: _page_ready(d, wait_selector, wait_errors)
            )
            if looks_like_maintenance(getattr(driver, "page_source", "")):
                raise BBMaintenance(f"BB's website is serving its maintenance page at {url}")
            time.sleep(5)
            cookies = cdp_cookies(driver, url)
            ua = cdp_user_agent(driver)
            log.info("F5 cookies captured for %s (%d cookies)", url, len(cookies))
            return cookies, ua
        except BBMaintenance:
            raise                       # BB said it is down: no retry, no breaker count
        except Exception as exc:
            last_exc = exc
            log.warning("F5 cookie capture attempt %d/%d failed for %s: %s%s",
                        i + 1, attempts, url, exc,
                        f" (last page read error: {wait_errors[0]})" if wait_errors else "")
        finally:
            if driver is not None:
                try:
                    driver.quit()
                except Exception:
                    pass
            _cleanup_chrome()
        time.sleep(3)

    _F5_EXHAUSTED += 1
    log.error("F5 challenge did not clear for %s after %d attempt(s) — %d page(s) exhausted "
              "this run%s", url, attempts, _F5_EXHAUSTED,
              "; further Chrome launches are now disabled" if _F5_EXHAUSTED >= 2 else "")
    if _plain_pass(url):
        return {}, None
    raise last_exc if last_exc else RuntimeError("get_f5_cookies: no attempts made")


def _plain_pass(url: str) -> bool:
    """The last way in when no browser method cleared BB's challenge: does BB let a browser-free request through?

    On the desk PC it usually does (bb_request relies on that), so a capture broken by a change on BB's side - 08-Dec-2026 -
    need not stop the read: the caller gets ({}, None), sends no cookies, and curl_cffi presents its own Chrome identity
    (bb_get/bb_post/bb_get_bytes send no User-Agent of their own when given None, so agent and TLS fingerprint match).
    From a data-centre address BB answers with its challenge page, this returns False and the capture's error stands."""
    from curl_cffi import requests as cf
    from fetchers.bb_health import looks_blocked_page, looks_like_maintenance
    try:
        r = cf.Session(impersonate="chrome").get(url, timeout=30)
    except Exception:
        return False
    t = r.text or ""
    ok = (r.status_code == 200 and not looks_blocked_page(t) and not looks_like_maintenance(t)
          and "human visitor" not in t and "support ID" not in t)
    if ok:
        log.warning("Chrome could not clear BB's challenge for %s, but BB lets a plain request through: reading it "
                    "without browser cookies", url)
    return ok


def bb_post(url: str, data: dict, cookies: dict, ua: str) -> str:
    """
    POST `data` to `url` using curl_cffi Chrome TLS impersonation.
    Returns response text. Raises on HTTP error or CAPTCHA response.
    """
    from curl_cffi import requests as cf

    session = cf.Session(impersonate="chrome")
    session.headers.update({
        "Referer":         url,
        "Origin":          "https://www.bb.org.bd",
        "Accept":          "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Cache-Control":   "no-cache",
    })
    if ua:                              # None: no browser cookies; curl_cffi sends its own matching agent
        session.headers.update({"User-Agent": ua})
    for name, val in cookies.items():
        session.cookies.set(name, val, domain="www.bb.org.bd")

    resp = session.post(url, data=data, timeout=30)

    from fetchers.bb_health import BBMaintenance, looks_like_maintenance
    if looks_like_maintenance(resp.text):
        raise BBMaintenance(f"BB's website is serving its maintenance page at {url}")
    if "human visitor" in resp.text or "support ID" in resp.text:
        raise RuntimeError("F5 CAPTCHA returned — challenge may have rotated")

    return resp.text


def bb_get(url: str, cookies: dict, ua: str) -> str:
    """
    GET `url` using curl_cffi Chrome TLS impersonation + captured cookies.
    Returns response text. Raises on CAPTCHA response.
    """
    from curl_cffi import requests as cf

    session = cf.Session(impersonate="chrome")
    session.headers.update({
        "Referer":         url,
        "Accept":          "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    if ua:                              # None: no browser cookies; curl_cffi sends its own matching agent
        session.headers.update({"User-Agent": ua})
    for name, val in cookies.items():
        session.cookies.set(name, val, domain="www.bb.org.bd")

    resp = session.get(url, timeout=30)

    from fetchers.bb_health import BBMaintenance, looks_like_maintenance
    if looks_like_maintenance(resp.text):
        raise BBMaintenance(f"BB's website is serving its maintenance page at {url}")
    if "human visitor" in resp.text or "support ID" in resp.text:
        raise RuntimeError("F5 CAPTCHA returned — challenge may have rotated")

    return resp.text


def bb_get_bytes(url: str, cookies: dict, ua: str) -> bytes:
    """Same as bb_get but returns the RAW BODY.

    bb_get returns resp.text, which decodes the body as text. That is right for
    HTML and destroys a PDF: the bytes are decoded, and re-encoding them cannot
    recover the original, so the file is corrupt and every parse fails for a
    reason that looks like a bad parser. Anything binary must come through here.
    """
    from curl_cffi import requests as cf

    session = cf.Session(impersonate="chrome")
    session.headers.update({
        "Referer":         url,
        "Accept":          "application/pdf,*/*",
        "Accept-Language": "en-US,en;q=0.9",
    })
    if ua:                              # None: no browser cookies; curl_cffi sends its own matching agent
        session.headers.update({"User-Agent": ua})
    for name, val in cookies.items():
        session.cookies.set(name, val, domain="www.bb.org.bd")

    resp = session.get(url, timeout=60)
    body = resp.content
    # The CAPTCHA comes back as HTML even when a PDF was asked for.
    if body[:200].lower().find(b"human visitor") != -1 or body[:200].lower().find(b"support id") != -1:
        raise RuntimeError("F5 CAPTCHA returned — challenge may have rotated")
    return body


def fetch_with_retry(fetch_once, attempts: int = 3, delay: int = 4, label: str = "fetch"):
    """
    Call `fetch_once()` (a full capture-cookies -> request -> parse cycle),
    retrying on any exception. Each retry re-runs the whole cycle, so a fresh
    F5 challenge is solved — the only reliable way past a rotated CAPTCHA.

    Returns whatever fetch_once returns. Returns [] if every attempt fails.
    """
    import time
    from fetchers.bb_health import BBMaintenance
    last_exc = None
    for i in range(attempts):
        try:
            return fetch_once()
        except BBMaintenance as exc:
            # BB said it is down. A retry re-runs the whole cookie-capture cycle
            # against a host that has just told us so - the reference-rate step
            # did exactly that three times in CI - so stop now, once, loudly.
            log.error("%s: %s - not retrying", label, exc)
            return []
        except Exception as exc:
            last_exc = exc
            log.warning("%s attempt %d/%d failed: %s", label, i + 1, attempts, exc)
            if i < attempts - 1:
                time.sleep(delay)
    log.error("%s: all %d attempts failed (last: %s)", label, attempts, last_exc)
    return []


def quiet_chrome(options) -> bool:
    """Run Chrome with NO window: the owner must never see a browser pop up when a scheduled job reads BB.

    Headless (the 'new' mode, which is the full browser without a window) passes BB's F5 challenge: verified on 7-Dec-2026 against
    the reference-rate page, which returned its real table. The old off-screen trick (--window-position=-10000) still flashed a
    window and a taskbar button on every run. Set BB_CHROME_VISIBLE=1 to watch a run while debugging. Returns True when headless."""
    if os.environ.get("BB_CHROME_VISIBLE") == "1":
        return False
    options.add_argument("--headless=new")
    options.add_argument("--window-size=1920,1080")
    return True


_HOP_COOKIES: dict = {}      # one F5 clearance per process, reused by every plain request
_PRESS_LIST = "https://www.bb.org.bd/en/index.php/mediaroom/press_release"


def bb_request(url: str, data: Optional[dict] = None, timeout: int = 40):
    """A plain request to BB (GET, or POST when `data` is given) that clears BB's F5 challenge by itself.

    On the desk PC a plain request is let through, so this costs nothing and no browser starts. From a data-centre address
    (GitHub's runners) BB answers with its 'Please enable JavaScript' challenge; then ONE headless Chrome visit clears it and
    its cookies let every later plain request through, page loads and month searches alike (verified from a GitHub runner
    on 7-Dec-2026: exchange rates, interbank repo incl. a month POST, reference rates and the press list all returned real
    tables). Returns the curl_cffi response, so callers keep using .text/.content/.status_code and check_response()."""
    from curl_cffi import requests as cf
    from fetchers.bb_health import looks_blocked_page

    def answered(r):
        # "No such file" and a file are answers. A 404 page is short, so it read as a challenge, and Chrome was started on an address
        # that can never clear (the cloud spent 5 minutes on pr14002 on 17-Dec-2026, and part of the run's Chrome allowance).
        return r.status_code == 404 or (r.content or b"")[:4] == b"%PDF" or not looks_blocked_page(r.text or "")

    def send(session):
        return session.post(url, data=data, timeout=timeout) if data else session.get(url, timeout=timeout)

    first = send(cf.Session(impersonate="chrome"))
    if answered(first):
        return first
    # Chrome shows a PDF in a viewer that never has the table the wait looks for: clear the challenge on BB's press list instead.
    page = _PRESS_LIST if url.lower().endswith(".pdf") else url
    for attempt in (1, 2):
        if "pair" not in _HOP_COOKIES or attempt == 2:
            try:
                _HOP_COOKIES["pair"] = get_f5_cookies(page)
            except Exception as exc:
                log.warning("bb_request: could not clear BB's challenge for %s (%s)", page, type(exc).__name__)
                return first
        cookies, ua = _HOP_COOKIES["pair"]
        s = cf.Session(impersonate="chrome")
        s.headers.update({"Referer": url, "Accept-Language": "en-US,en;q=0.9"})
        if ua:
            s.headers.update({"User-Agent": ua})
        for name, val in cookies.items():
            s.cookies.set(name, val, domain="www.bb.org.bd")
        r = send(s)
        if answered(r):
            return r
    return r
