# Listen & Repeat and the Learn New Words intro

December 2026. Android only.

## What changed

### 1. Learn New Words intro (`frontend/app/session.tsx`)

The intro was a title, three numbers and a lot of empty space above the Start button. It now
has these parts.

- **An illustration.** `src/components/learning/IntroIllustration.tsx` shows three stacked word
  cards for meaning ("Aa"), pronunciation (a speaker and a sound wave) and example (quotation
  marks). It is drawn with react-native-svg in theme colours only: midnight navy, muted gold and
  ivory surfaces, with their dark-mode equivalents. It is hidden from screen readers, and the
  test rejects hard-coded hex colours in it.
- **Session information:** questions (or questions left), words, new words and an estimated
  length (about 20 s a question and 40 s a new-word card).
- **A preview of the new words.** Each card shows the headword, part of speech, CEFR level, IPA,
  meaning and example, each with a small gold icon. Above the cards, indicators count how many
  meanings, pronunciations and examples the preview has. Parts the data does not have are left
  out; nothing is invented.
- **Better use of space.** The content scrolls, and Start stays fixed below it.

The preview shows only the new words, which the session teaches on a card before testing them.
Review words are tested without a card first, so listing or playing them would give answers
away (the answer-leakage rule). The intro counts them instead: "Also 4 words to review. They are
not shown here, so the questions still test you." `introPreview()` enforces this, and
`tests/learning-intro.test.mjs` checks it.

### 2. Listening before the quiz

- **Listen to all words** plays each new word once, in order. Each word plays to the end, with a
  0.7 s pause between words. It stops when tapped again, when Start is tapped, or when the screen
  closes.
- **Each word card has its own Listen button.** The source that actually played is shown under
  it:
  - "UK recording" or "US recording", only when the dictionary labelled the recording;
  - "Recording (accent not stated)" otherwise;
  - "Generated voice (American English)";
  - "Your device's voice".
- **Audio is prepared** as soon as the intro opens (`prepareWords` in `src/utils/audio.ts`):
  - **Lookups:** one audio lookup per word, three at a time. The new words come first, and the
    intro shows each one's progress, for example "Preparing audio… 2 of 5". The other session
    words follow quietly, so listening questions later do not wait for a download.
  - **Loading and failure:** a spinner shows on a word while it loads. A word that fails shows
    "…couldn't load; they will use your device's voice", and a Retry link asks again for only
    the failed words.
  - **No repeated downloads:** lookups are cached for the app session, and concurrent requests
    share one fetch. A failed lookup is not cached, so Retry and later plays ask again. The
    per-question `ListenPrompt`, the word page and Listen & Repeat use the same cache.
- **Local caching, where licensing permits.** Vocabist's own generated audio is saved in the
  app's cache folder (`vocabist-audio/`, which Android may clear) and played from there, so it is
  downloaded once. Dictionary recordings (dictionaryapi.dev, mostly from Wikimedia Commons) are
  **not** written to disk: our data does not record each file's licence. They are streamed when
  played.

### 3. Listen & Repeat recording (`frontend/app/speaking/index.tsx`)

Before this change, the screen recorded only when Azure pronunciation assessment was configured.
It also uploaded automatically when the learner tapped Stop. Now it works like this.

| Step | Behaviour |
|---|---|
| Record | Always offered, local. The microphone permission is asked for only on this tap (one request in the code; tested). |
| While recording | A red dot, elapsed time against the limit ("0:07 / 0:30"), a progress bar, **Stop** and **Cancel**. Stop can't fire twice; the time limit stops automatically. |
| Cancel | Stops and deletes the recording. Nothing is kept or sent. |
| After Stop | "Your recording · 0:07 · on this phone only", with **Play my recording**, **Compare with the model**, **Delete** and **Record again**. Nothing is sent. |
| Send for pronunciation feedback | Shown **only** when the server reports a configured provider (`/speaking/status.available`, and on Android `accepts_compressed`). Sent only on tap. |
| Without a provider | "Recording and playback work on this phone. Automatic pronunciation scoring is not available yet, so no score is shown and your recording is not sent anywhere." No score is ever shown. |
| Leaving the app while recording | The recording is discarded ("Nothing was sent"). |
| Leaving the screen, Record again, Delete, choosing another word | The file is deleted. |

**Duplicate submissions** are prevented in three ways:

- Send is disabled while sending and after a result.
- A recording is sent at most once, with one request id. The server also returns `duplicate`
  for a repeated id.
- "Try sending again" appears only when the request never reached the service (offline, 502,
  503 or 504), and it reuses the same request id.

**Scores** come only from the provider's response. With no provider, the result block cannot
appear.

### 4. Progress and the daily goal

Listening (the intro, word pages, Listen & Repeat) only reads `/words/{id}/audio`. A
pronunciation check writes a `speaking_attempt` event. Neither writes progress, XP or an
`answer_submitted` event. Only answered questions count toward words practised.
`backend/tests/test_listening_goal_api.py` checks this: Home's `words_practiced` and `answered`
are unchanged after three audio lookups and one scored speaking check. The frontend tests check
that neither screen calls an answer, progress or session endpoint.

## Verification

| Capability | How it was verified | Not yet verified |
|---|---|---|
| Intro layout, preview rules, indicators, session length | Pure tests and source checks (`tests/learning-intro.test.mjs`) | Seen on a phone or emulator |
| Listen to all words, per-word listen, source labels | Pure tests of labels and order; source checks of stop-on-Start | Played on a device |
| Audio cache: one lookup per word, retry after failure, generated audio on disk only | Source checks; `mapLimit` concurrency test (max 3, survives failures) | Run on a device (expo-file-system download, offline behaviour) |
| Recording, Stop, Cancel, Play, Delete, Record again | `recordingStep` tests; source checks that Stop never uploads and leaving deletes the file | Recorded on a device (microphone, permission dialog) |
| No Send and no score without Azure | Source checks; emulator UI test (`.github/scripts/ui_e2e.py`): Record shown, no Send button, no permission prompt before tapping | Nothing more needed |
| Send with Azure, one request id, no double charge | Existing API test (`test_phase6_api.py`, duplicate returns the cached result) | Real Azure scoring: needs credentials |
| Listening and speaking don't change the daily goal | `test_listening_goal_api.py` (runs in CI) | Nothing more needed |

## Credentials still required

- **`AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION`** for pronunciation scoring. Without them,
  recording and playback work, and there is no Send button and no score.
- **The NVIDIA key**, as before, for generated audio. Without it, words with no dictionary
  recording use the device voice.

## Tests

- **Frontend:**
  - `tests/learning-intro.test.mjs` (9 tests) and `tests/library.test.mjs` (8 tests), added to
    `npm test`.
  - Updated, because they pinned the old "no recording without Azure" and auto-send behaviour:
    `phase6.test.mjs`, `phase7.test.mjs` and `speaking.test.mjs` (the slow-playback regex now
    allows the new `untilDone` argument).
- **Backend:** `tests/test_listening_goal_api.py`.
- **Emulator UI test:** the Listen & Repeat check now expects a local Record button and no Send
  button without Azure.
