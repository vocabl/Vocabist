# H-1 release: production migration 029, deployment and rollback (runbook)

Status: **prepared, not executed.** Nothing in this runbook has been run against production. Every step marked
**OWNER** needs the owner's explicit approval at the time it is run.

What the release changes: AI settings (routing overrides, model toggles, task budgets, monitor settings), the usage log,
the daily budget ledger, model runtime state, the circuit breaker, the model-health monitor and scheduler leadership move
from files under `/tmp` on the API host (and process memory) to PostgreSQL (migration 029).
Design: `docs/ai/DURABLE_OPERATIONAL_STATE_DESIGN.md`. Code: PR #6, branch `feat/h1-durable-operational-state`.

## Where the release stands

| Level | Meaning | State |
|---|---|---|
| Repository implementation | code, migration, rollback, tests and docs merged-ready in PR #6 | done in the PR (CI green), not merged |
| Migration readiness | 029 files pinned by SHA-256, guarded `m029` stage, rehearsed on throwaway PostgreSQL (apply, re-apply, rollback, re-apply) | done in CI only |
| Deployment readiness | PR merged, 029 applied to production and verified, settings captured | **not started** (needs the owner) |
| Production completion | new code deployed, settings imported and verified, readiness and restart checks passed | **not started** |

## Recovery position (read before anything else)

The Supabase project is on the **Free plan: no managed backups and no point-in-time recovery**. The owner has accepted
this risk. Consequences for this release:

* Migration 029 is additive: nine new tables, new functions, grants. It reads and changes no existing object or row.
* The rollback script (`029_ai_operational_state_rollback.sql`) is **not a backup**. It drops the 029 functions and renames
  the nine tables (with their indexes and sequences) to `*_rolled_back_029`, so the rows written after the release are
  kept. It cannot undo a wrong write to those rows, cannot restore anything outside them, and does not protect against
  losing the project.
* A copy you can restore from exists only if you make one. Before any schema rollback, and whenever the AI settings
  matter, keep the capture files from step 2 and a fresh `GET /api/admin/ai/settings/audit` export.

---

## Execution order

The numbered sections below are the procedure. They are run in this order, because the import endpoint (sections 7
and 8) exists only in the new code, and the new code needs migration 029 (otherwise AI features fail closed with
`ai_state_unavailable`):

| Order | Section | Who |
|---|---|---|
| 1 | 1. Pre-migration health checks | OWNER, read-only |
| 2 | 9a. Merge PR #6 with `[skip render]` (no deploy) | OWNER |
| 3 | 4. Confirm the target project and the migration hashes | OWNER, read-only |
| 4 | 5. Apply migration 029 through the protected workflow | OWNER at the environment gate |
| 5 | 6. Functional verification | read the stage output |
| 6 | 2. Capture the current production settings and usage (minutes before the deploy) | OWNER, read-only |
| 7 | 3. Review the capture offline | OWNER |
| 8 | 9b. Deploy | OWNER |
| 9 | 10. Post-deployment readiness checks | read-only |
| 10 | 7. Import the captured settings (dry run, then apply) | OWNER |
| 11 | 8. Verify settings, usage and budget balances; release-day budget step | OWNER |
| 12 | 11. Safe latency measurement | read-only |
| 13 | Controlled restart persistence test (end of section 10) | OWNER |
| any | 12. Recovery and rollback | OWNER |

Between the deploy (order 8) and the import (order 10) the API runs on code defaults: default routing chains, every
model at its registry default, no admin budgets (environment budgets `AI_TOKEN_BUDGET_<TASK>` still apply). Keep that
window to minutes: deploy at a quiet time and have the import file ready. From the capture (order 6) until the import is
verified, make no AI setting changes in the admin panel; a change made in between is not in the capture.

---

## 1. Pre-migration health checks (OWNER, read-only)

1. `GET https://<api>/healthz` → 200. `GET /readyz` → `status: "ok"`. Note the deployed commit in Render.
2. Supabase dashboard: project healthy, no incident, database size well below the Free plan limit.
3. Actions → *Production database migrations (manual)* → Run workflow on `main`, stage **`ai-audit`** (read-only).
   Approve at the `vocabist-production-db` gate. Record `project_ref_sha256_12` (last known: `37c182885dce`).
   **Stop if it differs.**
