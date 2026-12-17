"""fetchers/bb_proxy.py - the second way into Bangladesh Bank: a paid proxy with a Bangladesh address, used only by GitHub's
runners and only while the desk PC is not reading.

Why: BB's firewall shows GitHub's (data-centre) addresses a CAPTCHA, so the owner's PC was the one machine that could read BB.
On 1-2 Dec 2026 the PC did not run, nothing else could reach BB, and pages that keep only the latest day (repo, FX rates) lost
those days for good.

How:
  * The repository secret BB_PROXY_URL holds the provider's address, e.g. http://user:pass@bd.example-proxy.com:8000. It is
    never written to the repository, a log or a command line.
  * `python -m fetchers.bb_proxy start` (a workflow step) decides whether the proxy is needed, and if so starts a local
    forwarder (pproxy) on 127.0.0.1 that adds the credentials. Chrome's --proxy-server cannot carry a username and password,
    so every BB client talks to the local forwarder instead.
  * It exports BB_PROXY (the local forwarder) and NEWS_MACHINE=github-proxy, so every step row this run writes says the data
    came through the proxy (step_runs.machine), and the PC-silent alarm can tell a proxy read from a blocked one.
  * Only the refresh step uses it: the workflow sets HTTPS_PROXY/HTTP_PROXY (honoured by requests and curl_cffi) for that one
    command, with GitHub and Supabase in NO_PROXY, and Chrome - which ignores those variables - is given --proxy-server here.
    The database is reached over Postgres, not HTTP, so it never goes through the proxy.

Cost guard: when the PC has written a step row within PC_FRESH_MINUTES, the proxy is not started and the run goes direct (and
is blocked, as before, at no cost).
"""
import datetime
import os
import socket
import subprocess
import sys
import tempfile
import time
from typing import Optional
from urllib.parse import urlsplit

LOCAL_PORT = 8899
PC_FRESH_MINUTES = 90          # the PC's light refresh runs hourly; 90 min = it missed at least one
PROXY_MACHINE = "github-proxy"  # step_runs.machine for rows read through the proxy (fits String(12))


def proxy() -> Optional[str]:
    """The local forwarder's URL when this run goes through the proxy, else None (the PC, or a direct GitHub run)."""
    return os.environ.get("BB_PROXY") or None


def add_chrome_proxy(options) -> None:
    """Point a Chrome launched for BB at the proxy (no-op when there is none)."""
    p = proxy()
    if p:
        options.add_argument(f"--proxy-server={p}")


def pc_is_reading(now: Optional[datetime.datetime] = None) -> bool:
    """True when the desk PC wrote a step row within PC_FRESH_MINUTES. Any doubt (no database) is False: fetching through the
    proxy costs a little, missing a day of BB data cannot be undone."""
    try:
        from sqlalchemy import text
        from db import get_session
        s = get_session()
        try:
            last = s.execute(text("SELECT MAX(run_utc) FROM step_runs WHERE machine = 'pc'")).scalar()
        finally:
            s.close()
    except Exception as exc:
        print(f"bb_proxy: could not read the PC's last run ({exc}) - treating the PC as not reading")
        return False
    if last is None:
        return False
    if not hasattr(last, "year"):
        last = datetime.datetime.fromisoformat(str(last)[:19])
    now = now or datetime.datetime.utcnow()
    return (now - last) <= datetime.timedelta(minutes=PC_FRESH_MINUTES)


PC_COVERED_MINUTES = 75        # GitHub's hourly run is redundant when the PC refreshed cleanly this recently


def pc_covered(now: Optional[datetime.datetime] = None) -> bool:
    """True when the PC's latest refresh finished within PC_COVERED_MINUTES with no failed step: GitHub's hourly run would
    then only re-read the same BB pages and spend Supabase egress (free plan: 5 GB/month, exceeded Nov-2026). Any doubt
    (no database, no PC row, a failed step) is False - a redundant run costs a little, a missed BB day cannot be undone."""
    try:
        from sqlalchemy import text
        from db import get_session
        s = get_session()
        try:
            last = s.execute(text("SELECT MAX(run_utc) FROM step_runs WHERE machine = 'pc'")).scalar()
            if last is None:
                return False
            # A daily BB step that read NOTHING ('empty'/'blocked') is not cover either: on 08/09-Dec-2026 every PC run read
            # nothing from BB while its rows said 'empty', and counting only 'failed' would have let GitHub skip its own read.
            from engines.step_ledger import DAILY_BB_STEPS
            daily = ", ".join(f"'{st}'" for st in sorted(DAILY_BB_STEPS))
            failed = s.execute(text("SELECT COUNT(*) FROM step_runs WHERE machine = 'pc' AND run_utc = :t "
                                    f"AND (status = 'failed' OR (status IN ('empty', 'blocked') AND step IN ({daily})))"),
                               {"t": last}).scalar()
        finally:
            s.close()
    except Exception as exc:
        print(f"bb_proxy: could not read the PC's last run ({exc}) - GitHub refreshes", file=sys.stderr)
        return False
    if not hasattr(last, "year"):
        last = datetime.datetime.fromisoformat(str(last)[:19])
    now = now or datetime.datetime.utcnow()
    return not failed and (now - last) <= datetime.timedelta(minutes=PC_COVERED_MINUTES)


