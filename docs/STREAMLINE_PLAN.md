# MM Dashboard — Diagnose, Structure & Streamline: Master Plan (to be executed by Sonnet, one work package per session)

Written 01-Dec-2026 from three read-only inventories (backend, tests/CI/ops, frontend) and a design pass. Owner decisions taken
01-Dec: **delete legacy code**, **turn on the fair bond-forecast comparison**, **gate the whole API**, **PC sends alerts, GitHub backs up**.

## Context
The system is accurate today (validate 0 defects, 1,619 tests green) but grew by incident, and the inventory found structural
risk the tests do not see:
- **Silent failures:** no full refresh or backup has completed on the PC since 26-Nov (full runs killed by shutdowns or skipped
  because the hourly run held the lock; at sign-in all tasks fire in the same second) and nothing alerted. GitHub delivered only
  2–6% of its frequent scheduled runs (sentinel 21 of ~360), so every GitHub-scheduled alert is unreliable.
- **No CI runs the tests** (they run only by hand). `config.py` loads `.env`, so a local test run has the PRODUCTION
  `DATABASE_URL` set; a test that forgets to patch `get_session` touches production. A git-ignored root `test_omo.py` launches
  Chrome against BB if pytest collects from the repo root.
- **Giant modules:** `validate.py` 1,857 lines (one 1,720-line function, ~50 check sections), `engines/pipeline.py` 2,107
  (~12 concerns), `weekly_fetch._run` ~775 lines, `db.py` 1,422, `frontend/lib/api.ts` 1,172.
- **Duplication across the api/ deploy boundary** (15 pairs, ~6 unguarded; `_normalise_pg_driver` copies already differ; the
  working-day rule in `api/routers/freshness_logic.py` ignores declared working Saturdays); 4 dataset registries.
- **Dead code:** legacy Streamlit (`dashboard/` 1,840 lines, `store/`, `export/`, `fetcher/`, `ui/`), 8 dead root scripts,
  Railway leftovers, unused config constants; frontend: 6 unused components, 3 unused getters, formatters duplicated 3–8×,
  7–9 independent browser polls of `/api/meta/status` per page, pages fetching 3,650 days to show 90.
- **Test fragility:** 25 files put `api/routers` on `sys.path` (shadows the `forecast/` package and can shadow `db`); 7+
  tests mix `date.today()` with fixed 2026 dates; many tests pin exact source strings.
- **Knowledge only in memory notes:** no operations runbook (secret rotation in 3 places, task re-install, alert meanings).

Outcome: a safety net first (CI, test isolation from production, frozen clock, golden verdict), then the urgent reliability,
alerting and security fixes, then mechanical streamlining that is proven behaviour-preserving, then the backlog.

---

## How to execute this plan with Sonnet

**First session only (WP-00)** copies this file into the repo as `docs/STREAMLINE_PLAN.md`; from then on the repo copy is the
source of truth and each session ticks its WP and appends one line to its "Log".

**Prompt to paste at the start of every Sonnet session:**
> Read `docs/STREAMLINE_PLAN.md` (sections "Global rules" and "Session protocol", then only WP-<id>). Do WP-<id> and nothing else.
> Follow the Session protocol exactly. If anything in the WP does not match the code, stop and report instead of improvising.

**Session protocol (every session):**
1. `git status --short` must show only known untracked/owner files (`.gitignore` owner edit, `deep_audit.md`). Otherwise stop and report.
2. `git pull`; check no PC refresh is running before touching tasks or `weekly_fetch.py` (PowerShell:
   `Get-ScheduledTask -TaskName "MM Dashboard*" | Select TaskName,State`).