4. Confirm from the same run that migration 027 verifies and that no `*_rolled_back_029` table exists (the `m029` stage
   refuses otherwise).

## 2. Capture the current production settings and usage (OWNER, read-only, minutes before the deploy)

The deployed (pre-H-1) API keeps its AI settings in `/tmp/config.json` on the Render instance; **the deploy erases it**.
Capture them through the API with the owner's admin session (login pattern in
`docs/product/PRODUCTION_OPERATIONAL_READINESS.md`; never print or store the token):

```bash
for p in routing models budgets monitor; do
  curl -sf "$API/api/admin/ai/$p" -H "Authorization: Bearer $TOKEN" > "capture-$p.json" || echo "FAILED: $p"
done
curl -sf "$API/api/admin/ai/usage" -H "Authorization: Bearer $TOKEN" > capture-usage.json   # for the record
```

All four files must exist and be non-empty. They contain no secrets but are operational data: keep them privately
until the release is complete, and keep them afterwards as the pre-H-1 record.

The usage log is **not** migrated: it lived in `/tmp` per instance and every deploy since PR #4 erased it. Only today's
`used_today` per task matters, for the release-day budget step (section 8).

## 3. Review the capture offline (OWNER)

From a checkout of the merged `main`:

```bash
cd backend
python tools/ai_settings_capture.py ../capture-routing.json ../capture-models.json ../capture-budgets.json \
    ../capture-monitor.json --out ../import-config.json
```

The tool contacts nothing. It writes `import-config.json` (the request body for section 7, `"dry_run": true`) and
prints:

* every setting that differs from the code default and will be proposed (routing overrides, model toggles, admin
  budgets, monitor settings). Values equal to the code default are left out: saving them would pin today's default;
* `NOTE:` lines for anything it skipped (an unknown model, an admin budget that was disabled, a chain with retired
  models) and whether the monitor scheduler was running;
* the opening balances (`used_today` per task) for section 8.

Check that the proposed settings are what production really uses. If something is wrong, fix `import-config.json` by
hand (same shape) and re-check it with the dry run in section 7.

## 4. Confirm the target project and the migration hashes (OWNER, read-only)

* The fingerprint from section 1 is the one you expect (`37c182885dce` unless the project changed).
* The files on `main` match the pinned hashes (the `m029` stage checks this again and refuses on any difference):

```bash
sha256sum backend/migrations/proposed/029_ai_operational_state.sql \
          backend/migrations/proposed/029_ai_operational_state_rollback.sql
grep -n '^M029_.*SHA256' backend/tools/prod_migrate.py
```

| File | SHA-256 |
|---|---|
| `backend/migrations/proposed/029_ai_operational_state.sql` | `ca6268298379e06f90b48181075355ba00d50bacefde472d97b91a04f0320286` |
| `backend/migrations/proposed/029_ai_operational_state_rollback.sql` | `81792ecc76a7add2dc46fb26fd35e590b00b43b00e90a52367a340042cf42bdd` |
| `backend/migrations/verify/029_functional_check.sql` (not pinned; must end in `ROLLBACK;`) | `6c91ea96df7bd1d503c88c9128c3885386a870d177ff196c79325dacb9a8c7f9` |

If a hash differs from this table, stop: the files changed after review.

## 5. Apply migration 029 through the protected workflow (OWNER approval at the environment gate)

Run workflow on `main`: stage **`m029`**, `confirm = apply-029`, `expect_fingerprint = <value from section 1>`.
Approve at the gate. The workflow has no push, pull-request or schedule trigger, runs only on `main`, and the stage
refuses unless all of these hold: the migration and rollback files match the pinned SHA-256; the fingerprint matches;
migration 027 is present as reviewed; 001-024 are applied as reviewed; no `*_rolled_back_029` tables exist; 029 is absent
(or completely present, in which case it only verifies). It applies the file in one transaction (`psql -1`).

