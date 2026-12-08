# Privacy facts and legal placeholders

The in-app Privacy policy (`frontend/app/legal/privacy.tsx`) and Terms of
service (`frontend/app/legal/terms.tsx`) describe only what this version of
the code does. This file records where each statement comes from, which
details the owner still has to supply, and the test accounts used in QA.
Review it whenever data handling changes.

## Owner-supplied placeholders (not invented)

Set these build-time variables (for example in `eas.json` → `build.<profile>.env`).
Until every required value is set, both legal pages show one notice at the top ("Draft, not a final
policy") that names the missing details. They never show placeholder lines (`src/legal.ts`, `legalStatus`).

| Variable | Meaning | Status |
|---|---|---|
| `EXPO_PUBLIC_OPERATOR_NAME` | Legal name of the person or company operating Vocabist | Not provided |
| `EXPO_PUBLIC_OPERATOR_ADDRESS` | Postal address for legal notices | Not provided |
| `EXPO_PUBLIC_SUPPORT_EMAIL` | Support and privacy contact; also enables "Contact support" in Profile | Not provided |
| `EXPO_PUBLIC_PRIVACY_URL` | Public web copy of the privacy policy (both stores require a URL) | Not provided |
| `EXPO_PUBLIC_TERMS_URL` | Public web copy of the terms | Not provided |
| `EXPO_PUBLIC_LEGAL_UPDATED` | Date the owner (with legal review) approved the texts (YYYY-MM-DD) | Not provided |
| `EXPO_PUBLIC_MINIMUM_AGE` | Minimum age to use Vocabist (whole number, 13–21) | Not provided |
| `EXPO_PUBLIC_GOVERNING_LAW` | Governing law and courts for the terms | Not provided |

Decisions the texts still leave open (not shown as placeholders in the app):

- backup retention period of the database provider plan (the privacy text says only that copies in
  backups, if any exist, are not removed immediately);
- paid-plan terms (purchases are not offered in this version).

The texts are a factual draft, not legal advice, and make no compliance claims
(GDPR, COPPA and so on). The owner should have them reviewed before publication.

## Verified data facts

| Statement in the app | Source in code |
|---|---|
| Email, name, bcrypt password hash stored | `server.py` `register`, `pwd_ctx` |
| Google sign-in stores email, name, picture; no Google password | `server.py` `/auth/google` |
| Learning data: answers, progress, saved words, sessions, profile settings | `db/base.py` `USER_DATA_TABLES` |
| Sentence text not stored, only a `sentence_written` event | `server.py` sentence feedback route |
| Conversation replies not stored, only a `scenario_response` event | `server.py` `/scenarios/{id}/respond` |
| Speaking: recording only after tapping Record, max 30 s, deleted from the phone after upload | `frontend/app/speaking/index.tsx` (`discard`) |
| Speaking: audio converted in memory, sent to Azure AI Speech, not stored or logged; only scores kept (`speaking_attempt`) | `backend/ai/speech_assessment.py`, `server.py` `/speaking/assess` |
| Azure real-time speech to text / pronunciation assessment does not store request audio | Microsoft "Data, privacy, and security for Speech to text" (learn.microsoft.com) |
| Photos/documents processed in memory, not stored | `ai/tasks/multimodal.py`, Visual Capture routes |
| Translations cached in process memory up to 7 days, not linked to a user | `server.py` translation cache |
| Device-only: session token (SecureStore), language, accent, recent searches, unfinished session | `frontend/src/auth`, `src/utils/storage.ts`, `src/utils/resume.ts` |
| An unfinished practice session resumes only on the same device | `src/utils/resume.ts` (local storage); the UI says "saved on this device" |
| AI processing by NVIDIA | `ai/providers/nvidia.py` |
| Database: Supabase | `db/supabase_repo.py`, `DB_BACKEND=supabase` |

## Account deletion

`POST /api/account/delete` (Profile → Account → Delete account).

- Ownership comes only from the Bearer session token; the body cannot name another user.
- Email accounts re-enter their password. Google accounts (no password) type
  their account email instead, which is a weaker confirmation than a fresh
  Google sign-in.
- Removes, for that user only: `user_sessions`, `ai_coach_usage`,
  `analytics_events`, `study_sessions`, `saved_words`, `user_word_progress`,
  `subscriptions`, `profiles`, then `users`. The foreign keys also cascade from
  `users`. Re-running the delete is harmless.
- Afterwards the server checks the user is gone (500 otherwise), blanks the
  user id on that user's lines in the AI usage log (`ai/state/usage.jsonl`), and
  clears in-memory caches.
- An audit log line records a sha256 reference to the user id, not the email.
- The app clears its query cache, recent searches and the unfinished session,
  then signs out.
- Not covered: database backups held by the provider (retention not specified),
  and words the user imported into the shared library (not linked to the user).

## Test accounts

Disposable accounts created during QA. They contain test data only.

| Account | Purpose | State |
|---|---|---|
| `phase5-new-421565b2@vocabist.app` | Phase 5 new-student checks | Kept |
| `phase5-history-cdf299b8@vocabist.app` | Phase 5 student with study history (its password was changed by the Phase 5 password-change check) | Kept |
| `phase6-delete-45694f0d@vocabist.app`, `phase6-delete-2b35cb25@vocabist.app` | Phase 6 account-deletion checks | Deleted by the checks (0 rows left) |
| `phase6-keep-8ea9204e@vocabist.app`, `phase6-keep-56ec8e55@vocabist.app` | Phase 6 "other user untouched" checks | Kept |
