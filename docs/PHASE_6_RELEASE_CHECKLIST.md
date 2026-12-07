# Phase 6 release checklist: Content Intelligence & Speaking Studio

Nothing was deployed. No production migration was applied, and no production data, environment variables or
sessions were changed. All commits carry `[skip render]`.

## What ships

| Area | Docs |
|---|---|
| Content audit with exact counts (`tools/content_audit.py`) | `CONTENT_QUALITY_REPORT.md` |
| Phrasal verbs, idioms, expressions; confused-word comparisons | `PHRASAL_VERBS_AND_EXPRESSIONS.md` |
| Conversation replies in scenarios; 3 new scenarios | `CONVERSATION_PRACTICE.md` |
| Speaking practice with optional pronunciation assessment (Azure AI Speech) | `PRONUNCIATION_STUDIO.md` |
| Expansion plan | `VOCABULARY_EXPANSION_PLAN.md` |

**Fixed along the way:**
- When the publish gate refused a freshly imported word, the API answered 500 (a datetime in the error detail)
  instead of the reasons. It now returns 400 with the blocking codes.
- `expo-image-picker` was configured with `microphonePermission: false`, which strips `RECORD_AUDIO` from the Android
  manifest even when another plugin needs it. It now uses the same microphone text as expo-audio.
  `.github/scripts/verify-apk.sh` now fails the build if `RECORD_AUDIO` is missing, or if a blocked permission
  (`SYSTEM_ALERT_WINDOW`, `READ_EXTERNAL_STORAGE`, `WRITE_EXTERNAL_STORAGE`) appears.

## Database: migration 023

`backend/migrations/023_expressions_and_comparisons.sql`. It requires 022.

- **`words`**: adds `entry_type` (existing rows become `word`), `phrasal`, `literal_meaning`, `regional_notes`,
  `dialogue` and `practice_items`, with shape constraints.
- **`word_comparisons`**: a new table with RLS, `service_role` only.
- **`set_comparison_status`**: security invoker, pinned search_path, `service_role` only.
- **`scenarios`**: adds `response_tasks`; the category check gains `meeting_people`.
- **Safety:** additive, and safe to run twice. The previous API ignores the new columns, so 023 is safe before the
  deploy.

Order for this release (full order in `SECURITY_RELEASE_CHECKLIST.md`): 010-019 and 021-023 before the deploy
(skip those already applied); 020 after.

## Manual steps (need your access)

1. **Supabase:** back up (or note the point-in-time-recovery window).
2. **Run 023** (and 021/022 if not applied yet), then `NOTIFY pgrst, 'reload schema';`.
3. **Verify:** `SELECT entry_type, count(*) FROM words GROUP BY 1;` should return only `word` before any import.
   Also `SELECT relrowsecurity FROM pg_class WHERE relname = 'word_comparisons';` should return `true`.
4. **Speaking (optional; leave off to ship without it):**
   1. Create an Azure AI Speech resource in a region that offers pronunciation assessment for en-US, en-GB, en-CA and
      en-AU.
   2. Check current pricing; a Microsoft Q&A answer quotes about $1 per audio hour at standard real-time rates.
   3. Set `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION` on the Render service (backend only).
   4. Update the Play Store data-safety form ("voice or sound recordings, not stored, processed by a service
      provider") and publish the updated privacy policy.
   5. Without these, `/speaking/status` reports unavailable, the app offers listen-and-repeat only, and the microphone
      is never requested.
5. **Render:** manual deploy of the final `main` commit. The Docker image now installs `ffmpeg` (Debian package),
   which is used only for speaking recordings.
6. **App build:** the Android manifest now includes `RECORD_AUDIO`, requested only when the learner taps Record.
   Store listings must mention microphone use.
7. **Smoke tests with a test account:**
   - `GET /api/expressions` returns 200 with an empty list until review;
   - `GET /api/comparisons` returns 200;
   - `GET /api/speaking/status` returns 200;
   - a published scenario's `/respond` with a short reply returns verified checks.
8. **Editorial:** in Admin,
   - Review queue, "Import curated phrasal verbs & expressions": review and publish each one;
   - Confused words, Import: review and publish;
   - Scenarios, Import: publishes the new and updated scenarios once reviewed.

   Scenarios already imported in Phase 5 are not overwritten. To get the new reply tasks on them, edit them in Admin
   (`PATCH /api/admin/scenarios/{id}`) or archive and re-import them.

## Rollback

Roll the API back on Render. Migration 023 can stay. Without the provider key, speaking is already off.

## Known limitations

- **The word bank is still unreviewed** (210 entries). No content was bulk-published.
- **Speaking was not tested against a live provider or a physical device.** CI uses a mocked provider; the emulator
  smoke test does not record audio.
- **International English is assessed with the en-US model**, and the app says so.
- **Recognition confidence and transcription are not used as pronunciation scores** for any other provider.
- **Mongo backend:** comparisons, scenarios and paths need PostgreSQL.
