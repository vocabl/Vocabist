# H-1 release: production migration 029, deployment and rollback (runbook)

Status: **prepared, not executed.** Nothing in this runbook has been run against production. Every step marked
**OWNER** needs the owner's explicit approval at the time it is run.

What the release changes: AI settings, budgets, usage, model runtime state, the circuit breaker and the model-health
monitor move from files under `/tmp` on the API host to PostgreSQL (migration 029). Design:
`docs/ai/DURABLE_OPERATIONAL_STATE_DESIGN.md`. Code: branch `feat/h1-durable-operational-state`.

Recovery position: the Supabase project is on the Free plan, **without managed backups or point-in-time recovery**.
Migration 029 is additive (nine new tables, new functions, grants; no existing object or row is touched) and its rollback
keeps every row it created. There is no backup-based rollback for this release, and none is claimed.

---

## 0. Order of operations (why)

1. Merge the PR (`[skip render]`), so the guarded stage exists on `main` (the protected environment runs `main` only).
2. Apply migration 029 **before** deploying the code. The currently deployed API ignores the new tables, so applying
   first is safe. Deploying first would make AI features fail closed (`ai_state_unavailable`) until 029 exists.
3. Capture the current settings **immediately before** the deploy: the deploy itself erases `/tmp`.
4. Deploy, verify, re-apply the captured settings, post the opening balances.

## 1. Pre-release capture (OWNER, read-only, minutes before the deploy)

With the owner's admin session (terminal snippet in `docs/product/PRODUCTION_OPERATIONAL_READINESS.md`, same login and
logout pattern; never print the token):

```bash
for p in routing models budgets monitor; do
  curl -s "$API/api/admin/ai/$p" -H "Authorization: Bearer $TOKEN" > "capture-$p.json"
done
jq '[.routing[] | select(.is_override) | {task, chain, enabled}]' capture-routing.json
jq '[.models[] | {key, enabled}]' capture-models.json
jq '[.budgets[] | select(.source == "admin") | {task, daily_limit}]' capture-budgets.json
jq '[.budgets[] | {task, used_today}]' capture-budgets.json          # opening balances (step 7)
jq '.settings, [.models[] | {model, monitoring_enabled, interval_s}]' capture-monitor.json
```

Do not assume earlier settings survived: every deploy since PR #4 started with an empty `/tmp`. Store the files privately;
they contain no secrets but are operational data.

## 2. Migration 029 (OWNER approval at the environment gate)

1. Actions → *Production database migrations (manual)* → Run workflow on `main`: stage `ai-audit`. Approve. Record the
   12-hex `project_ref_sha256_12` (last known: `37c182885dce`). Stop if it differs from the known value.
2. Run stage `m029`, `confirm=apply-029`, `expect_fingerprint=<that value>`. Approve.
   The stage refuses unless: the migration and rollback files match the pinned SHA-256 (below); the fingerprint matches;
   migration 027 is present as reviewed; 001-024 are applied as reviewed; no `*_rolled_back_029` tables exist; 029 is
   absent (or completely present, then it only verifies).
3. Expected log lines: `migration 029 applied in one transaction`, `objects verified: 9 tables ...`,
   `functional check passed inside a rolled-back transaction ...; rows unchanged {...}` (all zero),
   `no other schema object changed; N existing tables keep their exact row counts`, `M029_RESULT APPLIED`.
4. If the stage stops after applying (for example the drift check sees row counts moved by live traffic), the migration
   is committed; read `m029-drift.json` before doing anything else. Never re-run SQL by hand.

Pinned files (`backend/tools/prod_migrate.py`):

| File | SHA-256 |
|---|---|
| `backend/migrations/proposed/029_ai_operational_state.sql` | see `M029_SHA256` in `prod_migrate.py` (also in the PR description) |
| `backend/migrations/proposed/029_ai_operational_state_rollback.sql` | `M029_ROLLBACK_SHA256` |

## 3. Schema and permission verification

