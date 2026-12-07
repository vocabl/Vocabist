# Phase 7 completion report

Global content expansion, feature activation and learning experience completion.
Branch `main`. Nothing was deployed and no production data or migration was touched.

## 1. What was implemented

- **Content batches** (`backend/content_batches/`): 251 words, 10 phrasal verbs, 6 idioms,
  6 expressions, 6 reading articles and 8 scenarios, all provenance `AI_GENERATED`.
- **Review-only imports** (admin API, all audited in `content_audit_log`):
  - `GET /api/admin/content-batches`: what each batch holds, by level.
  - `POST /api/admin/vocabulary/import-batch` with `{"batch": "<name>"}`.
  - `POST /api/admin/articles/import-batch`.
  - `POST /api/admin/scenarios/import-batch`.

  All of them insert missing items as REVIEW, never overwrite an existing item and never
  publish anything.
- **Review queue filters:** `entry_type` (word, phrasal verb, idiom, expression) and `quality`
  (a quality code) on `GET /api/admin/vocabulary/review`, alongside CEFR, part of speech and
  provenance. The admin review screen has chips for all of them and a batch import panel.
- **Provider readiness:**
  - `GET /api/admin/providers/readiness` (admins) shows setting names, other requirements
    such as `ffmpeg`, the affected features and the fallback for each provider. It never
    returns values.
  - `GET /api/capabilities` (learners) returns booleans only.
  - New screen: Admin → *Provider readiness*.
- **Speaking without Azure:** Speaking practice opened from the Practice tab now has a word
  picker (saved words first). Without Azure it is listen-and-repeat. There is no microphone
  request, no recording and no score.
- **Feature activation:**
  - *Learn from anything* (reading, text/PDF import, photo capture, exams) is always visible
    on the Practice tab.
  - The word page shows an honest AI Coach state when NVIDIA is not configured.
  - Photo capture says when photo reading is unavailable and links to text/PDF import.
  - The admin screens have a client guard.
- **Docs:**
  - `docs/PHASE_7_CONTENT_QUALITY_REPORT.md`
  - `docs/PHASE_7_FEATURE_AVAILABILITY.md`
  - `docs/PROVIDER_CONFIGURATION.md`
  - this report

## 2. Features enabled

All 24 features in `docs/PHASE_7_FEATURE_AVAILABILITY.md` can be reached from the app.
Phase 7 fixed these entry points:

- Learn From Anything is no longer collapsed.
- Speaking practice no longer dead-ends without a word.
- The AI Coach no longer offers a button that fails with a generic error.

The daily plan is still the main Home action.

## 3. What works without any provider credentials

These features work with only the backend and database:

- daily plan
- new words, review (FSRS-6) and Smart Review
- all practice modes, including listening (with dictionary or device audio)
- word lessons
- connected words
- learning paths (rule-based copy)
- phrasal verbs and expressions
- confused words
- scenarios with verified checks for written replies
- Speaking Studio as listen-and-repeat
- reading articles
- Learn from your text (paste or PDF)
- exam preparation
- Discover with text search
- progress and insights
- email/password sign-in
- admin review and imports, with `ADMIN_EMAILS` set

## 4. What needs a provider

| Feature | Provider |
|---|---|
| AI Coach | NVIDIA |
| AI feedback on sentences and replies | NVIDIA |
| Translation | NVIDIA |
| Semantic search | NVIDIA |
| Photo word capture | NVIDIA |
| Generated audio | NVIDIA Riva |
| Pronunciation scores | Azure AI Speech, plus `ffmpeg` for Android recordings |
| Purchases | RevenueCat |
| Password reset email | Resend |
| Google sign-in | Google OAuth |

Variables and fallbacks are in `docs/PROVIDER_CONFIGURATION.md`.

## 5. Content added, by CEFR level and type

| Type | A1 | A2 | B1 | B2 | C1 | C2 | Total |
|---|---|---|---|---|---|---|---|
| Words | 51 | 50 | 75 | 50 | 15 | 10 | 251 |
| Phrasal verbs | | 4 | 3 | 3 | | | 10 |
| Idioms | | | | 2 | 3 | 1 | 6 |
| Expressions | 1 | 2 | 2 | 1 | | | 6 |
| Reading articles | 1 | 1 | 1 | 1 | 1 | 1 | 6 |
| Scenarios | 2 | 1 | 1 | 2 | 1 | 1 | 8 |

The brief's targets were about 100 A1–A2, 75 B1, 50 B2 and 25 C1–C2. The word batches have
101, 75, 50 and 25. Field coverage and every quality code are in the content quality report.

None of the new entries has IPA or synonyms. These fields were left empty rather than guessed.

## 6. Published vs awaiting review