If the stage stops after applying (for example the drift check sees row counts moved by live traffic), the migration
is committed: read `m029-drift.json` before doing anything else. Never re-run SQL by hand.

## 6. Functional verification (read the stage output)

Expected log lines, in order:

1. `migration 029 file unchanged: sha256 ca6268298379e06f; rollback 81792ecc76a7add2`
2. `migration 029 applied in one transaction`
3. `objects verified: 9 tables with RLS and no policies, service_role SELECT only, 26 SECURITY DEFINER functions (fixed
   search_path, service_role only), 6 internal helpers (owner only), no client-role access`. This check also covers
   every index (including those a re-apply would need), one definition per function (no overloads), no `EXECUTE` for
   PUBLIC, `anon` or `authenticated`, function ownership, and identity sequences closed to client roles
   (`m029-objects.json`).
4. `functional check passed inside a rolled-back transaction (...); rows unchanged {...}` with every count 0.
5. `no other schema object changed; N existing tables keep their exact row counts; 001-024 classification unchanged`
6. `M029_RESULT APPLIED`

Optionally re-run `ai-audit`. The currently deployed API ignores the new tables, so nothing changes for users yet.

## 7. Import the captured settings (OWNER, after section 10 passes)

The import is **insert-only**: a key that already has a saved row is never touched. Every value is validated with the
same rules as the admin write routes, and every insert is audited with your admin user id (from the session, never
from the body).

```bash
# dry run (the file says "dry_run": true): nothing is written
curl -sf -X POST "$API/api/admin/ai/state/import-legacy" -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" --data @import-config.json | tee import-dry.json
jq '{source, found, would_import, already_saved, differs, invalid}' import-dry.json
jq '.items[] | select(.action != "would_import")' import-dry.json
```

Expect `source: "request"`, `would_import` = the number of proposed settings, `already_saved: 0`, `differs: 0`,
`invalid: 0`. Resolve every `invalid` or `already_saved_differs` item first (each shows the saved and the proposed
value). Then apply:

```bash
jq '.dry_run = false' import-config.json > import-apply.json
curl -sf -X POST "$API/api/admin/ai/state/import-legacy" -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" --data @import-apply.json | tee import-applied.json
jq '{imported, already_saved, differs, invalid}' import-applied.json
```

`imported` must equal the dry run's `would_import`. If the call fails part-way (a 503, a network error), run the same
apply again: saved keys are reported `already_saved`, the rest are inserted, nothing is duplicated. A 409 for one key
means someone saved it meanwhile; it is reported as `already_saved_differs`.

## 8. Verify imported settings, usage and budget balances (OWNER)

1. Re-run the dry run: every item is `already_saved` (`would_import: 0`, `differs: 0`).
2. `GET /api/admin/ai/routing`, `/models`, `/budgets`, `/monitor` and compare with the capture files (or re-run
   `tools/ai_settings_capture.py` on fresh GETs: it should propose nothing).
3. `GET /api/admin/ai/settings/audit`: one `create` per imported key, actor = your admin user id, reason
   "import of captured pre-H-1 settings".
4. `GET /api/admin/ai/budgets`: `source: "admin"` for imported budgets, `used_today` and `reserved_now` near 0,
   `scope` starts with "Shared".

**Release-day budget (no second daily allowance).** The ledger starts the release day at zero, but the old instance
already used `used_today` (section 3's opening balances) under the same UTC day. Either

* deploy shortly after 00:00 UTC, when the opening balances are near zero (preferred), or
* for each task with a limit and an opening balance, lower its budget for the rest of the UTC day to
  `max(1, limit - used_today)` with `PUT /api/admin/ai/budgets {"task", "daily_tokens"}` (audited), and put the
  captured limit back the next UTC day. A task limited only by `AI_TOKEN_BUDGET_<TASK>` (no admin row) gets the same
  treatment with a temporary admin budget, which you delete the next day (`daily_tokens: 0`), so the environment value
  applies again.

There is deliberately no "opening balance" write: counters change only through reservations. The model-health monitor's
own budget (`model_health_check`) is set by environment or its built-in default and is not admin-settable; with the
scheduler off (this release does not enable it) it is spent only by manual checks.

## 9. Deployment procedure

### 9a. Merge (OWNER)

Merge PR #6 into `main` with `[skip render]` in the **merge commit message** (for example
`Merge pull request #6 from vocabl/feat/h1-durable-operational-state [skip render]`). Render's auto-deploy is triggered
by commits to `main` under `backend/`; without the marker the new code would deploy before 029 exists and AI features
would fail closed. Check in Render that no deploy started.