Done by the `m029` stage (`m029-objects.json`): every table has RLS on and no policies; `service_role` has SELECT only (no
INSERT/UPDATE/DELETE); `anon` and `authenticated` have nothing; 26 functions are `SECURITY DEFINER` with
`search_path=public, pg_temp`, executable by `service_role` only; 6 helpers are owner-only. Optionally re-run `ai-audit`.

## 4. Deployment prerequisites (OWNER)

* `DB_BACKEND=supabase` (already set). `AI_STATE_BACKEND` unset (auto) or `database`. Never `file` (refused on Render).
* Nothing else changes in the environment. `AI_MONITOR_SCHEDULER` stays as it is (do not enable it in this release).
* Deploy `main` manually on Render (the merge carries `[skip render]`).

## 5. Post-deployment readiness (read-only)

* `GET /readyz` → `checks.ai_state: true`, `checks.ai_state_mode: "database"`.
* `GET /api/admin/ai/routing` → `state_backend.mode = "database"`, `verified: true`.
* `GET /api/admin/ai/budgets` → `scope` starts with "Shared", rows carry `reserved_now` and `version`.
* `GET /api/admin/ai/health` → circuits listed with `shared: true` once a call has been made.
* Any `503 ai_state_unavailable` means 029 is missing or the database is unreachable: AI is paused, the rest of the app
  works. Fix the cause; do not switch to files.

## 6. Re-apply the captured settings (OWNER, through the admin API; each change is audited)

* Routing overrides: `PUT /api/admin/ai/routing {"task", "chain", "enabled"}` for each captured override.
* Model toggles: `POST /api/admin/ai/models/{key}/toggle {"enabled": false}` for each model that was off.
* Budgets: `PUT /api/admin/ai/budgets {"task", "daily_tokens"}` for each captured admin budget.
* Monitor: `PUT /api/admin/ai/monitor/settings` and `PUT /api/admin/ai/monitor/{key}` as captured.
* Check `GET /api/admin/ai/settings/audit`: one row per change, actor = the admin's user id.

## 7. Opening balance for the release day

The ledger starts the release day at zero. If the captured `used_today` matters for a task with a limit, either lower that
task's budget for the rest of the UTC day (and restore it tomorrow), or release early in the UTC day. A direct "opening
balance" write is deliberately not offered: counters change only through reservations.

## 8. Controlled restart persistence test (OWNER)

1. Save one harmless setting, e.g. `PUT /api/admin/ai/monitor/settings {"default_interval_s": 300}` (the scheduler is off).
2. Restart the service in Render (one restart, owner action).
3. `GET /api/admin/ai/monitor` shows `default_interval_s: 300`; `GET /api/admin/ai/settings/audit` shows the change once.
4. Put the setting back (another audited change).

## 9. Rollback

* **Code**: redeploy the previous commit. It ignores the new tables and uses `/tmp` files again (empty: code defaults).
* **Schema** (only if the tables must go): run `backend/migrations/proposed/029_ai_operational_state_rollback.sql` in the
  Supabase SQL editor (one transaction, OWNER). It drops the 029 functions and renames every table to
  `<name>_rolled_back_029`, keeping all rows; it refuses to run if renamed tables already exist. With the new code deployed,
  a schema rollback makes AI features fail closed; roll the code back first.
* **Restore after re-applying 029**: `INSERT INTO public.<t> SELECT * FROM public.<t>_rolled_back_029 ON CONFLICT DO NOTHING;`
  per table (`ai_usage_events`: list the columns without the generated `day`).
* No backup or PITR exists for this project; the rollback relies on the migration being additive.

## 10. Owner approval points

| Step | Approval |
|---|---|
| Merge the PR | owner |
| `ai-audit` and `m029` runs | owner at the `vocabist-production-db` environment gate |
| Deploy | owner (manual Render deploy) |
| Re-apply settings, budget changes | owner (admin session) |
| Restart test | owner |
| Any rollback | owner |
