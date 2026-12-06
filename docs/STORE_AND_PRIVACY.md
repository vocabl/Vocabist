# Store listing, privacy and security readiness

## App Store description (draft)

**Vocabist — learn the words that matter**

Vocabist builds a strong English vocabulary through a calm daily routine.

- Daily mission: a short set of new and due words, chosen for your level and goals.
- Understand: clear definitions, natural examples, IPA, recorded or generated
  pronunciation, synonyms, antonyms and word families.
- Recall: active practice (meaning recall, definition to word, context completion,
  synonyms and spelling) with spaced review that brings words back before you forget.
- Use: write your own sentence and get feedback.
- Translate: see the meaning and example in Hindi, Spanish, French, German,
  Japanese, Chinese, Portuguese or Arabic.
- Visual Capture: photograph a textbook page and turn it into a study list.
- Progress: words learned and mastered, recall accuracy, streaks and CEFR levels,
  all from your own study history.

Subtitle (30 chars): `Learn the words that matter`
Category: Education. Age rating: 4+ (no user-to-user content).

## Google Play short description (80 chars)

`Daily vocabulary missions, spaced review, pronunciation and real practice.`

Full description: reuse the App Store text above.

## Privacy policy: required content

A public privacy policy URL is required by both stores before submission. It
must state accurately:

- **Collected:** email, name and password hash (or Google account email/name);
  learning data (words studied, answers, review schedule, saved words, study
  sessions, sentences you submit); basic usage events for app functionality.
- **Images:** photos sent for Visual Capture are processed in memory to extract
  words and are not stored (verified: no image bytes are written to the database,
  logs or disk).
- **Processors:** Supabase (database hosting); NVIDIA (AI inference: text you ask to
  translate, sentences you submit, words for explanations, and images for Visual
  Capture); Google Cloud (API hosting); Google Sign-In if used.
- **Not done:** no advertising, no tracking across apps, no sale of data.
- **Deletion:** in-app, Profile → Account → Delete account (`POST /api/account/delete`,
  implemented 2026-12-03; details in `docs/PRIVACY_FACTS.md`).
- **Contact:** a support email address.

The in-app pages (`frontend/app/legal/privacy.tsx`, `terms.tsx`) already cover
these points with owner details as documented placeholders. A public web copy is
still needed for the store listings. See `docs/PRIVACY_FACTS.md` for the source of
each statement and the placeholder variables.

## Data safety (Play) / privacy nutrition label (Apple)

Data linked to the user, for app functionality only, not used for tracking:
contact info (email, name), user content (sentences, saved words, photos processed
transiently), app activity (study history). Data is encrypted in transit (HTTPS).
The iOS privacy manifest is declared in `frontend/app.json` (`privacyManifests`).

## Security review (2026-12-02)

| Area | Status |
|---|---|
| API keys | NVIDIA and Supabase service-role keys exist only on the backend (Secret Manager in production). The app bundle contains only `EXPO_PUBLIC_BACKEND_URL` and optional public Google OAuth client IDs |
| Mobile env vars | Only `EXPO_PUBLIC_*` values are inlined into the bundle, and all of them are public by design |
| Auth persistence | Opaque Bearer session token in `expo-secure-store` (Keychain / Keystore); an offline launch keeps the session, and only a 401/403 signs the user out |
| Session lifetime | Existing 7-day server sessions; no refresh token (the user signs in again after expiry) |
| Authorization | Every learner route depends on `get_current_user`; admin routes are gated by the server-side `ADMIN_EMAILS` allowlist (tested: 401/403) |
| Practice integrity | Answers are scored on the server only; the client `correct` flag is ignored (422 without an answer). Attempt ids are applied once, also under concurrent duplicates; session completion is idempotent and uses only server-recorded answers |
| Device data on sign-out | Query cache, recent searches and the unfinished session are cleared on sign-in, sign-out and account deletion, so a second student on the same device sees none of the first student's data |
| Google sign-in | ID token verified server-side with Google (issuer, audience = configured client IDs, verified email) |
| Rate limits | AI Coach daily quota (existing); translation 40/h (free) and 400/h (pro); sentence feedback 20/h and 200/h, per user and per instance |
| Supabase RLS | Unchanged. The API uses the service role; the app never talks to Supabase directly |
| Logging | Request logs contain no tokens, bodies or query strings; usage records contain no prompts, images or keys |
| Images | Visual Capture images are only held in memory for the request |
| Analytics / crash reporting | First-party `analytics_events` only; no third-party SDK. Crash reporting (for example Sentry) is not integrated yet |

## Store asset checklist

- [ ] App icon 1024×1024 without transparency (`frontend/assets/icon.png` exists; check it has no alpha for iOS)
- [ ] Android adaptive icon foreground (`frontend/assets/adaptive-icon.png` exists)
- [ ] Splash image (`frontend/assets/splash-icon.png` exists)
- [ ] iPhone 6.9" and 6.5" screenshots; iPad 13" if `supportsTablet` stays on
- [ ] Play phone screenshots (2–8) and a 1024×500 feature graphic
- [ ] Privacy policy URL, support URL, support email
- [ ] App Store age rating questionnaire, Play content rating and Data safety forms
- [ ] Demo account for App Review (email/password) with some study history

## Open items before public submission

1. Owner legal details: operator name and address, support email, public privacy
   and terms URLs, backup retention, minimum age, governing law
   (`docs/PRIVACY_FACTS.md`). The in-app texts need the owner's (or a lawyer's) review.
2. ~~In-app account deletion~~: done (Phase 6). A public web page describing how to
   delete an account is still needed for the Play listing.
3. A hosted HTTPS backend. Done: the app has the Render address built in
   (`PRODUCTION_API_URL`). The staging service is on the Starter plan.
4. Developer accounts (Apple, Google Play) and an Expo account; see
   `docs/MOBILE_RELEASE.md`. Play release signing is separate from the
   debug-signed preview APK.