### 9b. Deploy (OWNER, after sections 5, 6, 2 and 3)

* Environment: `DB_BACKEND=supabase` (already set). `AI_STATE_BACKEND` unset (auto) or `database`. Never `file`: it is
  refused on Render and Cloud Run (the backend then reports `ai_state_unavailable`). Nothing else changes.
* `AI_MONITOR_SCHEDULER` stays as it is. Do not enable it in this release.
* Render → the service → **Manual Deploy → Deploy latest commit**.

During Render's zero-downtime switch the old instance (files in `/tmp`) and the new one (PostgreSQL) serve side by side
for a short time. They share no state, so neither can corrupt the other; AI calls served by the old instance in that
window are not in the new ledger (one more reason to deploy at a quiet time).

## 10. Post-deployment readiness checks (read-only, then the restart test)

* `GET /readyz` → `checks.ai_state: true`, `checks.ai_state_mode: "database"`. `/readyz` reports the AI state but does
  not fail on it, so the rest of the app stays available when only the AI state is down.
* `GET /api/admin/ai/routing` → `state_backend.mode = "database"`, `verified: true`, `stale: false`.
* `GET /api/admin/ai/budgets` → `scope` starts with "Shared"; rows carry `reserved_now`, `open_reservations`, `version`.
* `GET /api/admin/ai/health` → `state_backend.durable: true`; circuits listed with `shared: true` once a call was made.
* Any `503 ai_state_unavailable`: 029 missing or the database unreachable. AI features are paused and the rest of the app
  works. Fix the cause; never switch to files.

Controlled restart persistence test (OWNER, after section 8):

1. Save one harmless setting, e.g. `PUT /api/admin/ai/monitor/settings {"default_interval_s": 300}` (the scheduler is off).
2. Restart the service in Render once.
3. `GET /api/admin/ai/monitor` shows `default_interval_s: 300`; the audit shows the change once; imported settings are
   unchanged; `GET /api/admin/ai/budgets` still shows today's `used_today`.
4. Put the setting back (another audited change).

## 11. Safe latency measurement (read-only, no AI generation)

Production RPC latency has **not** been measured. Local CI numbers (PostgreSQL on the same runner) say nothing about
Render (Singapore) to Supabase over HTTPS and must not be quoted as production figures.

Measure with read-only admin GETs. They call the 029 read functions (`ai_settings_list`, `ai_model_runtime_list`,
`ai_budget_status`) and never a provider:

```bash
for i in $(seq 1 20); do
  curl -s -o /dev/null -w '%{time_total}\n' "$API/api/admin/ai/budgets" -H "Authorization: Bearer $TOKEN"
  sleep 6        # longer than the 5 s settings cache, so every request reads the database
done | sort -n | awk '{a[NR]=$1} END {print "median", a[int(NR/2)+1], "max", a[NR]}'
curl -s "$API/api/admin/ai/budgets" -H "Authorization: Bearer $TOKEN" | jq '.state_backend'
```

`state_backend.rpc_avg_ms` is the server-side mean over every state RPC this process made since it started, measured
on the Render host, so it excludes your own network. `rpc_calls` says how many calls it averages. Record both, plus the
client-side median, with date and time.

Do **not** use model ping (`POST /api/admin/ai/models/{key}/ping`), "Check now" in the monitor, or any generation
endpoint for this. They call the provider and spend tokens. The write path (`ai_budget_reserve` + `ai_budget_finalize`,
two RPCs per provider attempt) is measured from ordinary traffic: read `rpc_avg_ms` again after a day of normal use.

