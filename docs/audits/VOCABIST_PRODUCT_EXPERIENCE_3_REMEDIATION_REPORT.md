# Vocabist product experience 3 remediation

Originally branched from `origin/main` `0ea95fb` (Admin 2.0 PRs #57–#67 merged). Updated against `origin/main` `8ad80e6` — PRs **#68**, **#69**, **#70**, **#71**, and **#73** are all now **merged** into `main`.

No production write, migration, deployment, or model-routing change was made.

## NVIDIA Bolt

Bolt (`nvidia/nemotron-3.5-bolt-e4b`, registry key `nemotron-bolt`) is still registered and still the first model for vocabulary enrichment, classification, and several other tasks.

It stays **quarantined for `vocabulary_generation`**. The quarantine was set after NVIDIA's hosted function returned HTTP 400 `DEGRADED function cannot be invoked` (compatibility probe run 49132043792, 2026-12-13) and failed recorded generation calls. This environment has **no `NVIDIA_API_KEY`**, so no new inference was run and no quality numbers were invented. Restoring it for vocabulary generation needs a live reactivation check (healthy endpoint, valid structured output, several consecutive generation calls) and an owner-reviewed routing change. Lightning is unchanged. `CONTENT_AUDIO_TTS` stays false.

## Review queue

The admin-web vocabulary queue (Pending review and Draft) can select words on the **current page only** (25), show the count, clear the selection, publish the selection, or return it for correction.

Publish uses the existing `POST /api/admin/vocabulary/bulk-approve` with `reviewed: true` and `confirm` equal to the count. The server still runs the per-word publish checks. Words that fail stay unpublished. Return uses `bulk-reject`, which now lists each failed id. Successful ids are dropped from the selection so a retry does not repeat them. Selecting every filtered match is intentionally not offered.

## Exam syllabi

Counted from the versioned dataset `indian_exam_content_v1` in the repository. **No live database was queried** and no generation job was started.

| | |
|---|---|
| Exams with topics | 8 (ssc_cgl, banking, upsc, ssc_je, rspcb_jee, rpsc_ae_chemical, scientific_assistant, rpsc) |
| Topics | 54 |
| Pending review | 42 |
| Research | 12 |
| Approved in the dataset | 0 |
| Not generated | 0 of these 8 |
| Failed generation jobs | not available (there is no syllabus job table) |

`GET /api/admin/exams/syllabus/status` and the exam admin page show the same figures. Learners still do not see unapproved syllabus content.

## Raman and home

Raman is a main tab (Home, Raman, Practice, Saved, Profile). Discover stays at `/(tabs)/discover` but is not on the tab bar. The Raman screen has direct links to Home, Practice, Review, Discover, Exams, Progress, and Saved, so those actions do not depend on a chat reply.

Home keeps the header mascot and adds a floating Raman bubble above the tab bar. It opens a short card built only from the loaded home summary (due reviews, words practised today, continue-session link when one exists). It can be hidden for the session. Reduced-motion still uses the existing mascot behaviour.

The tab bar height is 56 plus `useSafeAreaInsets().bottom`, so content sits above Android system navigation instead of a fixed 66px bar. No physical device or emulator screenshot was captured in this session.

## Tests

- `tests/test_px3_syllabus_bolt.py`: 2 passed (dataset counts; Bolt still absent from the vocabulary-generation default chain).
- Frontend `tsc --noEmit`: pass.
- admin-web `tsc --noEmit`: pass.

The full pytest, PostgreSQL, Expo, and admin-web UI suites were not all re-run in this change. No APK was built. `expo-updates` is not the delivery path for this UI; a new Android build is required before an installed app shows it.

## Not done

- Live Bolt benchmark and any routing restoration.
- Bulk select of every filtered word.
- A physical Android safe-area check.
- Production syllabus generation.
