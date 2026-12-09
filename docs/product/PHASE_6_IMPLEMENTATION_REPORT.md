# Phase 6 implementation report: Reading and learning tools

**Status: partially completed.** Everything below is implemented and tested, except where an
item is marked otherwise. Two items need the owner: server-side storage of where a word was saved
from, and a physical-phone check.

**Commits:** `ab3a943` (backend), `76189a4` (app and backend fixes), `aa142f1` (lint fix), and the
documentation commit that adds this file. The audit that came first is in
`PHASE_6_FEATURE_AUDIT.md`.

## What changed

### Reading (`app/read/index.tsx`, `app/read/[id].tsx`, `src/utils/reading.ts`)

| Change | Status |
|---|---|
| Error states. The list shows offline or error with retry, and an empty state that offers to clear filters. The reader shows "not available" (404) with a link to all articles, or offline or error with retry. Before, a failed article stayed on the loading skeleton forever | Implemented and verified (tests; the emulator opens articles) |
| Article text is split into paragraphs and sentences. Only the word is tappable: quotes, commas and dashes are not. Apostrophes, hyphens and accented letters stay part of the word. The tapped word is highlighted, so it is clear which word was looked up | Implemented and verified (tests); the emulator article-lookup check covers the first word |
| A thin reading-progress bar from the real scroll position | Implemented; tested in unit tests |
| The reading position is kept on this device and restored, with "Back where you stopped on this device" and "Start from the top". The reader now opts out of the global scroll reset, as the only screen that does, so returning from a word page keeps the place | Implemented; unit-tested; not yet checked on a device (not in the emulator script) |
| "Continue reading" (an article started and not finished) and "Recently opened" (three) on the list, each labelled "saved on this device". Only published articles are offered | Implemented; unit-tested |
| Search over title and summary (accents and case ignored). Topic chips appear only for topics that have articles, with counts. The topic is shown on each card. One request loads the list, and filters are applied on the device | Implemented; unit-tested |
| Completion block: "Article finished", the score, and the measured time on the page (shown only if 1 minute or more). "Picked for you" is refreshed after finishing | Implemented |
| One `article_completed` per article. Trying the questions again is still scored, but Progress no longer counts a second read (`first_completion` in the response) | Implemented and verified (backend tests) |

### Tap-to-learn (`GET /api/lookup`, `backend/reading_tools.py`, the reader sheet)

| Change | Status |
|---|---|
| The tapped word keeps apostrophes, hyphens and accents ("well-known", "o'clock", "café") | Verified (backend and frontend tests) |
| Word forms find their entry: "studies" → study, "borrowed" → borrow, "children's" → children. The sheet says "you tapped 'borrowed'" | Verified (backend tests, e2e) |
| The sentence is sent with the lookup (`context`, at most 500 characters) | Verified |
| A published word with several stored meanings shows the one that shares the most words with the sentence first. It is labelled "In this sentence (chosen automatically from its stored meanings)", and the main meaning is shown under it. With no overlap, the main meaning is shown | Verified (tests) |
| For dictionary words, the meaning that fits the sentence is chosen from all the dictionary's meanings ("Meaning chosen to fit this sentence"). The AI fallback receives the sentence and is still labelled machine-written. No IPA is ever asked of the AI | Verified with stubbed dictionary and AI (tests); the real providers were not called from here |
| Server cache for dictionary entries and AI answers: 1,000 entries, 24 hours, in process. Successful AI answers only, so a timeout can be retried. Repeated taps no longer repeat network or AI calls | Verified (test: second tap, no second request) |
| Sheet: part of speech, labelled IPA, synonyms (published words), example of the chosen meaning, "Open the full lesson" (published words), and "Saved" after saving. One save at a time; a saved word cannot be saved twice; the confirmation appears only after the server confirms | Verified (source tests) |
| Real bug found by CI: the canonical-key repository lookup returns only an id, so the first version of the new lookup returned 500 against the real stack. Fixed: the lookup now loads the full row | Verified (e2e-api) |

**Not done:** multi-word expressions are not tappable as one unit. The article's "Useful
expressions" list already covers them.

### Capture (saving words)

- **Duplicates:** a word is still saved once per learner (unique key). Saving a form now reuses
  the base entry: `ensure_word` tries base forms before creating anything.
- **Where the word was met:** the sentence, article and date are kept on this device (at most
  three per word, the same sentence once), and shown on the word page as "Where you met it".
- **Not implemented, owner action:** keeping this on the server needs a new table, for example
  `saved_word_contexts(user_id, word_id, sentence, source, article_id, created_at)`. That is
  additive and backward-compatible, but it needs a migration applied by the owner. It was not
  created in this phase, to avoid an unapplied schema change.
- **Unchanged:** unsaving keeps progress. Saved words reach review through the existing
  `source=saved` sessions and Smart Review once practised. Saving does not count as practice or
  mastery.

### Learn from Text (`app/import.tsx`, `src/utils/learnFromText.ts`, `POST /api/extract`)