- **Published: 0.**
- **Awaiting review after import:** all 273 word and expression entries, 6 articles and
  8 scenarios.

Every item is blocked only by `AI_NOT_REVIEWED`. It becomes publishable when an editor ticks
"I reviewed this" and the remaining gate checks pass. Tests verify this for every entry.

The batches are in the repository. They have not been imported into any database. Importing
them is a manual admin step (section 11).

**Correction:** the Phase 6 expressions, comparisons and scenarios were labelled CURATED and
"not AI-generated". They were also written by the AI assistant. Their stored provenance was
not changed in this phase.

## 7. Schema changes

None. Phase 7 uses the columns from migrations 021–023. The migration order for this release
is unchanged: 010–019 and 021–023 before the deploy, then 020 after it, skipping any already
applied (`docs/SECURITY_RELEASE_CHECKLIST.md`).

## 8. Tests and results

All CI results below are from GitHub Actions on commits `bc2d0dc` and `3b2798b`.

| Check | Result |
|---|---|
| Backend tests (`bc2d0dc`) | 768 passed, including the new `test_phase7_content.py` (8) and `test_phase7_api.py` (8) |
| Backend PostgreSQL job (`bc2d0dc`) | 129 passed, 2 deselected; performance subset 2 passed |
| Backend Docker build (`bc2d0dc`) | success |
| Frontend `npm test` (`3b2798b`) | 182 passed, 0 failed, including the new `tests/phase7.test.mjs` (8) |
| TypeScript, ESLint, `expo install --check` (`3b2798b`) | success |
| Secret scan, dependency audit | success (the dependency audit ran on `bc2d0dc`) |

The first push (`bc2d0dc`) failed two TypeScript checks:

- `colors.background` does not exist in the theme.
- `status` was possibly undefined on the speaking screen.

`3b2798b` fixed both. That commit changed only frontend files, so the backend and
dependency-audit workflows did not run again.

Locally, the pure backend tests and `npm test` were run. The API tests need `fastapi`,
which cannot be installed in this sandbox, so they ran only in CI.

## 9. Android build and emulator

On `3b2798b`:

- **Android preview APK (arm64):** built. `verify-apk.sh` passed, and the manifest still
  includes `RECORD_AUDIO` and `CAMERA`.
- **Android emulator smoke test:** passed. It launched the app, opened onboarding, showed the
  sign-in screen, force-stopped and relaunched the app, and found no crash. The evidence was
  uploaded as the `emulator-smoke-evidence` artifact.

The smoke test does not sign in. It does not open Practice, Speaking or the admin screens.
Nothing was tested on a physical device.

## 10. Limitations

- All new content was drafted by AI and is only as good as a reviewer's check. The automated
  gate checks structure (for example examples containing the word, partner phrases, grammar
  fields and question format). It cannot judge whether a meaning or level is correct.
- No IPA was added. Entries rely on dictionary or device audio for pronunciation.
- The review queue's type and quality filters are applied in the API over the newest
  1,000 matching rows. The screen says so when that limit is reached.
- Provider readiness checks that settings are present, not that they work. Use the NVIDIA
  model ping, and try a recording once Azure is set.
- The capabilities response is cached on the device for up to 10 minutes.
- On Android, pronunciation scoring needs `ffmpeg` on the server. The Dockerfile installs it.
  The capability flag follows the Azure settings only, the same rule as `/speaking/status`.
- There is no separate learner preview. The admin review card shows the full entry.

## 11. Manual steps

1. **Optional providers:** set the variables in `docs/PROVIDER_CONFIGURATION.md` on the backend
   and restart it. Then check Admin → *Provider readiness*.
2. **Import the batches** on the intended database: Admin → *Review Queue* → *Import Phase 7
   content batches…*, one batch at a time. This adds REVIEW items only.
3. **Review and publish** each item. Check meaning, example, level, collocations and regional
   notes. Tick "I reviewed this" and publish. Articles and scenarios have their own admin
   screens.
4. **Phase 6 provenance:** decide whether to re-label the Phase 6 expressions, comparisons and
   scenarios as AI_GENERATED in the database, or record that an editor has reviewed them.
5. **Device check:** on a physical Android phone, sign in. Open Practice → *Speaking practice*,
   pick a word and confirm that no microphone prompt appears without Azure. Open
   *Learn from anything* → *Capture words* and a word page's AI Coach without NVIDIA.

## 12. Commits

| Commit | Content |
|---|---|
| `bc2d0dc` | Content batches, review-only imports, review filters, provider readiness and capabilities, speaking picker, feature activation, tests, quality, availability and provider docs |
| `3b2798b` | TypeScript fixes (theme surface colour, optional speaking note) |
| this commit | This completion report |