def stored_verdict(path: str = "integrity.json", now: Optional[datetime.datetime] = None) -> bool:
    """Save the integrity verdict the last refresh stored, where the integrity gate looks for one. True when it did.

    Why: an hour the PC covers skipped the gate with everything else, so a defect found by the PC opened no alert, and a
    recovered one stayed open, until the next full refresh up to 7 h later (issue #77 said 'pc-silent' for hours after the
    PC was back, 14-Dec-2026). Reading the verdict costs one small row; running validate.py again would cost ~4 MB."""
    try:
        import json
        from sqlalchemy import text
        from db import get_session
        s = get_session()
        try:
            row = s.execute(text("SELECT run_utc, quality FROM pipeline_runs WHERE quality IS NOT NULL "
                                 "ORDER BY run_utc DESC LIMIT 1")).first()
        finally:
            s.close()
        if row is None:
            return False
        at = row[0] if hasattr(row[0], "year") else datetime.datetime.fromisoformat(str(row[0])[:19])
        verdict = json.loads(row[1])
        if not isinstance(verdict, dict) or verdict.get("ok") is None:      # the check itself crashed: nothing to act on
            return False
        if (now or datetime.datetime.utcnow()) - at > datetime.timedelta(minutes=PC_COVERED_MINUTES):
            return False
        with open(path, "w", encoding="utf-8") as f:
            json.dump(verdict, f, indent=2, default=str)
        return True
    except Exception as exc:
        print(f"bb_proxy: could not read the last refresh's verdict ({exc})", file=sys.stderr)
        return False


def forwarder_args(upstream: str, auth_file: str) -> list:
    """pproxy's command line for `upstream` (http://user:pass@host:port). The credentials go in `auth_file` (pproxy's
    '##<file>' form) so they never appear in the process list or a log."""
    u = urlsplit(upstream)
    if u.scheme not in ("http", "socks5") or not u.hostname or not u.port:
        raise ValueError("BB_PROXY_URL must look like http://user:pass@host:port (or socks5://...)")
    with open(auth_file, "w") as f:
        f.write(f"{u.username or ''}:{u.password or ''}" if u.username else "")
    os.chmod(auth_file, 0o600)
    remote = f"{u.scheme}://{u.hostname}:{u.port}" + (f"##{auth_file}" if u.username else "")
    return ["pproxy", "-l", f"http://127.0.0.1:{LOCAL_PORT}", "-r", remote]


def _wait_port(port: int, seconds: float = 15.0) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            time.sleep(0.5)
    return False


def start() -> int:
    """Workflow entry point. Always exits 0: a proxy that cannot start leaves the run direct (and blocked), which the
    integrity gate already reports - it must not stop the run's other steps."""
    upstream = os.environ.get("BB_PROXY_URL", "").strip()
    if not upstream:
        print("bb_proxy: no BB_PROXY_URL secret - this run reads BB directly (GitHub is usually blocked)")
        return 0
    if pc_is_reading():
        print(f"bb_proxy: the desk PC read BB within {PC_FRESH_MINUTES} min - proxy not used (saves its bandwidth)")
        return 0
    auth_file = os.path.join(tempfile.mkdtemp(), "bb_proxy_auth")
    try:
        args = forwarder_args(upstream, auth_file)
    except ValueError as exc:
        print(f"bb_proxy: {exc} - proxy not used")
        return 0
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    if not _wait_port(LOCAL_PORT):
        print("bb_proxy: the local forwarder did not start - proxy not used")
        return 0
    env_file = os.environ.get("GITHUB_ENV")
    lines = f"BB_PROXY=http://127.0.0.1:{LOCAL_PORT}\nNEWS_MACHINE={PROXY_MACHINE}\n"
    if env_file:
        with open(env_file, "a") as f:
            f.write(lines)
    print(f"bb_proxy: the desk PC is not reading - BB is read through the proxy this run (rows marked '{PROXY_MACHINE}')")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["start"]:
        sys.exit(start())
    if sys.argv[1:] == ["covered"]:
        # GitHub step output: skip=true when the PC already refreshed cleanly (hourly_refresh.yml)
        covered = pc_covered()
        print(f"skip={'true' if covered else 'false'}")
        # ... and leave the PC's own verdict for the integrity gate, which then runs without reading the database again
        print(f"verdict={'true' if covered and stored_verdict() else 'false'}")
        sys.exit(0)
    print("usage: python -m fetchers.bb_proxy start|covered")
    sys.exit(2)
