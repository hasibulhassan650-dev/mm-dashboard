"""The cloud clock (docs/cloud_clock.sql) is what keeps data fresh while the PC is off: Supabase pg_cron starts the
GitHub refresh workflows through the API because GitHub drops most of its own scheduled runs (1-3 of 24 a day).
If a workflow it names is renamed or loses workflow_dispatch, the clock fails silently (GitHub answers 404/422),
so the build fails instead. The repo is public, so the file must never carry a real token."""
import pathlib, re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SQL = (ROOT / "docs" / "cloud_clock.sql").read_text(encoding="utf-8")


def test_every_workflow_the_clock_starts_exists_and_accepts_an_api_start():
    named = re.findall(r"clock\.dispatch\('([\w.-]+)'\)", SQL)
    assert set(named) >= {"hourly_refresh.yml", "full_refresh.yml"}, named
    for wf in named:
        path = ROOT / ".github" / "workflows" / wf
        assert path.exists(), f"cloud clock starts {wf}, which does not exist"
        assert "workflow_dispatch" in path.read_text(encoding="utf-8"), f"{wf} cannot be started by the clock"


def test_the_clock_never_carries_a_real_token_and_stays_private():
    assert not re.search(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}", SQL)
    assert "PASTE_TOKEN_HERE" in SQL
    assert "revoke all on schema clock from public, anon, authenticated" in SQL   # REST API can't trigger it
