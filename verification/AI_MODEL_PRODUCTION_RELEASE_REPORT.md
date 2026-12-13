# AI model production release report (2026-12-13)

**Release status: NOT EXECUTED (NO-GO from this environment).** Nothing was deployed, restarted or changed in
production. This report records the verified readiness, the blockers, and the exact owner procedure.

## Release information

| Item | Value | Source |
|---|---|---|
| Current `main` | `519d9af` (PR #9 merge; includes PR #7 `f7d6944` and PR #8 `a75c508`, each merged with `[skip render]`) | git |
| Remediation | PR #10 `audit/ai-model-compat` at `bb9d590` (draft, **not merged**) | GitHub |
| Intended release commit | `main` after PR #10 is merged with `[skip render]` (not yet created) | — |
| Render deployment now | **`e8c3c14`** (PR #6), status success, 2026-12-12 16:45 UTC | GitHub Deployments, environment `main - vocabist-api-staging` |
| Deployment timestamp / status of this release | none: not deployed | — |
| `/readyz` | **not read**: this environment has no network route to `vocabist-api-staging.onrender.com` | — |
| Rollback target | `e8c3c14` (the current deploy; Render → Deploys → Rollback) | GitHub Deployments |

## Readiness checks

| # | Check | Result |
|---|---|---|
| 1 | PRs #7, #8, #9 in `main` | yes (`f7d6944`, `a75c508`, `519d9af`) |
| 2 | Current `main` commit | `519d9af` |
| 3 | Remediation included | **no**: PR #10 is not merged (the audit task required leaving it unmerged) |
| 4 | CI green for the release SHA | `main` `519d9af`: frontend, dependency audit, secret scan, APK and emulator passed. The backend tree equals `f7d6944`, where backend tests passed (run 49129626539). PR #10 head: everything passed (run 49132561083 and the others in the audit). |
| 5–6 | Backend, PostgreSQL and PostgREST tests | PR #10: 1571 unit; 225 + 2 PostgreSQL incl. migration 029 rehearsal; e2e 108/3/17/24, 0 failed |
| 7 | Frontend, typecheck, lint | PR #10: 405 tests, tsc and eslint passed; admin-web 25 + 35 |
| 8 | Dependency audit and secret scan | passed |
| 9 | No unrelated changes | the `e8c3c14..main` backend diff is PRs #7 and #8 (AI admin and diagnostics); PR #10 adds the `ModelDegraded` fix, tests, the probe tool and docs |
| 10 | Migration 029 applied | per the owner (H-1 release); **not re-verified** here (needs the protected `ai-audit` stage, owner approval) |
| 11 | New migration required | **no**. PRs #7–#10 add no migration; `docs/ai/design/embedding_v3_isolated_store.sql` is a design, not a migration |
| 12 | Current deployment and rollback target | `e8c3c14` / `e8c3c14` |

## Blockers (why the release was not executed)

1. **No Render deployment access.**
   * This environment has no Render account, API key or deploy hook.
   * No repository workflow holds Render credentials.
   * Render auto-deploys commits to `main` unless they carry `[skip render]`. Pushing an untagged commit to `main`
     to force a deploy would bypass both the review and the release procedure, so it was not done.
2. **No production access for baseline capture or verification.** Every check below needs the owner's admin
   session against the production API, and this environment cannot reach it.
3. **The remediation is not in `main`.** Deploying `519d9af` now would ship the rerank Ping fix (PR #7). It would
   not ship the Bolt chain-stop fix (PR #10): while NVIDIA reports Bolt degraded, enrichment and classification
   would still fail instead of falling back.
4. **Draft PRs cannot be merged from here.** GitHub refuses to merge a draft (HTTP 405), and the draft flag cannot
   be cleared from this environment.

## Model decisions (evidence: `docs/ai/AI_MODEL_PRODUCTION_COMPATIBILITY_AUDIT.md`, live probe run 49132043792)

### Bolt E4B
* **Root cause:**
  * NVIDIA's hosted function is degraded: HTTP 400 `"Function id '9fd8dea3-…': DEGRADED function cannot be
    invoked"`. Every request got this, including minimal ones and ones without `chat_template_kwargs`.
  * Vocabist's defect: that 400 was a non-fallbackable `BadRequest`, which stopped the chain.
* **Fix:** `ModelDegraded` in PR #10. It falls back, counts toward the circuit breaker, releases the budget
  reservation and makes the monitor back off. Regression tests: `test_ai_model_compat.py`.
* **Production diagnostics:** not read. With the fix deployed, the admin app shows "provider outage" instead of
  "refused as invalid".
* **Routing:** unchanged. It stays primary for enrichment and classification until the owner decides. With the fix
  deployed, the chain skips it while it is degraded.

### Rerank 1B / 8B
* **Verified endpoint:** `https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-{1b,8b}/reranking`.
  HTTP 200, valid ordered rankings, and the expected passage on top for both.
* **Root cause of the 404:** the deployed backend's Ping sent a chat completion. Fixed in PR #7 (on `main`), not
  deployed.
* **Production diagnostics:** not read. They stay as recorded by the old code until a deploy plus a manual Ping.
* **Routing:** none. No task routes to reranking and nothing calls it.

### Embed 8B
* **Vector dimensions:** 4096 (2048 when requested with `dimensions: 2048`). The production column is
  `vector(2048)`.
* **Compatibility:** blocked. The column type, the identity filter and the gateway's dimension check all refuse
  mixing.
* **Strategy:** Option B (8B @ 2048 as a new identity), with backfill and a single cutover (audit section 3).
* **Production:** Embed 1B (`nvidia/nemotron-3.5-embed-1b` / `v2`) stays the production identity. No vector data,
  index or migration was touched.

## Operational state (this task)

* Routing, budgets, model enablement and scheduler settings: **not changed**. Production was not readable, so no
  baseline was captured.
* Auto-Pinger: not enabled.
* Migrations: none applied.
* Production embedding data: not modified.
* Customer-facing generation: none. The only provider calls were the 41 bounded probe calls with the CI key,
  outside production.

## Owner procedure (in order; every write step is the owner's)

1. Mark PR #10 **Ready for review** and merge it with `[skip render]` in the merge commit title. Note the merge SHA
   `M`. Wait for CI on `M`. Backend tests run on push to `main`.
2. **Baseline (read-only)**, minutes before the deploy, using the admin session (never print the token):
   ```bash
   API=https://vocabist-api-staging.onrender.com
   curl -s $API/readyz | tee base-readyz.json
   for p in routing models budgets monitor health providers/readiness settings/audit; do
     curl -s "$API/api/admin/ai/$p" -H "Authorization: Bearer $TOKEN" > "base-$(echo $p | tr / -).json"
   done
   curl -s "$API/api/admin/ai/usage" -H "Authorization: Bearer $TOKEN" > base-usage.json
   ```
   (`providers/readiness` is `/api/admin/providers/readiness` on the current backend; keep whichever answers 200.)
3. **Deploy:** Render → `vocabist-api-staging` → Manual Deploy → *Deploy a specific commit* → `M`. Change no
   environment variable. Wait until Render shows **Live** and GitHub shows a successful deployment of `M`.
4. **Verify:**
   * `/readyz`: `database: true`, `ai_state: true`, `ai_state_mode: "database"`.
   * `GET /api/admin/ai/monitor` → `scheduler.policy: "admin"`, `scheduler.enabled: false`, `leader: null`.
   * `GET /api/admin/ai/budgets` → `shared: true`, the same limits as the baseline, `reserved_now` near 0.
   * `GET /api/admin/ai/models`:
     * Embed 8B: `routing_blockers` present, `enabled: false`.
     * Retired models: `retired` set and the toggle refused.
     * Every model has a `diagnosis`.
   * Compare `routing`, `budgets` and `monitor` with the baseline:
     `diff <(jq -S .routing base-routing.json) <(jq -S .routing new-routing.json)`, and the same for `.budgets` and
     `.settings`. Expect no difference except new fields.
5. **Optional, bounded, accounted** to the `model_health_check` budget: one admin **Ping** each for
   `nemotron-rerank-1b` and `nemotron-bolt`.
   * Rerank expected: AVAILABLE, method `rerank`.
   * Bolt expected while NVIDIA is degraded: UNAVAILABLE, `error: model_degraded`.
   * Do not use "Check now" in bulk. Do not enable the Auto-Pinger.
6. **Rollback** if any check fails: Render → Rollback to `e8c3c14`. No migration is involved, and the database
   state is compatible both ways.

## Final verdict

| Model | Status | Basis |
|---|---|---|
| Nemotron 3.5 Bolt E4B | **UNAVAILABLE** | provider reports its hosted function DEGRADED (live, 2026-12-13) |
| Nemotron 3.5 Rerank 1B | **NOT VERIFIED** (in production) | provider endpoint verified working live; the production code that calls it correctly is not deployed |
| Nemotron 3.5 Rerank 8B | **NOT VERIFIED** (in production) | same as 1B |
| Nemotron 3.5 Embed 1B | **PRODUCTION READY** | the production identity; 2048 dimensions and retrieval verified live today; no change |
| Nemotron 3.5 Embed 8B | **BLOCKED** | 4096 dimensions do not fit the 2048 store; isolation design only |

**Overall release: NO-GO.** The release was not executed. There is no deploy access, no production access for
baseline and verification, and the remediation is not merged. Nothing unsafe is pending in the code. The blockers
are access and approval.

| Milestone | State |
|---|---|
| Code merged | PRs #7, #8 and #9: yes. Remediation PR #10: **no** (draft). |
| Backend deployed | **no**. Production runs `e8c3c14`. |
| Production verified | **no**. No production access from this environment. |
| Model tested live | **yes**, through the isolated CI probe (not production): Bolt (degraded), Rerank 1B/8B (working), Embed 1B/8B (dimensions and retrieval). |