| Change | Status |
|---|---|
| The 15-word session limit is explained ("Up to 15 words in one session; N chosen"). At most 15 are preselected, dictionary words first; choosing a 16th is refused with a message. Before, "Learn 40" silently used 15 | Verified (tests) |
| Each word shows the sentence it was found in (tap a chip) and its definition when it is a dictionary word | Verified (backend and frontend tests) |
| Names (capitalised everywhere except at the start of a sentence, and acronyms) are left out and listed. Contractions are left out. Forms of one word are merged. Base forms are matched to dictionary entries ("borrowed" → borrow) | Verified; a name that only ever starts a sentence cannot be told apart from an ordinary word, so it stays in the list |
| Words that are not in the dictionary are marked "*", with a note on where their meaning will come from | Implemented |
| Limits: 50,000 characters, with a counter (server 413 and a client check) | Verified |
| Failures keep the text and show an inline message with "Try again": offline, timeout, too long, PDF too large, scanned PDF, unreadable file. One extraction at a time (double taps). The PDF upload has a 60-second timeout | Verified (tests) |
| Unchanged: nothing is saved until the learner starts the session; the session uses the existing question engine and validation | – |

### Capture Words (`app/visual-capture.tsx`, `/api/visual-capture/*`)

- **Typed payloads (Pydantic):**
  - `max_words` 1–30; a bad value is now a 422 instead of a 500.
  - At most 50 words, with bounded fields.
  - Unknown fields are dropped before ingestion.
- **Review explained:** after sending, the app says the words "appear in Vocabist after review".
  A note explains that new words cannot be practised until an editor checks them.
- **Learning words that already exist:** captured words already in Vocabist can be learned at
  once ("Learn N words already in Vocabist"). Sessions use published words only, so an
  unreviewed word is never shown.

### Comprehension

The existing questions were kept: three per article, checked on the server, each with an
explanation. No questions were generated. The completion block is new, and so is the
one-completion rule.

### Daily goal

No change. Reading, lookups, saving and extraction still never write progress or answer events.
A test checks the four routes and the screens.

## Backend and database

- **New pure module `backend/reading_tools.py`:** normalisation, base forms, context sense and extraction.
- **Changed handlers in `server.py`:**
  - `/lookup`: adds the `context` parameter. The new response fields are additive: `tapped`,
    `context_sense`, `meaning_count`, `synonyms`, `phonetic_us`, `phonetic_uk`, `in_context`.
  - `dictionary_lookup` and `ai_define`: take an optional context; caching added.
  - `ensure_word`: reuses base forms.
  - `/extract` and `/extract-pdf`: each item gets `context` and `form`; the response gets
    `skipped_names` and `truncated`; text over 50,000 characters is a 413.
  - `/articles/{id}/check`: adds `first_completion`.
  - `/visual-capture/*`: typed bodies.
- **Contracts:** existing request and response fields are unchanged.
- **Database: no change, no migration.**
- **Tests:**
  - New: `tests/test_reading_tools.py` (pure) and `tests/test_phase6_reading.py` (API, in process).
  - `tests/conftest.py` clears the new caches between tests.
  - One existing assertion changed on purpose: `test_reading_api` expected two completion
    events after two checks. That double counting is exactly what was fixed, so it now expects
    one (the first attempt).

## Accessibility and international text

- **Screen readers:** labels on back buttons, level and topic chips (selected state, article
  counts), word chips (checked state, "not in the dictionary"), the reading progress bar, the
  continue card and the save button (states whether the word is saved).
- **Touch targets:** at least 40–44 dp.
- **Long words:** the sheet headword can shrink. The reader body is limited to 680 dp on wide
  screens.
- **Text handling:** accented Latin letters, curly apostrophes and quotes, and en/em dashes are
  handled when splitting and normalising text. Search ignores accents and case.

## Performance

- **Article list:** one list request instead of one per level filter.
- **Lookups:** the server cache spares repeated dictionary and AI calls.
- **Device writes:** the reading position is written at most every 2 seconds, and on leaving.
- **Long texts:** extraction is linear. Text is capped at 50,000 characters, and the extraction
  test runs 400 sentences.
- **Not done:** `/articles/recommended` still loads up to 40 articles one by one (N+1). The list
  is small, so it was left.

## Tests (actual results)

| Check | Result |
|---|---|
| Frontend tests (`npm test`) | 304/304 locally and in CI; 16 new in `tests/reading.test.mjs` |
| TypeScript, ESLint, `expo install --check` | Passed in CI (Frontend checks on `aa142f1`); ESLint first failed on `76189a4` (render-time `Date.now()`), fixed in `aa142f1` |
| Backend tests | 939 passed in CI on `76189a4` (23 new); e2e-api and PostgreSQL jobs passed |
| Android APK | Run 48271849897 (`aa142f1`): 52,509,452 bytes, SHA-256 `d9bc303d…332f6405`, GWP-ASan disabled, artifact `vocabist-preview-arm64` (id 16268870415) |
| Emulator, first attempt (run 48271849831) | Every check passed: API 101/0 and 17/0; UI 31/0, 2/0, 7/0, including "article word lookup finishes" and "article still open after closing the word sheet". The job failed because the production-build smoke step crashed once in Android System WebView (F-110) |
| Emulator, second attempt (same run) | Passed: smoke, API 101/0 and 17/0, UI 31/0 and 2/0, 5/5 restart cycles |

## Remaining limitations

- **Device-only data:** reading positions and "where you met it" are kept on the device. They
  do not follow the learner to another phone until a server table exists (owner decision and
  migration).
- **Meaning choice:** the context meaning is chosen by word overlap, not by understanding.
  With no shared words the main meaning is shown. It is labelled as automatic.
- **Lookups and the dictionary:** dictionary lookups depend on dictionaryapi.dev; the AI
  fallback depends on the configured provider. Words looked up for Listen or Save still become
  IMPORTED dictionary entries, as before.
- **Names:** a name that only ever starts a sentence is not recognised as a name.
- **Not verified on a device:** position restore after returning from a word page is unit-tested,
  but the emulator script does not exercise it.