## 12. Recovery and rollback (OWNER)

**Database outage or a missing 029.** The API fails closed: AI calls are refused before any provider call (no
reservation, no call), admin AI routes answer 503 `ai_state_unavailable`, and non-AI features keep working. Settings
reads may serve the last good copy for up to 10 minutes, marked `stale: true`. This only affects what the admin views
and the router read, because no AI call can run without a database reservation. Nothing is written to files. Recovery
is automatic once the database answers (re-probed every 30 s).

**Abandoned reservations** (an instance crashed mid-call) expire after the call timeout + 60 s and are charged in
full by the recovery loop or the next reservation for that task. They are never refunded on an estimate.

**Partial import failure.** Re-run section 7 (apply). It is insert-only and idempotent.

**Code rollback** (the new code misbehaves; the schema stays):

1. Render → Manual Deploy of the previous commit (the merge's first parent).
2. The previous code ignores the 029 tables and uses `/tmp` files again. They are empty after a deploy, so it runs on
   code defaults. Re-enter the captured settings through the old admin panel if they matter.
3. The 029 rows stay as they are. Rolling forward again picks them up, including the settings imported in section 7.
4. Old and new code never write the same store, so a rollback cannot corrupt shared state.

**Schema rollback** (only if the tables must go; roll the code back first, otherwise AI features fail closed):

1. Export what you may need: `GET /api/admin/ai/settings/audit` (before the code rollback) and the capture files.
2. Supabase SQL editor (one transaction): run `backend/migrations/proposed/029_ai_operational_state_rollback.sql` at the
   reviewed hash. It drops the 029 functions, renames every table, index and identity sequence (`*_rolled_back_029`,
   `*_rb029`) and keeps every row. Running it again with nothing to do is a no-op. It refuses to run if renamed tables
   already exist, so it can never overwrite an earlier rollback's rows.
3. Restore (rolling forward again with the kept rows). The `m029` stage refuses while renamed tables exist, so this is
   one owner-run transaction in the SQL editor, and afterwards the stage verifies the result:
   1. Run `029_ai_operational_state.sql` (at the reviewed hash): new, empty tables and the functions.
   2. Copy the rows back, parents first: `ai_settings`, `ai_settings_audit`, `ai_budget_days`, then
      `ai_budget_reservations`, `ai_usage_events` (list the columns without the generated `day`), `ai_model_runtime`,
      `ai_monitor_state`, `ai_monitor_history`, `ai_leases`:
      `INSERT INTO public.<t> SELECT * FROM public.<t>_rolled_back_029 ON CONFLICT DO NOTHING;`
   3. Move the two identity sequences past the restored ids, or the next audit or history row collides:
      `SELECT setval(pg_get_serial_sequence('public.ai_settings_audit', 'id'), coalesce(max(id), 1)) FROM public.ai_settings_audit;`
      and the same for `public.ai_monitor_history`.
   4. Compare row counts with the renamed tables, then `DROP TABLE public.<t>_rolled_back_029;` for each.
   5. Run the `m029` stage: it finds 029 complete, verifies every object and runs the functional check
      (`M029_RESULT ALREADY_APPLIED`).

## Owner approval points

| Step | Approval |
|---|---|
| Merge PR #6 (`[skip render]`) | owner |
| `ai-audit` and `m029` runs | owner at the `vocabist-production-db` environment gate |
| Capture, import, budget changes | owner (admin session) |
| Deploy, restart test | owner (Render) |
| Any rollback | owner |

## Not verified (state these as unknown, not as done)

* Production RPC latency (section 11).
* Cloud Run (`deploy/cloud-run/deploy.ps1`): `K_SERVICE` makes the backend refuse the file backend, and several instances
  share the database state. Not run: a deployment, the scheduler lease across Cloud Run instances, background loops
  under Cloud Run's CPU throttling outside requests (the abandoned-reservation sweep and retention would then run only
  while requests are served; reservations are also expired lazily on the next reservation for the same task), and the
  latency from Cloud Run's region to Supabase.
* Mobile clients on physical devices.
