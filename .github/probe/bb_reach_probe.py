"""Can this machine read Bangladesh Bank? Prints one line per page: OK (real table), BLOCKED (F5/CAPTCHA page) or ERROR.
Two readers: curl_cffi (TLS impersonation, what most fetchers use) and headless Chrome (what the F5-protected pages need).
Used by .github/workflows/warp_probe.yml to compare a direct GitHub runner with one routed through Cloudflare WARP."""
import json
import sys
import time

sys.path.insert(0, ".")
from fetchers.bb_health import looks_blocked_page  # noqa: E402

PAGES = {
    "refrate": ("https://www.bb.org.bd/en/index.php/monetaryactivity/money_market_ref_rate", "DOMMR"),
    "exchangerate": ("https://www.bb.org.bd/en/index.php/econdata/exchangerate", "EUR"),
    "repo": ("https://www.bb.org.bd/en/index.php/financialactivity/interbankrepo", "<table"),
    "press": ("https://www.bb.org.bd/en/index.php/mediaroom/press_release", "pdf"),
}


def verdict(html, marker):
    if not html:
        return "ERROR(empty)"
    if looks_blocked_page(html):
        return "BLOCKED"
    return "OK" if marker.lower() in html.lower() and "<table" in html.lower() else f"UNCLEAR(len={len(html)})"


def with_curl():
    from curl_cffi import requests as creq
    out = {}
    for k, (url, marker) in PAGES.items():
        try:
            r = creq.get(url, impersonate="chrome", timeout=40)
            out[k] = f"{verdict(r.text, marker)} http={r.status_code}"
        except Exception as exc:
            out[k] = f"ERROR({type(exc).__name__})"
    return out


def with_chrome():
    import undetected_chromedriver as uc
    out = {}
    o = uc.ChromeOptions()
    for a in ("--headless=new", "--window-size=1920,1080", "--no-sandbox", "--disable-dev-shm-usage"):
        o.add_argument(a)
    d = uc.Chrome(options=o)
    try:
        for k, (url, marker) in PAGES.items():
            try:
                d.get(url)
                html = ""
                for _ in range(20):
                    html = d.page_source
                    if verdict(html, marker) == "OK":
                        break
                    time.sleep(3)
                out[k] = verdict(html, marker)
            except Exception as exc:
                out[k] = f"ERROR({type(exc).__name__})"
    finally:
        d.quit()
    return out


if __name__ == "__main__":
    label = sys.argv[1] if len(sys.argv) > 1 else "run"
    res = {"label": label, "curl": with_curl()}
    try:
        res["chrome"] = with_chrome()
    except Exception as exc:
        res["chrome"] = f"ERROR({type(exc).__name__}: {str(exc)[:120]})"
    print(json.dumps(res, indent=1))


def cookie_hop():
    """Headless Chrome clears F5 once; do plain requests reuse its cookies from this address (GET and a month POST)?"""
    import undetected_chromedriver as uc
    from curl_cffi import requests as creq
    o = uc.ChromeOptions()
    for a in ("--headless=new", "--window-size=1920,1080", "--no-sandbox", "--disable-dev-shm-usage"):
        o.add_argument(a)
    d = uc.Chrome(options=o)
    try:
        d.get(PAGES["refrate"][0])
        for _ in range(20):
            if verdict(d.page_source, "DOMMR") == "OK":
                break
            time.sleep(3)
        ck = {c["name"]: c["value"] for c in d.get_cookies()}
        ua = d.execute_script("return navigator.userAgent")
    finally:
        d.quit()
    s = creq.Session(impersonate="chrome")
    s.headers.update({"User-Agent": ua, "Accept-Language": "en-US,en;q=0.9"})
    for k, v in ck.items():
        s.cookies.set(k, v, domain="www.bb.org.bd")
    out = {"cookies": len(ck)}
    for k, (url, marker) in PAGES.items():
        try:
            out[k] = verdict(s.get(url, timeout=40).text, marker)
        except Exception as exc:
            out[k] = f"ERROR({type(exc).__name__})"
    try:
        r = s.post(PAGES["repo"][0], data={"date_picker": "November, 2026"}, timeout=40)
        out["repo_month_post"] = verdict(r.text, "<table")
    except Exception as exc:
        out["repo_month_post"] = f"ERROR({type(exc).__name__})"
    return out


if __name__ == "__main__" and len(sys.argv) > 2 and sys.argv[2] == "hop":
    print(json.dumps({"cookie_hop": cookie_hop()}, indent=1))