3. Baseline: `$PY -m pytest tests -q -p no:cacheprovider` (with `set -o pipefail`) and `cd frontend && npx tsc --noEmit`, note counts.
4. Do the WP's steps in order. After each step that changes behaviour-relevant code, re-run the WP's targeted tests.
5. Every new guard test gets ONE mutation check (break the line it guards, see the test fail, restore with `git checkout -- <file>`).
6. Full suite + tsc + `$PY validate.py` (must stay `ok: true`, or match the WP's declared change). Golden test once it exists (WP-04).
7. Commit (one WP = one or a few commits) with the attribution line your session's instructions give; push (never force-push).
8. Tick the WP in `docs/STREAMLINE_PLAN.md`, add a Log line (date, commit, test count, anything deferred). Stop.
9. Budget: if the session nears ~150k tokens, commit what is green, write "STOPPED AT step N" in the Log, stop.

## Global rules (hard constraints learned the hard way — never break)
1. **Python:** always `$PY = C:\Users\User\AppData\Local\Programs\Python\Python311\python.exe` (in bash:
   `/c/Users/User/AppData/Local/Programs/Python/Python311/python`). The `python` on PATH is a 3.12 with none of the packages.
2. **Repo is PUBLIC:** never commit or print a secret, connection string or key. Secrets live in `.env`, GitHub secrets, Vercel env.
3. **Never run `init_db()`/DDL or ad-hoc writes against production by hand** (blocked by policy; the schema migrates at the start of
   every PC `weekly_fetch`). Production data changes only through the project's own writers, and only when a WP says so.
4. **Never fetch from Bangladesh Bank by hand** (its F5 firewall throttles the PC). Develop parsers from stored data
   (`press_releases.body_text`, fixtures, local backups in `%LOCALAPPDATA%\mm_dashboard\backups\`).
5. **`api/` cannot import root modules.** API logic goes in `api/routers/*_logic.py`; root code may load api logic by file path.
6. **Accuracy:** never fabricate; unsure = PENDING plus evidence (`data/seeds/known_absences.yaml`, `calendar_decisions.yaml`); desk
   entries are never BB data; news is shown, never summed into BB tables.
7. **Refactors must not change any published number.** A WP that changes a number says so, shows a before/after diff, and was
   owner-approved (the decisions above count). The golden verdict test (WP-04) must stay identical in every refactor WP.
8. **Scheduled tasks:** re-registering (`install_news_task.ps1`) kills a running job (exit 0xC000013A = killed, not a crash). Check
   state first. Never `git stash` while another session/agent may be editing.
9. **Editing:** files mix CRLF/LF; use the Edit tool, not shell rewrites. Python heredoc edits have corrupted files before
   (`\b` became a backspace, `\n` became a real newline): verify with tests after any scripted edit.
10. **Frontend:** this Next.js has breaking changes; read `frontend/node_modules/next/dist/docs/` before using any Next API you have
   not seen in the repo. Several Python tests pin exact frontend strings (`test_desk_cache`, `test_timestamps`, `test_doctor_p0`,
   `test_tenor_coverage`, `test_news_api`, `test_forecast_*`, `test_deploy_region`, `test_source_links`, `test_navigation`,
   `test_theme_tokens`, `test_security_layers`): update the test in the same commit when a WP legitimately moves a string.
11. **One WP per session**, in dependency order (table below). Never "improve adjacent code". Never run two WP sessions at the same time
   (one shared checkout; the PC's scheduled tasks also run from this working tree, so a half-edited file is live code).
12. **Uncommitted work is live:** the PC tasks execute the working tree. Keep every intermediate state runnable; commit green states often.

---

## Work packages

Legend: **[B]** behaviour-preserving (golden must not change) · **[C]** changes behaviour/numbers (declared) · **[O]** owner action.

Execution order = table order (top to bottom). A WP may start only when every WP in "Depends" is ticked.

| # | WP | Title | Type | Depends | Size |
|---|---|---|---|---|---|
| 1 | 00 | Baseline diagnosis + plan into repo | B | – | S |
| 2 | 01 | Test isolation: pytest.ini, conftest, no production DB, api-module loader | B | 00 | M |
| 3 | 02 | CI workflow running tests + tsc on every push | B | 01 | S |
| 4 | 04 | Golden snapshot harness (frozen SQLite copy + freezegun + verdict equality) | B | 01 | M |
| 5 | 10 | Full-run reliability + "no full run / no backup" alarms | C | 04 | M |
| 6 | 14 | Forecast: ANCHOR_AS_OF_RUN on | C | 01 | S |
| 7 | 12 | Gate the whole API (secret header, Next proxy route, sentinel/watchdog send the key) | C+O | 04 | L |
| 8 | 13 | Remove the public password-hash fallback (fail closed) | C+O | 12 + owner env | S |
| 9 | 11 | PC is the alert sender (`engines/alerts.py`, lease, GitHub backup) | C | 10, 12 | L |
| 10 | 20 | Delete legacy code and dead scripts | B | 04 | M |
| 11 | 22 | Requirements pinned and aligned | B | 20 | S |
| 12 | 21 | Operations runbook + stale docs fixed + lessons into git | B | 11, 20 | M |
| 13 | 03 | One clock (`clock.py`), call sites migrated, date-fragile tests fixed | B | 04 | M |
| 14 | 30 | One shared-logic mechanism across the api/ boundary | B | 03 | M |
| 15 | 31 | One dataset registry (generated sources) | B | 30 | M |
| 16 | 32 | One definition of fetch windows and staleness thresholds | B/C | 30 | S |
| 17 | 40 | Split validate.py into a checks/ package (one family per session) | B | 03 | L×4 |
| 18 | 41 | Split engines/pipeline.py into a package (re-exports kept) | B | 04 | L×2 |
| 19 | 42 | weekly_fetch steps as a registry | B | 41, 10 | M |
| 20 | 43 | One Chrome/driver factory; db.py migrations extracted | B | 41 | M |
| 21 | 50 | Frontend data layer: api.ts split, every getter `T \| null`, `<Unavailable>` | C | 12 | L |
| 22 | 51 | One status store (single poll via the Next proxy) | B | 50 | M |
| 23 | 52 | One formatting/date/tenor module + lint ban | B | 50 | M |
| 24 | 53 | Components: delete unused, shared Delta, ONE net-OMO function | C | 52 | M |
| 25 | 54 | Bounds endpoints (stop 3,650-day fetches), per-route loading/error | B | 50 | M |
| 26 | 55 | Accessibility + light-theme contrast | C | 52 | S |
| 27 | 60 | Workflows streamlined | B | 11 | M |
| 28 | 61 | Announcer lease + log rotation + temp cleanup | B | 11 | S |
| – | 70 | Data-accuracy backlog (needs BB papers) | O | – | – |

S ≈ under 40k tokens, M ≈ 40–100k, L ≈ 100–150k (split across sessions where marked ×N; each sub-session ends green and committed).

---

### WP-00 Baseline diagnosis + plan into repo [B]
- Copy this plan to `docs/STREAMLINE_PLAN.md` (add a "Log" section at the end).
- Create `docs/STATUS.md` with a dated baseline table, filled from READ-ONLY commands only:
  pytest count; tsc result; `$PY validate.py` (ok, issue/waiting/notice counts); `$PY audit.py --window 180` summary;
  scheduled tasks (state, last run, last result); latest `step_runs` row per (step, machine) via a SELECT;
  last `backup` step row; list of `%LOCALAPPDATA%\mm_dashboard\backups\`; open GitHub issues (`gh issue list --state open`);
  GitHub workflow delivery last 7 days (`gh run list --limit 200 --json workflowName,createdAt`).
- Do NOT run `deep_audit.py`/`canary.py`/`digest.py` (they write). Acceptance: STATUS.md committed; nothing else changed.

### WP-01 Test isolation [B]
Why: local runs carry the production `DATABASE_URL` (`config.py` loads `.env`); 25 test files mutate `sys.path`.
- Add `pytest.ini`: `testpaths = tests`, `addopts = -p no:cacheprovider` (stops collection of the git-ignored root `test_omo.py`, which launches Chrome).
- Add `tests/conftest.py` that, BEFORE any project import: sets `DATABASE_URL=sqlite:///:memory:` and a sentinel env
  (`MM_TEST=1`); patches `db.get_engine` so any `postgresql` URL raises `RuntimeError("tests must not touch production")`.
  Check how `config.py`/`db.py` read `DATABASE_URL` (config.py:10-13, db.py `_engine`/`get_engine`) so the override wins over `.env`.
- Add `tests/_apiload.py` (or a conftest fixture) `load_api(rel_path)` using `importlib.util.spec_from_file_location` (pattern
  already in `validate.py` `_load_freshness_logic` and `tests/test_fx_news_reconcile.py`). Convert the 25 files that do
  `sys.path.insert/append(... "api", "routers")` to it, one commit per ~8 files. Keep `forecast/` importable: add an empty
  `forecast/__init__.py` (check `python -m forecast.run_forecast` still works; `.github/workflows/forecast_weekly.yml`).
- Add `requirements-dev.txt` (`pytest`, `freezegun`, `coverage`, pinned to the installed/compatible versions).
- Acceptance: suite green; a test that tries `get_session()` without patching fails loudly; `grep -rn "sys.path.*routers" tests` returns nothing.
- Mutation check: remove the conftest override → the guard test fails.

### WP-02 CI on every push [B]
- `.github/workflows/tests.yml`: on `push` and `pull_request`; ubuntu-24.04; Python 3.11 + `pip install -r requirements.txt -r requirements-dev.txt`
  (+ `api/requirements.txt` if tests import fastapi); `pytest`; Node (version from `frontend/package.json` engines or 20) `npm ci` + `npx tsc --noEmit`
  in `frontend/`. No secrets, `permissions: contents: read`, `timeout-minutes: 20`. Push-triggered runs are delivered reliably (unlike schedules).
- `tests/test_selfsustaining.py:83-109` requires the integrity gate in any workflow containing `DATABASE_URL:` — this one has none.
- Acceptance: the workflow passes on the push that adds it (`gh run watch`).

### WP-03 One clock [B]
- New root `clock.py`: `utcnow()`, `today()`, `now()`, `frozen(dt)` (context manager for tests). `today()` stays MACHINE-LOCAL, which preserves
  today's behaviour (PC = Dhaka date, GitHub/Vercel = UTC date); write that mismatch into `docs/STATUS.md` as a separate finding, do not "fix" it here.
- Migrate one file per commit, golden test green after each: `validate.py` (15 sites), `engines/step_ledger.py`, `engines/bb_outage.py`,
  `engines/absences.py`, `engines/drift.py`, `engines/aggregation.py`, then `engines/pipeline.py` (18 sites). Add a ratchet test that AST-scans the
  migrated files and fails on any raw `date.today()`/`datetime.now()`/`utcnow()`; extend its file list as files are migrated. When validate's whole
  import closure is clean, the golden capture switches from freezegun to `clock.frozen`.
- API code (`api/routers/*`, ~35 `date.today()` uses, UTC on Vercel) gets `api/routers/shared/clock.py` in WP-30, not here.
- Fix the date-fragile tests to freeze the clock: `test_clear_open_problems.py` (:28 vs :86/:161), `test_omo_coverage.py` (:13 vs :34-47),
  `test_news_watch_guard.py` (:23 vs :91-113; breaks ~29-Apr-2027), `test_absences.py:224-304`, `test_omo_ledger_absences.py:180-197`,
  `test_guardian.py` TestSeverity, `test_known_absences.py` after-grace, `test_reconciliation.py`, `test_audit_sep2026.py` (TODAY-33, `while d <= TODAY`).
- Acceptance: run the suite under 5 frozen dates (a Friday, a Saturday, a Sunday, 31-Dec, 29-Apr-2027) via an env var the conftest reads; all green.

### WP-04 Golden snapshot harness [B] — design: see "Design notes A" below.

### WP-10 Full-run reliability + alarms [C] — design: see "Design notes B".

### WP-11 PC is the alert sender [C] — design: see "Design notes C".

### WP-12 Gate the whole API [C+O] — design: see "Design notes D".

### WP-13 Remove the public password-hash fallback [C+O]
- Owner first: set `AUTH_SECRET` (random 32+ bytes) and `SITE_PASSWORD` (strong) in the Vercel **site** project; redeploy.
- Then: `frontend/lib/auth.ts` `authSecret()` and `verifyPassword()` stop falling back to `PASSWORD_SHA256`; delete the constant; when
  `AUTH_SECRET`/`SITE_PASSWORD` is missing the login route returns 503 "site not configured" (fail closed). Update
  `tests/test_security_layers.py` to assert no 64-hex constant remains in `auth.ts`.
- Acceptance: owner logs in with the new password; old cookies are invalid (secret rotated).

### WP-14 Forecast fair comparison on [C]
- `forecast/run_forecast.py:127` `ANCHOR_AS_OF_RUN = True`; regenerate `frontend/lib/forecastMethod.json`
  (`$PY -m forecast.method_spec --write`); run `$PY -m forecast.run_forecast --dry-run` and paste the per-tenor verdict table into the commit message.
- Expected (dry run of 26-Nov): every bond curve verdict established → unproven; bond curve MAE ~25–30 → ~33–37 bps; page recommends naive on bonds.
- Acceptance: tests green; next Thursday `forecast_weekly` run publishes; research page shows the new verdicts.

### WP-20 Delete legacy code [B]
For each item: `grep -rn` for imports/references across `*.py`, `.github/`, `*.ps1`, `frontend/`, `tests/` FIRST; delete only with zero
live references; one commit per group.
- Streamlit stack: `dashboard/`, `streamlit_app.py`, `date_utils.py` (verify only dashboard uses it), `.devcontainer/` (launches streamlit, opens a missing README).
- Orphan packages: `store/`, `export/` (check `export_registry` is under api/routers, unrelated), `fetcher/`, `ui/`, `engine/` and `parser/` (pycache only).
- Dead root scripts: `backfill_callmoney.py`, `load_refrate_html.py`, `backfill_gsom.py` (superseded by `engines/pipeline.py backfill_secondary_gaps`),
  `db_simple.py` (+ its allowlist line `tests/test_selfsustaining.py:60`), `logging_config.py`, `run.py`; `fetchers/auction.py` shim (5 lines).
- Railway leftovers: `api/Procfile`, `api/nixpacks.toml`, `api/railway.json` (confirm Vercel uses `api/vercel.json`); fix `api/main.py` docstring.
- Tracked log `logs/mm_dashboard.log`: `git rm --cached`.
- Unused config constants (`BD_WORKING_WEEKDAYS`, `BD_WEEKEND_DAYS`, `GSOM_*_DL_URL`, `MAX_COUPON_RATE_PCT`, `MAX_APPROX_ERROR_PCT`, `MAX_ROLL_DAYS`, `UNIT_LABEL`),
  and the Streamlit `secrets.toml` reader / `HOME==/home/adminuser` branch in `config.py` and `db.py:24` — only after confirming no workflow relies on them.
- Generated reports `deep_audit.md`, `digest.md`, `verdict.json`: untrack + `.gitignore` (the workflows post them as issue comments; verify `deep_audit.yml`/`digest.yml` don't `git add` them).
- Leave alone: owner's `.gitignore` edit (last30days skill), `data/seeds/*`, `api/seeds/*`.
- Acceptance: suite + tsc green; `gh` workflows unaffected (grep); repo line count reported in the Log.

### WP-21 Operations runbook [B]
- `docs/OPERATIONS.md`: machines and what runs where (PC tasks table, GitHub jobs, Vercel); how to check/re-install PC tasks
  (and why exit 0xC000013A means killed); Python 3.11 rule; rotating `DATABASE_URL` (PC `.env`, GitHub secret, Vercel API env — all three);
  `gh auth` on the PC; every alert/issue label and what to do (data-integrity, uptime, digest, bb-announcement; validate tiers defect/waiting/notice;
  pc-silent, fx-news, auction-notice, omo-coverage, news-nature...); backups (location, verify, restore); BB F5 facts and "never hammer BB";
  known absences process; how a BB release is read (press list → body_text → parsers).
- `docs/LESSONS.md`: the incident lessons from the auto-memory index, sanitised (no secrets/personal data), one paragraph each.
- Fix stale docs: `DEPLOY_STEPS.md` (9 AM pipeline, Administrator path, migrate_to_supabase, 19:00 only, Calendar Watch missing),
  `install_news_task.ps1` header ("Two background jobs", removal lines for all four), `weekly_fetch.py:4` ("Saturday 10 PM"),
  `.github/workflows/full_refresh.yml:3` and `treasury_backfill.yml:4-6` (claim BB lets GitHub in), `frontend/README.md` (boilerplate),
  `frontend/UIUX_POLISH_PLAN.md` + `CLAUDE_DESIGN_BRIEF.md` (mark done/stale or delete), `frontend/lib/auth.ts:18` reference.
- Acceptance: docs only; tests green.

### WP-22 Requirements [B]
- Root `requirements.txt`: pin to the versions installed in Python 3.11 (`$PY -m pip freeze`), SQLAlchemy `==2.0.36` to match `api/requirements.txt`
  (root's own comment: 2.1 broke the data jobs); add `python-dotenv`, `curl_cffi` (remove the ad-hoc install in `refresh_watchdog.yml` or delete that workflow in WP-60);
  drop `streamlit`, `plotly` (after WP-20), `tenacity`, `scipy` only if `grep -rn "import scipy\|from scipy\|tenacity"` finds nothing (forecast may need scipy: check `requirements-forecast.txt`).
- `install_news_task.ps1` Find-ProjectPython: also import `dotenv`.
- Acceptance: fresh venv `pip install -r requirements.txt -r requirements-dev.txt` + suite green (do it in CI, WP-02 workflow).

### WP-30 One shared-logic mechanism across the api/ boundary [B]
- Create `api/routers/shared/` (`__init__.py` + pure modules, stdlib/sqlalchemy only): `money.py` (CRORE_TO_MILLION, fiscal_year), `news_sql.py`
  (SUMMABLE_SQL, CONFIRMED_SQL), `calendar_rules.py` (weekend, previous_working_day, required_date — move `freshness_logic.py` here),
  `status_rules.py` (RUN_STALE_HOURS family, PC_RECENT_HOURS with the documented 14 vs 36 reason), `buyback.py` (window 3 before / 21 after).
- One root helper `engines/apishared.py`: `load(name)` → module (importlib by path; cache); replace `validate.py` `_load_freshness_logic`, the
  reconcile_logic loader, `engines/morning_brief.py:26` sys.path hack.
- Root copies become imports from `engines.apishared.load(...)` (engines/liquidity_news SUMMABLE/CONFIRMED, config CRORE_TO_MILLION/fiscal_year,
  validate buyback window, news_logic/liquidity_news fiscal-year start, sentinel/digest/meta RUN_STALE_HOURS).
- Pairs that cannot move get an equality test now: `_normalise_pg_driver` (api/db.py:12 vs config.py:35 — they ALREADY differ: reconcile first, report the diff),
  `_bb_outage` (meta:129 vs engines/bb_outage), CLOSURE_SQL (securities:165 vs calendar_utils), `_AMT` order (schedule_logic/flows:157 vs outflow.best_outflow).
- Working-day rule: `calendar_rules` must honour declared working Saturdays and holidays when the caller passes them; validate passes them; API callers pass none (document).
- `_d()` defined 10× in api/routers → `shared/dates.py`.
- Acceptance: golden identical; equality tests each mutation-checked; no file in `api/` imports root.

### WP-31 One dataset registry [B]
- `api/routers/shared/datasets.py` holds the single list (key, table, date column, cadence, step, label, BB URLs, cite) — move
  `engines/expectations.DATASETS` there (expectations keeps its classes and re-exports), derive `meta._SOURCES`, `status_logic.STEP_OF`, `digest._SERIES` from it.
- Key mismatch: meta uses `fx` where others use `fxauction`; frontend reads meta keys (`UpdateStatus.tsx` ORDER, `fresh.fx` in `app/fx/page.tsx`): rename
  with the frontend in the same commit and keep the API returning both keys for one deploy cycle.
- `frontend/lib/sources.ts` SOURCES table generated from the registry (`$PY -m tools.gen_sources --write` → `frontend/lib/sources.generated.json`,
  pattern of `forecast/method_spec.py` + equality test); `PAGE_SOURCES` stays hand-written.
- Acceptance: golden identical; `test_source_links` + new equality test green.

### WP-32 Fetch windows and thresholds [B/C]
- One table of fetch windows per mode in `weekly_fetch.py` (or `config.py`): light (35/35/1/20/20/1) and full (200/220/2/90/90/1);
  `full_refresh.yml` (45/60/2/40/40/2 today) and `hourly_refresh.yml` and the `$light` block of `install_news_task.ps1` set only `FETCH_MODE`.
  Declare the GitHub full-window change [C] in the commit (it reads less; GitHub is CAPTCHA'd anyway).
- Staleness thresholds (50 min, 6h, 10h, 14h, 36h across watchdog/sentinel/digest/meta/UpdateStatus.tsx) → `shared/status_rules.py`, each named for its meaning.

### WP-40 Split validate.py [B] (4 sessions) — target structure: see "Design notes A".

### WP-41 Split engines/pipeline.py [B] (2 sessions)
- `engines/pipeline/` package: `storage.py` (upserts, isolated writes, quarantine), `auctions.py` (confirm_auctions_from_results, twin merge,
  yield labels, `_UNCALENDARED`), `omo_store.py` (`_store_omo_txns`, `_store_omo_day`, date inference), `gsom.py` (gap-fill, backfill_secondary_gaps),
  `runners.py` (run_*_fetch, source registry), `press.py` (store_press_bodies, read_sukuk_notices, store_press_rows), `flows.py` (rebuild_daily_flows, run_pipeline).
- `engines/pipeline/__init__.py` re-exports EVERY name tests and modules import today (grep `from engines.pipeline import` and `engines.pipeline.` across repo; include private names).
- Move code verbatim; no logic edits. Acceptance: golden identical; suite green; `git diff --stat` shows moves only.

### WP-42 weekly_fetch steps as a registry [B]
- Replace the ~22 inline fetch blocks in `_run()` with a list of `Step(name, runner, light: bool, on_change)` and one loop that does try/note_step/_settle
  (keep `note_step`, `STEP_ERRORS`, `_settle` semantics; `tests/test_doctor_open_failures.py` registry guard must keep passing: adapt its parser to the registry).
- Keep the start-up guard (init, sequences, holidays), the backup, doctor, ledger, integrity, guardian order.
- Acceptance: a dry run with every runner monkeypatched records the same step_runs rows (names, order, statuses) as before (write that test first).

### WP-43 Driver factory + migrations module [B]
- `fetchers/bb_session.py`: one `make_driver()` and one `chrome_major_version()`; replace the 3 `_chrome_major_version` copies and the 4 separate driver builds.
- `db_migrations.py`: the 94-statement list + `_already_applied` + `_postgres_schema_facts`; `db.init_db()` calls it. Models stay in `db.py`.

### WP-50 Frontend data layer [C]
- Split `frontend/lib/api.ts` into `lib/api/` (`client.ts` get/cache/header, one file per domain, `types.ts`), keeping `import { api } from "@/lib/api"` working (index re-export).
- Every getter that swallows into an empty/zero shape returns `T | null` instead (schedule, auctionSheet, auctionBook, omoMaturityLadder, freshness, forecast*,
  layout ticker getters with `.catch(()=>[])`); pages render `<Unavailable>` (existing component) for null. Delete unused getters `omoSummary`, `scheduleDetail`, `flowsForecast`.
- Fix `islamic/page.tsx:111` and `components/LiquidityInsights.tsx:108` hrefs → `safeHref`; extend `test_security_layers.py` to scan every `href={` fed by data.
- Acceptance: tsc; for each page, a failing API renders an explicit "unavailable" (add a python source test that no getter body contains `return []`/`return {` in a catch without `unavailable`).

### WP-51 One status store [B]
- `StatusProvider` (client context, one 120 s poll) mounted in AppShell; `useStatus()` reads the context. Replace the independent loops in AppShell banners,
  `UpdateStatus.tsx`, `DataWarning.tsx`. After WP-12 the poll goes through the Next proxy route.

### WP-52 One formatting module [B]
- `lib/format.ts` is the only home for number/date formatting: fixed locale (decide 'en-IN' grouping vs 'en-US' once; today 90 calls use the viewer's locale),
  `Asia/Dhaka` dates; merge month arrays (format:5, terminal:51, schedule:17), date shifting (8+ copies → `lib/daterange.ts`), tenor sorting (3 → `lib/tenor.ts byTenor`),
  `fmt/n2/DASH` copies, ExportAll `ok()` → `safe.tracker`. Delete unused exports (OMO_CATS, shortMonth, sparseLabels).
- ESLint rule (no-restricted-syntax) banning `toLocaleString`/`toFixed` outside `lib/format.ts`; fix violations file by file across sessions if needed.

### WP-53 Components [C]
- Delete unused: DeployStatus, OmoOutstandingChart, PeriodSelector, YieldCurveChart, CallMoneyView, GenericView (re-grep first).
- `<Delta>` gains `dp` and `abs` props; replace the 6 inline SVG copies (callmoney:51, fx:78, fxmarket:61, refrate:79/84, repo:57).
- **Accuracy:** net OMO liquidity is computed twice and differently (`lib/analytics.netLiquiditySeries` treats a missing direction as injection → /omo;
  `lib/terminal.omoNetSeries` → Overview). One function, tested against the API's own net (api/routers/omo_logic.py / liquidity_logic.py sign rule);
  `analytics.bidToCover` adopts the API's 1.00 rule. Declare any changed figure.

### WP-54 Data volume + boundaries [B]
- Add `/api/<series>/bounds` (min/max date) endpoints like yields' `yieldDateRange` for callmoney, refrate, repo, fxmarket, fx, fxRates, omo; pages fetch only the
  selected range (default view) instead of 3,650 days. Per-route `loading.tsx`/`error.tsx` for the heavy pages (research, drilldown, schedule, omo, yields).

### WP-55 Accessibility [C]
- `:focus-visible` styles, `prefers-reduced-motion` (ticker), InfoTip keyboard + Escape + aria-describedby, aria-expanded on toggles, LadderTable row keyboard access,
  light-theme contrast (`--warn` 2.44:1, `--pos` 2.6:1, `--fg-mute`): new token values ≥ 4.5:1 for text; `test_theme_tokens.py` extended to scan `lib/terminal.ts`, `error.tsx`, `loading.tsx`.

### WP-60 Workflows streamlined [B] (after WP-11)
- Remove `refresh_watchdog.yml` + `watchdog.py` (it compensates dropped GitHub schedules; the PC is primary now) — or keep only if WP-11 shows a need.
- Reduce `sentinel.yml`/`news_watch.yml` frequency to what GitHub actually delivers (hourly), add `timeout-minutes` to sentinel and keepalive,
  drop the duplicate integrity run (weekly_fetch.py:902 + gate), stop GitHub runs taking a throwaway backup (`backup_db.run_backup` only when machine == pc),
  replace the copied digest-issue shell (digest.yml:60-79, deep_audit.yml:100-115) and comment-hash shell (sentinel.yml:58-70, action.yml:126-145) with `engines/alerts.py` calls.
- `digest.py` and `canary.py` are labelled read-only but commit (digest.py:152-154, canary.py:202-203): make that explicit in the workflow names/comments or move the writes.
- Keep test-pinned workflow text in sync (11 test files read workflows; `test_selfsustaining.py:83-109`).

### WP-61 Announcer lease + hygiene [B]
- Three publishers (PC every 5 min, hourly_refresh, news_watch) list-then-create bb-announcement issues with no lock (announce.py:357-385): use the WP-11 DB lease.
- Rotate `logs/weekly_fetch.log` (4.1 MB, never rotated): `RotatingFileHandler` in the logging setup weekly_fetch uses.
- Clean Chrome temp dirs (`%TEMP%\scoped_dir*`, `HeadlessChrome*`) at the end of a run (only dirs older than a day).

### WP-70 Data-accuracy backlog [O] — needs BB papers, not code
1. 15-Sep-2026 10Y sale value 2,554.96 cr vs 2,500 × 100.353 = 2,508.83: BB result PDF.
2. Repo 9.5% effective date (policy history says 2-Aug; AR deals at 10% until mid-Aug): MPD circular.
3. 27-Oct AR 36.73 cr recorded as INFERRED 180D 35.00 deal of 30-Apr: re-read pr14059 once (PC, owner-triggered) to prove.
4. 31-Mar-2026 OMO release never held (omo-coverage notice): re-read or record as BB omission with evidence.
5. Reserves 2025-06 +23%/+30% jump (definition change?); monetary gaps (CPI 2025-11..2026-05, M2 from 2026-06); BGIIB EPR oddities (28-Jul 6M, 25-Aug 3M);
   call money Short Notice 7D 13.00% every Monday; DOMMR date convention (matches previous day's call money).
6. Press releases still unread by any parser: MPC minutes (POLICY), refinance-scheme releases (only if they state a disbursed/injected amount).

---

## Design notes A — Golden snapshot harness (WP-04) and validate.py split (WP-40)
New: `tests/golden/build_db.py`, `tests/golden/capture.py`, `tests/golden/synthetic_seed.py`, `tests/test_golden_verdict.py`; later `checks/`.
Real data never enters the repo (it is public; `backup_db.py:1-6`): the golden DB lives in `MM_GOLDEN_DIR` (git-ignored, on the PC); the test
**skips loudly** when it is absent, and a committed synthetic seed covers CI.
1. `build_db.py` (do NOT use `backup_db.restore` for this: on SQLite it stores booleans as the text 'True'/'False', which SQLAlchemy reads as True,
   datetimes keep a 'T' separator that mis-orders same-day rows, and it runs one SELECT per row): create the schema with `db.Base.metadata.create_all`
   (never `init_db`, it runs Postgres DDL), read the newest verified backup (`backup_db.verify`), coerce each CSV value by its column type ('' → None),
   bulk-insert with `table.insert()`, write `meta.json` (manifest sha256, `frozen_utc` = the backup's `taken_utc`, +6h offset).
2. `capture.py`: runs in a fresh subprocess (no module state leaks) with `DATABASE_URL=sqlite:///<temp copy>`, a dead proxy env, and
   `freezegun.freeze_time(frozen_utc, tz_offset=6)`; prints `validate.integrity_check()` as ordered JSON.
3. `test_golden_verdict.py`: compares ORDERED JSON (order is observable: the alert title takes the first escalation; `add()` caps findings per rule by
   prefix, validate.py:167); asserts two captures are equal; asserts `limit_per_rule=7` gives a DIFFERENT verdict (proves the test is not vacuous);
   `MM_GOLDEN_UPDATE=1` re-blesses. Run once under `coverage`: every check block that never executes, or only hits its `except` on SQLite, gets a
   synthetic seed row so the golden really covers it.
4. Pipeline golden (for WP-41/42): on a copy of the DB run `rebuild_daily_flows` (pipeline.py ~:1855), `confirm_auctions_from_results` (~:456),
   `propagate_calendar_change` (~:59); dump `daily_net_flow`, `auction_events`, `maturity_events`, `coupon_events` sorted, without `id`/`*_utc` columns.
5. Re-bless the golden only in a WP that declares a behaviour change (WP-10 adds checks → re-bless there, and say so in the commit).

**validate.py split (WP-40, 4 sessions):** `checks/context.py` holds `Ctx` (session from `validate.get_session` — 34 tests monkeypatch it — plus
`q`, `add`, `today`, `outage`, and the helpers at validate.py ~:835-882 moved verbatim). `checks/__init__.py` holds `REGISTRY`, a list of functions in
today's SOURCE ORDER (a module may register several: the OMO blocks sit at ~:274, :332, :401, :707, :1446, :1677). Modules one per family: yields,
ladder, omo, calendar, auctions, markets, freshness, guardian, drift, announcements, buybacks, news, liveness, source_shape, cross_source, macro.
Migration: (1) move the whole try body (~:189-1814) verbatim into one registered function; (2) peel off ONE block per commit from either end;
(3) the runner adds NO try/except of its own (an unwrapped check must still abort the rest exactly as today); (4) keep `validate.text`,
`BGIIB_GRACE_DAYS`, `SUKUK_GRACE_DAYS`, `_holidays_set` and the module tail (~:1818-1851) in validate.py; (5) when a block's text moves, point the
tests that read validate.py source (`test_doctor_p0.py:51`, `test_freshness_lag.py:49`, `test_holidays.py:203`, and any `"..." in src` test) at
validate.py + `checks/`. Golden and full suite green at EVERY commit.

## Design notes B — Full-run reliability (WP-10)
Evidence: 01-Dec 19:20 the full run skipped behind a light run that had started 4 minutes earlier; the 28/29-Nov full runs never reached Step 15
(killed by shutdown); only the 21-Nov and 26-Nov backups exist; nothing alerted.
1. **Full run waits.** `weekly_fetch.py` ~:167-172: when a FULL run finds the lock busy, write `%TEMP%\mm_dashboard_refresh.full_pending`
   (its pid), retry `acquire_lock()` every 30 s for up to 50 min (light limit 40, full limit 120), remove the marker in `finally`; on timeout
   record a step row `pipeline: full refresh did not start - lock held 50 min by pid N`. Fix the log text at ~:170 (untrue for full-only steps).
2. **Light run yields.** A light run that holds the lock and sees a live full_pending pid finishes its current step, releases the lock and exits.
3. **Backup first.** In full mode move the backup (~:842-855) to just after start-up (it needs only the DB, ~10 s); keep `_settle("backup")`.
4. **New validate checks** (after pc-silent, ~:1372-1392, same working-day helper): last completed full run =
   `MAX(run_utc) FROM step_runs WHERE step='backup' AND machine='pc'`; judged only while the PC has rows <10 h old (pc-silent covers an off PC);
   >30 h and ≥1 working day → notice, ≥2 working days → defect `pc-full`. Same query `AND rows_stored > 0` = last real backup: >48 h → notice,
   ≥2 working days → defect `backup`. Message says "recorded" (a run killed after an early backup leaves no row).
5. **Staggered sign-in** in `install_news_task.ps1` (~:42/:76): `$logonDelay` per task (Liquidity PT1M, Calendar PT4M, Refresh PT8M). Note: catch-up
   runs (StartWhenAvailable) ignore these delays, and Full has no logon trigger, so step 1 is the real fix.
Tests: full waits then acquires; timeout records its row; live marker obeyed, dead marker ignored; validate cases in the style of `tests/test_pc_silent.py`.
Acceptance: the new check FIRES on today's data (no full run completed since 26-Nov) and clears after one completes; golden re-blessed with that diff.

## Design notes C — PC alert sender (WP-11)
New `engines/alerts.py` (stdlib at module level; SQLAlchemy imported lazily because `sentinel.yml` installs nothing), `db.AlertState` table,
`tests/test_alerts.py`; touches `weekly_fetch.py`, `.github/actions/integrity-gate/action.yml`, `.github/workflows/sentinel.yml`, `sentinel.py`.
- `load_verdict()` ports the crash verdict (action.yml ~:38-54); weekly_fetch's `{"ok": None}` (~:908-910) maps to it. `title()` ports ~:100-117,
  `body()` ports ~:121-135.
- **Fingerprint:** sha1 of the sorted, digit-stripped lines PLUS the unstripped `by_table` counts (stripping digits alone would fold 5Y/10Y and dates
  together and hide a new defect; today's raw-line hash emails on every age change).
- **`sync(label, failing, may_close, …)`** with an injectable gh runner (same pattern as announce.py ~:337): open issue → always edit title/body (edits
  do not email), comment only if the fingerprint changed AND ≥60 min since the bot's last comment AND <6 comments today; failing with no open issue →
  REOPEN the latest closed issue with that label, else create; passing → close only if `step_ledger.may_close` (~:258) allows, else edit the body (ports ~:71-92).
- **`db.AlertState`** (`name` PK, `holder`, `expires_utc`, `last_fp`, `last_comment_utc`, `last_ok_pc_utc`): holds dedupe state (reading
  `.comments[-1]` breaks as soon as the owner comments) and a 10-min lease via `INSERT … ON CONFLICT(name) DO UPDATE … WHERE expires_utc < :now OR holder = :me`
  (works on Postgres and SQLite). DB down → post anyway (fail open). New table → created by `create_all` at the PC's next start-up (rule 3).
- **GitHub as backup:** GitHub skips posting while `last_ok_pc_utc` is <2 h old. Exit codes unchanged (action.yml ~:151-155).
- CLI: `$PY -m engines.alerts integrity|uptime --verdict <file> [--stderr --context --fail-job]`.
- Wiring: `weekly_fetch.py` after the PipelineRun row (~:952) calls `alerts.run_pc(quality)`: integrity sync, then uptime sync from `sentinel.check()`;
  never raises. `action.yml` ~:27-155 shrinks to "validate + CLI" so its 7 calling workflows do not change. `sentinel.yml` ~:33-74 becomes the CLI and
  needs `DATABASE_URL` — `tests/test_selfsustaining.py:83-109` requires the integrity gate in any workflow with `DATABASE_URL:`: add the gate or adjust that
  test with a stated reason.
- Checks that exist only in sentinel.py (reachability ~:76-84, deploy staleness ~:86-122, data liveness ~:128-177) stay in sentinel.py and run on BOTH
  machines; "last commit touching api/ or frontend/" (~:95-96, :115-116) comes from `gh api repos/{owner}/{repo}/commits?path=frontend&sha=main&per_page=1`
  (the PC checkout may be stale), git as fallback.
- Tests (fake gh, SQLite): digit-only change → no comment; a new 10Y line beside a 5Y one → comment; closed issue is reopened, never duplicated; data ok
  with open failures → body edited, stays open; second comment within 60 min suppressed; GitHub with fresh PC heartbeat → zero writes, stale → posts;
  lease held/expired; DB down still posts; empty verdict file → validator-crash verdict; titles equal today's shell output; weekly_fetch runs alerts
  after writing the PipelineRun row.

## Design notes D — API gate (WP-12)
Names: header `X-Api-Key`; secret `API_GATE_KEY` set in FOUR places (Vercel API project, Vercel site project, GitHub secrets, PC `.env`); flag
`ENFORCE_API_KEY` on the API project only, default false.
1. `api/routers/gate_logic.py` `decide(path, given, key, enforce)`: exact `/health` always passes; key unset → 503 when enforcing (as desk.py ~:120-127);
   `hmac.compare_digest` match → pass; otherwise 401 when enforcing, else pass and log path + user-agent. `install(app)` adds an http middleware
   that reads env per request. `/docs`, `/redoc`, `/openapi.json` stay gated.
2. `api/main.py`: `install(app)` after app creation (~:27); `/health` (~:60-64) adds `"gate": "enforced"|"observing"`.
3. `frontend/lib/api.ts` `get()` (~:14-22): on the server (`typeof window === "undefined"`) call `BASE+path` with `apiHeaders()`; in the browser call
   `/api/data` + the path without its `/api` prefix, `no-store`, and send a 401 to `/login`. (Next replaces non-`NEXT_PUBLIC_` env vars with "" in client
   bundles, so browser callers `DataWarning.tsx:22`, `UpdateStatus.tsx:20`, `AuctionExplorer.tsx:31`, `ExportAll.tsx:21-43` need no edits.) `exportUrl`
   (~:27-46) and `app/export/page.tsx:18` become relative `/api/data/...` links.
4. New `frontend/app/api/data/[...path]/route.ts` (GET only; follow this Next version's route-handler docs for `ctx.params`): verify the session; allow
   only first segments matching the router prefixes in `api/main.py` (~:36-57) and segments matching `^[\w-]+$`; forward the query string; return
   `new Response(upstream.body, {status})` with `Content-Type` and `Content-Disposition` (keeps xlsx filenames); map an upstream 401 to 502 (else the
   browser loops to /login).
5. `frontend/proxy.ts` (~:25-36): for `/api/data/*` verify the cookie but do NOT re-issue it, and answer 401 JSON instead of redirecting (otherwise the
   2-minute status poll defeats the 30-minute inactivity logout).
6. Desk routes (`app/api/desk/mark` ~:44, `buyback` ~:44, `ping` ~:31) add `apiHeaders()`.
7. `sentinel.py` (~:41-56) and `watchdog.py` (~:61-68) send the header (without it `_age_minutes()` returns None and the watchdog dispatches a refresh every
   cooldown); add the secret to both workflows' env.
Tests: truth table for `decide`; a tiny FastAPI app with `install` under TestClient (no key 401, keyed unknown route 404, `/health` 200) — do not import
`api/main.py` in tests (api/db.py shadows db); AST check that `main.py` calls `install`; allowlist test: `API_GATE_KEY` appears only in `lib/api.ts` and
`app/api/**/route.ts`, never with `NEXT_PUBLIC_`, and the API host string only in `lib/api.ts`; sentinel sends the header; bundle proof: build with
`API_GATE_KEY=<canary>` and grep `frontend/.next/static` for the canary and the variable name — zero hits.
Rollout (never breaks the site): (1) owner sets the secret in all four places; (2) deploy API in observe mode; (3) deploy frontend + sentinel + watchdog;
(4) after 24 h with no keyless requests in the Vercel API logs, owner sets `ENFORCE_API_KEY=true` and redeploys (rollback = false + redeploy);
(5) verify `curl -i <api>/api/meta/status` → 401, keyed → 200, pages and one xlsx download work; (6) remove CORS (`api/main.py` ~:29-34), and sentinel
asserts unkeyed → 401 while `/health` says enforced. Risks: big ExportAll payloads now pass through two functions (test the 3,650-day OMO pull);
rotating the key = redeploy both projects together.

---

## Owner-only actions (collected)
1. Vercel site project: set `AUTH_SECRET` (random) and `SITE_PASSWORD` (strong), redeploy (before WP-13).
2. WP-12: set `API_GATE_KEY` (one random value) in the Vercel API project, the Vercel site project, GitHub secrets and the PC `.env`; after 24 h in
   observe mode set `ENFORCE_API_KEY=true` on the API project and redeploy.
3. PC: keep it signed in at 12:00 and 19:00 where possible; power plan "never sleep on AC" if it should run unattended.
4. If `DATABASE_URL` is ever rotated: update PC `.env`, GitHub secret `DATABASE_URL`, Vercel API env — all three (runbook, WP-21).
5. WP-70 papers (BB PDFs/circulars).

## Verification (every WP, plus end-to-end checks at milestones)
- Always: `set -o pipefail; $PY -m pytest tests -q -p no:cacheprovider`; `cd frontend && npx tsc --noEmit`; `$PY validate.py` → `ok: true`;
  golden test (after WP-04) identical for [B] WPs.
- After WP-02: CI green on push. After WP-10/11: run `Start-ScheduledTask "MM Dashboard Data Refresh Full"` when idle, confirm exit 0, a `backup` step row,
  and that a deliberately stale condition opens and then closes a data-integrity issue from the PC. After WP-12: live site works logged in; `curl` to the API
  without the header returns 401; with it 200; sentinel still green. After WP-14: next Thursday forecast run and research page verdicts.
- Milestone review after WP-04, WP-22, WP-43 and WP-55: re-run the three inventories (backend, tests/CI, frontend) and update `docs/STATUS.md`.

---

## Log
(one line per session: date · WP · commit · tests passed · anything deferred)
- 01-Dec-2026 · plan written (Opus) and copied here · WP-00 not started (its "copy the plan" step is already done; do the STATUS.md baseline)
