# Phase 7 implementation report: Speaking and Listening

Commits `2bc033d` (speech, listening, speaking screen, server) and `7ddd065` (accent labels),
on `main`. The audit these changes answer is `PHASE_7_SPEECH_AUDIT.md` (findings F-111 to
F-126). No provider was added, no database migration was needed and no credentials were used.

**Pronunciation scoring is not verified.** Azure credentials are not configured in CI or in
this environment, so every assessment path was tested with the provider mocked. Nothing in
this phase claims or shows a score that a real provider did not return.

## What changed

### Slow playback and replay (F-111)

- `playAudioUrl(url, rate)` sets the rate on every play with `setPlaybackRate(rate, 'high')`
  (pitch-corrected, so a slowed voice is not deepened). The player is shared, so the rate is
  set every time and a slow play never carries over. The rate is applied again once playback
  starts, because some players drop a rate set before the file loads.
- Rates live in `src/utils/speaking.ts`: device speech 0.92 normal, 0.6 slow; files 1.0
  normal, 0.7 slow.
- Word page: a **Slow** button next to Listen / US / UK (`pron-slow`).
- Listening questions: **Play it slower** appears after the first play (`listen-slow`).
- Speaking screen: **Slower** next to Listen first, and in Listen & Repeat.

### Pronunciation and UK/US (F-119, F-120, F-124)

- After a pronunciation plays, the line under the button says what really played:
  "US recording", "UK recording", "Recorded pronunciation (accent not stated)", "Generated voice
  (American English)" or "Your device's voice", with ", slowed down" when slow. Before, it said
  "Recorded pronunciation" even when a UK request fell back to a US recording.
- Example sentences: the device-voice fallback follows the learner's accent (it was always US).
- The speaking screen plays the same sentence it shows: `sentenceIndex` maps the easy example
  to its index in the stored example list used by `/words/{id}/example-audio`.
- IPA is unchanged from Phase 5: labelled US or UK only from stored fields or accent-specific
  symbols, never generated.

### Speaking Studio (F-112 to F-118, F-121, F-122)

- **One recording at a time.** A ref is set synchronously on Record, so a double tap cannot
  start two recorders. Stop is idempotent, so Stop and the 30-second limit cannot both send.
  The word/sentence chips do nothing while recording or checking.
- **Leaving the app while recording** stops and deletes the recording; nothing is sent, and
  the screen says "Recording stopped because you left the app. Nothing was sent."
- **Permission denied**: "Open settings" and "Try again". On return to the app the
  permission is re-read (`getRecordingPermissionsAsync`); if it was granted, Record works
  without leaving the screen. The permission is still requested only from Record.
- **Retry** with the same recording and request id after offline, 502, 503 or 504
  (`canRetrySend`). The server returns a stored result for a repeated request id, so a retry
  is never charged twice. Limits (429), bad audio (415) and too long (413) are not retried.
- **Play my recording** after a check, plus **Compare with the model**. The file stays on the
  phone until the learner records again, cancels, chooses another word or sentence, or leaves
  the screen; then it is deleted.
- **Flagged words** show the provider's accuracy for that word when it gave one, and a
  **Hear it** button (device voice, slowed). Words with no issue are not listed.
- **Word picker** asks for words at the learner's CEFR level (`/words?limit=12&cefr=B1`),
  falling back to all levels when none are at that level; saved words still come first.
- **Android recordings**: `/speaking/status` now reports `accepts_compressed` (ffmpeg present).
  On Android, Record is offered only when it is true; an older server without the field is
  trusted. iOS records WAV and is not affected.
- Privacy copy on the screen: recording starts only on Record, stops after 30 seconds, is
  checked by the speech service and not stored by Vocabist, stays on the phone only until the
  next recording or leaving the screen, and does not change progress or the daily goal.

### Listening comprehension (F-123)

New question type `listening_sentence` ("Listen to a sentence"):

- The learner hears one of the word's **stored** example sentences (generated voice when
  configured, otherwise the device voice in their accent) and chooses the word they heard.
- The sentence must contain the headword in its exact form and have at most 25 words.
- Every wrong option is absent from the sentence, including simple inflections
  (`word_forms`), so exactly one option can be heard. Each wrong option's note says "This word
  was not in the sentence."
