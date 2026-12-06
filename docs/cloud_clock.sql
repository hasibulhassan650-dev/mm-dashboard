-- Cloud clock: Supabase starts the GitHub refreshes on time, so the dashboard keeps updating with the PC off.
--
-- Why: GitHub drops most scheduled runs (the hourly refresh fired 1-3 times a day, not 24, in Nov-Dec 2026),
-- but it does run workflows that are started through its API. Supabase's pg_cron is a real clock that runs
-- inside our database, and pg_net makes the API call. GitHub's runners read BB themselves (fetchers/bb_session.py
-- bb_request, verified 7-Dec-2026), so the PC is no longer needed for fresh data.
--
-- Run ONCE in the Supabase dashboard -> SQL Editor (owner only; never commit the token).
-- Step 0: GitHub -> Settings -> Developer settings -> Fine-grained tokens -> Generate:
--         repository access = only mm-dashboard; permission Actions = Read and write; nothing else.
--         Paste it below in place of PASTE_TOKEN_HERE, run, then clear it from the editor.

create extension if not exists pg_cron;
create extension if not exists pg_net;

-- Token lives in Supabase Vault (encrypted), never in a table or the repo.
select vault.create_secret('PASTE_TOKEN_HERE', 'github_dispatch_token');

-- Private schema: the Supabase REST API (anon/authenticated) can never call this.
create schema if not exists clock;
revoke all on schema clock from public, anon, authenticated;

create or replace function clock.dispatch(workflow text) returns bigint
language sql security definer as $$
  select net.http_post(
    url     := 'https://api.github.com/repos/hasibulhassan650-dev/mm-dashboard/actions/workflows/' || workflow || '/dispatches',
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || (select decrypted_secret from vault.decrypted_secrets where name = 'github_dispatch_token'),
      'Accept', 'application/vnd.github+json',
      'X-GitHub-Api-Version', '2022-11-28',
      'User-Agent', 'mm-dashboard-cloud-clock'),
    body    := '{"ref":"main"}'::jsonb);
$$;
revoke all on function clock.dispatch(text) from public, anon, authenticated;

-- Same times as the GitHub crons (UTC): light refresh every hour at :30, full refresh 04:00 / 11:00 / 18:00
-- (10:00 / 17:00 / 00:00 Dhaka). The workflows' concurrency groups queue a run that arrives while one is going.
select cron.schedule('mm-hourly-refresh', '30 * * * *', $$select clock.dispatch('hourly_refresh.yml')$$);
select cron.schedule('mm-full-refresh',   '0 4,11,18 * * *', $$select clock.dispatch('full_refresh.yml')$$);

-- Check it works (after the next :30): GitHub answers 204 to a good dispatch; 401/403/404 = token problem.
--   select created, status_code, left(content, 200) from net._http_response order by created desc limit 5;
--   select jobname, schedule, active from cron.job;
-- Stop it:  select cron.unschedule('mm-hourly-refresh'); select cron.unschedule('mm-full-refresh');
-- New token: select vault.update_secret((select id from vault.secrets where name = 'github_dispatch_token'), 'NEW_TOKEN');
