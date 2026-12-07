"""Supabase's free plan allows 5 GB of egress a month; Nov-2026 went over and the project faced a 402 lock-out on 23-Dec.
The cloud clock starts GitHub every hour, so GitHub must not repeat work the desk PC already did, must not dump the whole
database to a disk that is thrown away, and must not run the integrity check twice per job. Each rule below fails if a
change quietly brings the egress back; each also keeps the safe default (any doubt = do the work)."""
import datetime, pathlib
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import db as dbmod
import fetchers.bb_proxy as P

ROOT = pathlib.Path(__file__).resolve().parents[1]
NOW = datetime.datetime(2026, 12, 7, 15, 30)


def _ledger(monkeypatch, rows):
    eng = create_engine("sqlite:///:memory:")
    dbmod.Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    for minutes_ago, step, status, machine in rows:
        s.add(dbmod.StepRun(run_utc=NOW - datetime.timedelta(minutes=minutes_ago), machine=machine, step=step, status=status))
    s.commit()
    monkeypatch.setattr(dbmod, "get_session", lambda: sessionmaker(bind=eng)())


def test_github_skips_only_when_the_pcs_last_refresh_is_recent_and_clean(monkeypatch):
    _ledger(monkeypatch, [(55, "omo", "ok", "pc"), (55, "fx", "ok", "pc")])
    assert P.pc_covered(NOW) is True


def test_a_failed_step_in_the_pcs_last_refresh_means_github_still_reads(monkeypatch):
    # 7-Dec-2026: the PC's run recorded omo/policy/reserves 'failed' (database briefly read-only) - GitHub must fill in.
    _ledger(monkeypatch, [(55, "omo", "failed", "pc"), (55, "fx", "ok", "pc")])
    assert P.pc_covered(NOW) is False


def test_a_stale_pc_or_only_github_rows_means_github_reads(monkeypatch):
    _ledger(monkeypatch, [(80, "omo", "ok", "pc"), (5, "omo", "ok", "github")])
    assert P.pc_covered(NOW) is False


def test_no_database_means_github_reads(monkeypatch):
    monkeypatch.setattr(dbmod, "get_session", lambda: (_ for _ in ()).throw(RuntimeError("no db")))
    assert P.pc_covered(NOW) is False


def test_the_hourly_workflow_skips_every_heavy_step_when_the_pc_covered_the_hour():
    wf = (ROOT / ".github/workflows/hourly_refresh.yml").read_text(encoding="utf-8")
    assert "python -m fetchers.bb_proxy covered >> \"$GITHUB_OUTPUT\"" in wf
    for step in ("Run light refresh", "Data integrity gate", "Announce new BB releases"):
        block = wf.split(f"- name: {step}", 1)[1].split("- name:", 1)[0]
        assert "steps.pc.outputs.skip != 'true'" in block, step


def test_github_never_takes_a_backup_it_cannot_keep():
    src = (ROOT / "weekly_fetch.py").read_text(encoding="utf-8")
    step = src.split("Step 15: local backup", 1)[1].split("run_backup()", 1)[0]
    assert 'os.environ.get("GITHUB_ACTIONS") == "true"' in step


def test_the_gate_reuses_the_refreshs_verdict_instead_of_reading_the_database_again():
    gate = (ROOT / ".github/actions/integrity-gate/action.yml").read_text(encoding="utf-8")
    assert "if [ -s integrity.json ]" in gate and ".get('ok') is not None" in gate   # ok=null (crash) re-runs validate
    src = (ROOT / "weekly_fetch.py").read_text(encoding="utf-8")
    assert 'Path("integrity.json").write_text' in src
