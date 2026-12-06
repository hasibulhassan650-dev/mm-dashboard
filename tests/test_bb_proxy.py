"""The Bangladesh proxy is the second way into BB when the desk PC is not reading (1-2 Dec 2026 were lost without one).
Its credentials must never reach a command line, Chrome must be pointed at it (Chrome ignores HTTPS_PROXY), and it must be
used only while the PC is silent - it is paid by the byte."""
import datetime
import os

import pytest

from fetchers import bb_proxy as P

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Opts:
    def __init__(self):
        self.args = []

    def add_argument(self, a):
        self.args.append(a)


def test_chrome_is_pointed_at_the_proxy_only_when_one_is_running(monkeypatch):
    monkeypatch.delenv("BB_PROXY", raising=False)
    o = _Opts(); P.add_chrome_proxy(o)
    assert o.args == []
    monkeypatch.setenv("BB_PROXY", "http://127.0.0.1:8899")
    o = _Opts(); P.add_chrome_proxy(o)
    assert o.args == ["--proxy-server=http://127.0.0.1:8899"]


def test_every_chrome_launched_for_bb_gets_the_proxy():
    """A Chrome launch without it would go out on GitHub's blocked address and fetch a CAPTCHA page."""
    import re
    for dirpath, _d, files in os.walk(os.path.join(_ROOT, "fetchers")):
        for f in files:
            if not f.endswith(".py"):
                continue
            src = open(os.path.join(dirpath, f), encoding="utf-8").read()
            for m in re.finditer(r"(\w+)\s*=\s*uc\.ChromeOptions\(\)", src):
                assert f"add_chrome_proxy({m.group(1)})" in src, f"{f}: a Chrome launch without add_chrome_proxy"


def test_the_credentials_go_in_a_file_never_on_the_command_line(tmp_path):
    auth = str(tmp_path / "auth")
    args = P.forwarder_args("http://alice:s3cret@bd.proxy.example:8000", auth)
    assert not any("s3cret" in a or "alice" in a for a in args)
    assert open(auth).read() == "alice:s3cret"
    assert args[-1] == f"http://bd.proxy.example:8000##{auth}"


def test_a_malformed_address_is_refused(tmp_path):
    with pytest.raises(ValueError):
        P.forwarder_args("bd.proxy.example", str(tmp_path / "a"))


def test_the_proxy_is_not_started_while_the_pc_is_reading(monkeypatch, tmp_path):
    env = tmp_path / "env"
    monkeypatch.setenv("BB_PROXY_URL", "http://a:b@bd.proxy.example:8000")
    monkeypatch.setenv("GITHUB_ENV", str(env))
    monkeypatch.setattr(P, "pc_is_reading", lambda: True)
    started = []
    monkeypatch.setattr(P.subprocess, "Popen", lambda *a, **k: started.append(a))
    assert P.start() == 0 and started == [] and not env.exists()


def test_when_the_pc_is_silent_the_run_is_marked_as_a_proxy_read(monkeypatch, tmp_path):
    """Rows read through the proxy say so (step_runs.machine), which is what lets the PC-silent alarm stand down."""
    env = tmp_path / "env"
    monkeypatch.setenv("BB_PROXY_URL", "http://a:b@bd.proxy.example:8000")
    monkeypatch.setenv("GITHUB_ENV", str(env))
    monkeypatch.setattr(P, "pc_is_reading", lambda: False)
    monkeypatch.setattr(P.subprocess, "Popen", lambda *a, **k: None)
    monkeypatch.setattr(P, "_wait_port", lambda *a, **k: True)
    P.start()
    text = env.read_text()
    assert "BB_PROXY=http://127.0.0.1:8899" in text and f"NEWS_MACHINE={P.PROXY_MACHINE}" in text
    assert len(P.PROXY_MACHINE) <= 12              # step_runs.machine is String(12)


def test_no_database_means_the_pc_is_treated_as_silent(monkeypatch):
    """Doubt costs a little bandwidth; the other way round costs a day of BB data that cannot be fetched again."""
    import db
    monkeypatch.setattr(db, "get_session", lambda: (_ for _ in ()).throw(RuntimeError("no db")))
    assert P.pc_is_reading() is False


def test_the_refresh_workflows_wire_the_proxy_and_keep_github_off_it():
    for wf in ("hourly_refresh.yml", "full_refresh.yml"):
        src = open(os.path.join(_ROOT, ".github", "workflows", wf), encoding="utf-8").read()
        assert "secrets.BB_PROXY_URL" in src and "python -m fetchers.bb_proxy start" in src, wf
        assert "NO_PROXY=" in src and "api.github.com" in src, wf


def test_the_pc_installer_runs_the_jobs_when_nobody_is_signed_in():
    """The PC at the sign-in screen after a restart read nothing until someone signed in."""
    src = open(os.path.join(_ROOT, "install_news_task.ps1"), encoding="utf-8").read()
    for needle in ('"S4U"', "-AtStartup", "-RestartCount", "RTCWAKE"):
        assert needle in src, needle


def test_every_chrome_launched_for_bb_has_no_window():
    """The owner must never see Chrome pop up when a scheduled job runs. Off-screen positioning still flashed a window and a
    taskbar button; every BB Chrome must be made headless through bb_session.quiet_chrome."""
    import re
    for dirpath, _d, files in os.walk(os.path.join(_ROOT, "fetchers")):
        for f in files:
            if not f.endswith(".py"):
                continue
            src = open(os.path.join(dirpath, f), encoding="utf-8").read()
            for m in re.finditer(r"(\w+)\s*=\s*uc\.ChromeOptions\(\)", src):
                assert f"quiet_chrome({m.group(1)})" in src, f"{f}: a Chrome launch that would show a window"


def test_quiet_chrome_is_headless_unless_debugging(monkeypatch):
    from fetchers.bb_session import quiet_chrome
    monkeypatch.delenv("BB_CHROME_VISIBLE", raising=False)
    o = _Opts()
    assert quiet_chrome(o) is True and "--headless=new" in o.args
    monkeypatch.setenv("BB_CHROME_VISIBLE", "1")
    o = _Opts()
    assert quiet_chrome(o) is False and o.args == []