- The feedback after answering shows the sentence with the word highlighted, and the meaning.
- Before answering, the payload contains the sentence for audio, like every listening
  question already contained the headword; the app does not display it.
- In a Listening session, words not yet recalled alternate between the single-word question
  and the sentence question; recalled words still get listen-and-spell. A word without a usable
  sentence gets the single-word question. Without sound on the device no listening question
  is built.
- It counts as a recognition answer and as a listening answer (`smart_review`,
  `progress_insights`, `practice_recommendations`), exactly like `listening_choice`.

### Server (F-117, F-118, F-125)

- A provider failure (timeout, outage, other error) gives the learner's hourly attempt back.
  "No speech" is not given back, because the service did check that recording.
- ffmpeg conversion runs in a worker thread (`asyncio.to_thread`), not on the event loop.
- `/speaking/status` adds `accepts_compressed`.

## Daily goal and progress

Unchanged and locked (`97f6c62`). Speaking never writes progress, answers or session events;
the API test checks that a speaking attempt creates only one `speaking_attempt` event and no
progress. Listening questions are ordinary practice answers, as before this phase; the new
sentence question replaces some single-word listening questions and does not add answers.

## Database and API changes

- Database: none.
- API: `GET /speaking/status` adds `accepts_compressed: boolean`. Practice questions may have
  `mode: "listening_sentence"` with `audio_kind: "sentence"`, `sentence` and `example_index`.
  Older apps ignore the new fields; an older app receiving a `listening_sentence` question shows
  it as an audio question with four options and plays the word, so it remains answerable.

## Tests (actual results)

| Suite | Result | What it covers |
|---|---|---|
| Frontend `npm test` (Node) | 314 / 314 pass (Frontend checks run on `7ddd065`, with TypeScript and ESLint) | `tests/speaking.test.mjs` (10 new): rates, retry rules, flagged words, Android `canRecord`, sentence index, picker path, accent labels; source checks for the guards, background handling, permission retry, own playback, slow buttons, sentence prompts |
| Backend `pytest` (CI) | 951 passed on `2bc033d` (939 before) | `tests/test_listening_sentence.py` (6, pure): stored sentence, one hearable answer, inflected distractors excluded, easy-example index, no question without a short sentence, audio and skill classification. `tests/test_speaking_api.py` (6, in process): see below |
| Android emulator smoke and APK | see the roadmap status for the final run | "Choose a word" picker, listen-and-repeat without Azure (no Record button, "no score is shown") |

**Mock-tested (provider replaced, no real speech service):**

- `test_speaking_api.py`: 503 and no provider call without credentials; a successful (mocked)
  assessment logs one event without audio or text and changes no progress; a duplicate request
  id reaches the provider once; timeouts give the attempt back and "no speech" does not; 409
  without a stored sentence, with no attempt used; `accepts_compressed` follows ffmpeg.
- `test_speech_assessment.py` (from Phase 6): Azure request and response handling through an
  HTTP mock.

**Not tested automatically:** real audio output (speed, pitch correction, accent of the device
voice), real recording, the background stop, and the permission flow on a phone. The emulator
has no Azure key, so it never shows Record.

## Remaining limitations

- Real pronunciation scoring needs Azure credentials (F-51) and has never run against Azure.
- Generated audio is US English only; British learners get UK dictionary recordings where they
  exist, otherwise the device voice in `en-GB` (if the phone has that voice).
- Slow device speech depends on the phone's speech engine; slowed files depend on the player's
  pitch correction. Both need a phone check (F-90).
- The speaking rate limit and duplicate cache are per server process (F-126).
- No speech recognition or free speaking practice: that would need an ASR provider and a
  separate design, and is not offered.
- `speaking_attempt` events have no retention limit beyond account deletion; the owner should
  decide one.

## Owner actions

1. Configure `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION` on the server, then test on an
   iPhone and an Android phone: Record, the scores, Play my recording, Hear it, leaving the
   app while recording.
2. Confirm ffmpeg in the running server image (`/speaking/status` → `accepts_compressed: true`).
3. Decide the retention period for `speaking_attempt` events.
4. Optional: a British generated voice, if Magpie offers one on the account.
