# Production release checklist (manual)

Nothing in this release has been deployed or applied to production. Migrations were
applied only to throwaway CI databases.

## 1. Commit

Deploy `main` at the commit named in the final report (this file was written at
`906a7dc`; later commits on the same day only add documentation and CI evidence). All
commits carry `[skip render]`, so Render has not built them automatically.

## 2. Migration order and prerequisites

Order: **010, 011, 012, 013, 014, 015, 016, 017, 018, 019**. Skip files already applied
(re-running is safe). Details, dependency guards and test evidence:
`docs/PRODUCTION_READINESS_DATABASE.md`.

Prerequisites:
- a recent backup or point-in-time recovery window;
- the counts from step 1 of `PRODUCTION_READINESS_DATABASE.md` (due reviews, legacy Pro
  users), recorded before you start;
- no Render deploy running.

## 3. Supabase dashboard

1. SQL Editor -> New query -> paste one migration file -> Run. One file per run, in
   order. Stop at the first error and read its message (013/015/017 say which earlier
   migration is missing).
2. After the last file, run `NOTIFY pgrst, 'reload schema';`.

## 4. Post-migration verification

Run the queries in `PRODUCTION_READINESS_DATABASE.md`, step 4. Expected: no
unprotected table, `anon`/`authenticated` cannot read `user_sessions` and cannot execute
any API function, no progress row reset to NEW, the same number of legacy Pro users.

## 5. Render environment

Required (unchanged): `DB_BACKEND=supabase`, `SUPABASE_URL`,
`SUPABASE_SERVICE_ROLE_KEY`, `NVIDIA_API_KEY`.
Recommended: `ADMIN_EMAILS` and `ADMIN_USER_IDS` (an administrator must match both lists;
sign-up does not verify e-mail ownership).
Optional: `FSRS_DESIRED_RETENTION` (default 0.9), `FSRS_MAX_INTERVAL_DAYS` (default 1825).
**Do not set** `REVENUECAT_SECRET_API_KEY`, `REVENUECAT_WEBHOOK_AUTH` or
`VOCABIST_DEV_MOCK_PAYMENTS`: payments are postponed.

## 6. Render deployment

Only after steps 3-4. Render -> `vocabist-api-staging` (the live production service) ->
Manual Deploy -> "Deploy latest commit" (or the commit from step 1). Watch the deploy
log until `/healthz` passes.

## 7. API smoke tests

```sh
API=https://vocabist-api-staging.onrender.com
curl -s $API/healthz                          # {"status":"ok"}
curl -s -w ' %{http_code}\n' $API/readyz      # "database": true, 200
curl -s $API/api/auth/providers               # {"email":true,"google":...}
curl -s -o /dev/null -w '%{http_code}\n' $API/api/review/queue          # 401 without a token
curl -s -o /dev/null -w '%{http_code}\n' -X POST -d 'a=b' $API/api/auth/login   # 415 (form body refused)
```

With a test account's token (`TOKEN=...`, never a real student's):

```sh
H="Authorization: Bearer $TOKEN"
curl -s -H "$H" "$API/api/review/queue?limit=5"           # items, counts, estimate_note
curl -s -H "$H" "$API/api/practice/sessions/active"
curl -s -H "$H" "$API/api/plan/today?tz=Europe/London" | head -c 400
curl -s -H "$H" "$API/api/progress/overview" | head -c 400   # includes "memory"
curl -s -H "$H" "$API/api/preferences"
```

Then answer one question in the app and check that XP rises once.

## 8. Android APK

Download `vocabist-preview-arm64` from the latest successful `Android preview APK (arm64)`
run on `main` and follow the manual checklist in `docs/ANDROID_RELEASE_VALIDATION.md`.

## 9. Rollback and recovery

- API: Render -> Deploys -> redeploy the previous successful deploy. The migrated
  database works with the previous API (all changes are additive; `record_answer` keeps
  its signature and keeps FSRS columns it is not sent).
- Database: no down migrations are needed for an API rollback. If 017's `record_answer`
  must be undone, re-run that function's definition from 013. Do not drop the new
  tables while an API release that uses them runs. Use backups or PITR for data recovery.
- Sessions and entitlements are not touched by any of these steps.

## 10. Known limitations

- **Framework vulnerabilities:** Starlette 0.37.2 (pinned by FastAPI 0.110.1) has
  published advisories, including form-parsing DoS and Host-header URL reconstruction
  (pip-audit). Mitigated in this release: form bodies are accepted only on
  `/api/extract-pdf` and declared sizes are capped before parsing. A chunked upload
  without Content-Length to that one route is still unbounded. **Planned fix:** upgrade
  to FastAPI >= 0.137 / Starlette >= 1.3.1 in its own change (Starlette 1.0 removed
  `@app.on_event`, which the app uses).
- pymongo 4.6.3 (legacy MongoDB driver only) has advisories that need client-side field
  encryption, untrusted connection strings or untrusted BSON. None of these is used on
  Render; remove the dependency when MongoDB is retired.
- App dependencies: `decode-uri-component` (via expo-router, high: DoS on malformed URLs)
  and `minimatch` (via @expo/fingerprint, build tooling). The only fix is an Expo SDK
  major upgrade.
- Session tokens are stored unhashed in `user_sessions` (protected by RLS from 019 and by
  the service-role key). Hashing them without logging everyone out needs a dual-read
  transition, which is a planned follow-up.
- Failed-sign-in limits are per API instance (in memory).
- No background answer queue offline; older apps still receive answers in `/practice/start`;
  learner dictionary imports are published to everyone without review.
- Word bank (210 AI-generated words) needs a person's review before publishing; no
  accent-labelled IPA or audio (`docs/CONTENT_READINESS.md`).
- No physical-device test; emulator only.
- Production content and the production database state were not inspected.

## 11. Postponed on purpose

Payments and monetisation: RevenueCat SDK and configuration, checkout, purchases,
renewals, refunds, upgrade screens, new Pro features. The existing server-side
entitlement protection (migration 016) stays as it is and grants nothing new.
