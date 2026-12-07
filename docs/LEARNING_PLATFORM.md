# Learning platform (Phase 4)

What the learning features do, where their data comes from, and what they do not do.
Everything reuses the existing systems: FSRS-6 Smart Review (`smart_review.py`), the
atomic answer and XP functions (migrations 013 and 017), learning sessions (015), the
AI Gateway and session-token auth. There is no second XP or progress system.

## Deployment order

1. Apply migration `021_content_model_and_reading.sql` **before** deploying this API. The
   API reads `articles.status`; without 021 the article endpoints fail. 021 only adds
   columns (existing articles default to PUBLISHED) and replaces `set_word_status` with
   the same signature, so the previous API keeps working after it.
2. `NOTIFY pgrst, 'reload schema';`
3. Deploy the API, then the app. Older app builds keep working: every new response field
   is additive.

The full order (010-019 and 021 before the deploy, 020 after) is in
`SECURITY_RELEASE_CHECKLIST.md`.

## Content

| Feature | Behaviour | Code / test |
|---|---|---|
| Content model | `register` (formal / neutral / informal / technical), `grammar_patterns`, `domains`, reviewer fields; all optional, validated when present | `content_quality.model_field_problems`, `test_pg_content_model.py` |
| Review workflow | review list with quality codes and CEFR / part-of-speech filters; content edits limited to an allow-list, audited by field name; a published word must keep passing the gate | `admin_routes.py`, `test_admin_publish_api.py` |
| Reviewed publish | AI-written content needs `{"reviewed": true}`; the tick clears only `AI_NOT_REVIEWED`, every other check still runs (bulk approve too) | same |
| Unpublished words | `GET /words/{id}` returns 404 for a non-published word unless the learner already practised or saved it; editorial fields (`reviewed_by`, `source_mongo_id`, ...) are never sent | `test_discovery_api.py` |
| Articles | same lifecycle as words (REVIEW / PUBLISHED / ARCHIVED, audited); learners see published articles only | `test_reading_api.py` |

## Vocabulary learning

- **Natural word partners** (`collocation` practice mode): blanks the headword in one of the
  word's stored collocations; distractors share its part of speech. Only collocations with
  the exact headword once are used ("the storm abated" is skipped), so the answer is never
  an inflected form. Counts as *context* evidence for Smart Review.
- **Use it naturally** (word page): stored collocations, grammar patterns and register.
  The section is hidden when a word has none; nothing is generated on the device.
- **Discover, picked for you** (`GET /discover/overview` → `suggestions`): unseen published
  words, each with its reason:
  - synonyms, opposites or confusable words of words the learner recently practised or saved;
  - vocabulary notes of articles they finished;
  - new words at their CEFR level.
  Words they already practised or saved are never suggested.
- **Sentence feedback** (`POST /words/{id}/sentence-feedback` → `feedback`): *Your sentence /
  What you did well / One improvement / A more natural version / Why / Try again*.
  - Each part carries `source`: `verified` (decided by the server: word used, length,
    copied example, capital letter and punctuation) or `ai` (a model's opinion). The app
    labels AI parts "AI suggestion, may be wrong" and the meaning/grammar chips "AI opinion".
  - A server-verified problem always comes first as the one improvement. The AI is not
    called for sentences the server can already reject.
  - The prompt tells the model not to invent problems; a "more natural version" equal to
    the learner's sentence is dropped.
  - Feedback never changes progress or XP.

## Retention (Smart Review)

`smart_review.review_insights`, shown on the Practice card (`/practice/overview` → `reviews`)
and Progress (`/progress/overview` → `memory_insights`). All values are FSRS-6 estimates and
are labelled as such.

| Field | Meaning |
|---|---|
| `estimated_minutes` | due reviews at 1.2 items per minute (the daily-target pace) |
| `needs_attention` | words still being learned whose last answer was wrong or whose estimated recall is below 70 % |
| `recently_mastered` | first mastered in the last 14 days |
| `maintained` | mastered words answered correctly in the last 30 days |
| `forget_soon` | not due yet, due within 3 days (FSRS schedules a review when predicted recall reaches its target) |

## Reading and listening

- **Reading**: comprehension questions are sent without answers. `POST /articles/{id}/check`
  scores them on the server and records `article_completed`. Reading never changes word
  progress or XP. Vocabulary notes link to published words.
- **Progress**: `skills` gives accuracy for recognition, recall, context and listening over
  30 days. It uses the `skill` stored on each answer event and falls back to the mode for
  older events. A rate needs at least 5 answers. `reading` counts finished articles and the
  latest comprehension score per article.
- **Listening questions** show only "Listen, then choose/type the word you hear"; the word is
  shown after answering.
  - The question payload still contains the headword, which the device-speech fallback needs.
    A learner who inspects network traffic could read it. This is acceptable for practice,
    not for a test.
  - A word that is being re-taught after repeated misses (`reinforce`) shows its lesson card
    first, including in a listening session. That is deliberate.

## Pronunciation and accents

- `/words/{id}/audio` returns `us_url` / `uk_url` only for recordings the dictionary source
  names `-us.mp3` / `-uk.mp3`. Any other recording (for example `-au.mp3` or no suffix) is
  returned as `url` and the app plays it without an accent label. Rows stored before this
  change are re-labelled on the next request (`english_variants.classify_recordings`).
  App builds older than this release ignore `url`; for such words they use device speech.
- Generated speech uses the configured NVIDIA Magpie voice (`TTS_VOICE`, default en-US); the
  app labels it "Generated voice", never US or UK.
- No IPA or audio is generated or guessed; `PRONUNCIATION_ACCENT_UNVERIFIED` warns when US/UK
  IPA is missing or identical.

## Speaking: not implemented

A pronunciation exercise needs speech recognition or pronunciation assessment. Neither exists:

- the AI Gateway has only text-to-speech for audio (`Task.SPEECH_SYNTHESIS` → `magpie-tts`);
  its tasks have no ASR or assessment;
- the app blocks `RECORD_AUDIO` and sets `microphonePermission: false` for expo-audio and
  expo-image-picker (`frontend/app.json`).

Adding it would need:

1. an ASR or pronunciation-assessment model routed through the existing AI Gateway (for
   example NVIDIA Riva ASR), with usage limits like sentence feedback;
2. microphone permission, a privacy-policy update and Play Store data-safety changes (voice
   recordings are personal data);
3. a decision on whether audio is stored (recommended: not stored, processed in memory).

Until then the app does not claim to assess speaking.
