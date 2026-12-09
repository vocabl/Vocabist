# Phase 7 speech audit: Speaking and Listening

The state of pronunciation audio, Speaking Studio (Listen & Repeat), listening practice,
recording, permissions and speech providers at commit `38a9e09`, before any Phase 7 change.
It is based on reading the code and on CI runs without provider credentials; line references
are to that commit. What was then changed is in `PHASE_7_IMPLEMENTATION_REPORT.md`.

Two different technologies are involved and are kept apart in this document:

- **Speech recognition (ASR)** turns speech into text. Vocabist has **no** ASR feature or
  provider of its own.
- **Pronunciation assessment** compares a recording with a known reference text and scores
  accuracy, fluency and completeness. Vocabist uses Azure AI Speech for this. Azure returns
  the text it recognised as a by-product; the app shows it as "We heard", but this is not a
  general transcription feature.

## Capability status

Status labels: **Working** (verified in CI or on the emulator), **Configured but unverified**
(code exists, needs credentials that CI does not have), **Unavailable** (not built),
**Broken** (built but wrong).

| Capability | Status | Evidence |
|---|---|---|
| Dictionary recordings (US / UK / unknown accent) from dictionaryapi.dev, dead links dropped | Working in code, not checked automatically | `GET /words/{id}/audio` (`server.py:2815`), `audio_url_ok`; no CI or emulator check plays audio |
| Generated pronunciation and example-sentence audio (NVIDIA Magpie TTS, `Magpie-Multilingual.EN-US.Sofia`, US English only) | Configured but unverified | `make_tts` (`server.py:2728`) needs `NVIDIA_API_KEY` and `nvidia-riva-client`; CI has neither; cached in `tts_cache` |
| On-device speech (iOS AVSpeechSynthesizer, Android TextToSpeech) with the learner's US/UK accent | Working in code, not checked automatically; voice and accent depend on the voices installed on the phone | `speakOnDevice` (`audio.ts`) |
| Slow playback | Unavailable | device rate fixed at `0.92` (`audio.ts:98`); files always at 1.0 |
| Replay | Working | every Listen button can be pressed again |
| Example sentence audio | Working (device voice); generated voice configured but unverified | `GET /words/{id}/example-audio` (`server.py:2762`) |
| Pronunciation assessment (Azure) | Configured but unverified | `ai/speech_assessment.py`; needs `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION`; tested only with a mocked HTTP transport (`tests/test_speech_assessment.py`) |
| Android recordings (AAC) for assessment | Configured but unverified | converted with ffmpeg (`speech_assessment.py` `prepare_audio`); the Docker image installs ffmpeg; without it every Android recording fails as "bad audio" and the app could not know in advance |
| Speech recognition / free dictation | Unavailable | no provider; not offered anywhere |
| Listen & Repeat without Azure | Working | emulator check "listen-and-repeat without Azure (nothing recorded, no score)" (`ui_e2e.py:551-562`) |
| Listening practice: hear a word, choose it | Working | `listening_choice` (`practice_engine.py:318`); `test_practice_flow.py` |
| Listening practice: hear a word, spell it | Working | `listening_spelling` (`practice_engine.py:331`) |
| Listening comprehension of sentences | Unavailable | listening questions were single words only |
| Spoken replies in scenarios | Configured but unverified | `kind: "reply"` in `/speaking/assess`, Azure only |

## Findings

| ID | Finding | Class | Sev | Evidence |
|---|---|---|---|---|
| F-111 | No slow playback anywhere: device speech at a fixed 0.92 and files at normal speed | UX | M | `audio.ts:98`, `ListenPrompt.tsx`, `PronunciationControls.tsx` |
| F-112 | Record could be tapped again while the permission dialog or the start was in progress (two recorders), and Stop plus the 30-second timer could both finish the same recording | D | M | `speaking/index.tsx:118-150` (no guard), timer calls `finish()` |
| F-113 | Leaving the app while recording kept the microphone running in the background and sent whatever had been recorded on return | D | M | no `AppState` handling in `speaking/index.tsx` |
| F-114 | After denying the microphone the only way out was Settings; on return the screen still said "denied" | UX | L | `speaking/index.tsx` `state === 'denied'` |
| F-115 | A recording could be sent again only when offline; after a timeout (504) or provider error (502/503) it was deleted and the learner had to record again | UX | L | `speaking/index.tsx:111-113` |
| F-116 | The learner could not hear their own recording: it was deleted as soon as it was read | UX | M | `speaking/index.tsx:156` |
| F-117 | A provider timeout or outage still used up one of the learner's hourly speaking attempts (20 free, 100 Pro) | D | L | `server.py:3682`: the hit is counted before the provider call and never given back |
| F-118 | On Android the app offered Record even when the server could not convert AAC (no ffmpeg); every attempt then failed as "could not be read" | D | M | `canRecord` only checked `available`; `/speaking/status` did not report ffmpeg |
| F-119 | The sentence shown on the speaking screen (easy example first) and the generated audio (index 0, the main example) could be different sentences | D | M | `speaking/index.tsx` `playExampleSentence(w.id, sentence)` with the default index 0; `word_lesson.word_examples` order is example, easy example |
| F-120 | The example-sentence device-voice fallback always used US English, even for learners who chose British | D | L | `audio.ts:191` `speakOnDevice(sentence)` |
| F-121 | Feedback listed flagged words without the provider's accuracy for that word and without a way to hear the word again | UX | L | `wordIssues` only |
| F-122 | The speaking word picker ignored the learner's level (`/words?limit=12`) | UX | L | `speaking/index.tsx:64` |
| F-123 | Listening practice used single words only; no sentence-level listening | P | M | `server.py:1325-1328` |
| F-124 | After a pronunciation played, the label read "Recorded pronunciation" even when the learner asked for UK and only a US recording existed | UX | L | `PronunciationControls.tsx` `SOURCE_LABEL`; `pickRecording` falls back to the other accent |
| F-125 | ffmpeg conversion ran on the event loop (up to 20 s), blocking other requests on that worker | D | L | `server.py:3679` `spa.prepare_audio` called directly in the async handler |
| F-126 | Speaking rate limits and the duplicate-request cache are per process (`_speak_hits`, `_speak_results`); with several workers the limit is per worker | P | L | `server.py:3585-3588` |

## What was already right (kept)

- **No fake scoring.** Without Azure, `/speaking/status` says `available: false`, the screen is
  titled "Listen & Repeat", no microphone permission is ever requested and no score is shown
  (F-50). `/speaking/assess` returns 503.
- **Only measured metrics.** `metricRows` shows only the scores Azure returned; nothing is
  filled in or rescaled; the summary never says "native-like".
- **Reference text from published content only** (a published word, its own stored example,
  or the learner's own reply to a published scenario), so the endpoint is not a free
  transcription service.
- **No double charge.** A retried `request_id` returns the stored result for 10 minutes.
- **Recording privacy.** Audio is processed in memory, never written to disk on the server,
  never logged. The recognised text is returned and not stored. The event
  `speaking_attempt` stores kind, word or scenario id, language and the scores only.
- **Speaking never changes progress.** The only progress writes are in the answer handler;
  `/speaking/assess` never reaches it, so speaking cannot change the daily goal (words
  practised, new words learned, reviews completed).
- **IPA is never invented.** `ipaLine` labels IPA as US or UK only when the stored field says
  so or the symbols are accent-specific; otherwise it is shown without a label.
- **US/UK recordings** are labelled only when the dictionary labels them; an unknown-accent
  recording is never shown as US or UK.

## UK / US handling

| Layer | Behaviour |
|---|---|
| IPA | `phonetic_us` / `phonetic_uk` when stored; a single `phonetic` is labelled only by accent-specific symbols (Phase 5) |
| Recordings | preferred accent, then the other labelled accent, then an unknown-accent recording |
| Generated audio | US English only (one NVIDIA voice); British generated audio would need a second voice |
| Device voice | `en-GB` or `en-US` from the learner's accent (Settings, or the English variant chosen in onboarding) |
| Assessment | British → `en-GB`, American → `en-US`, Canadian → `en-CA`, Australian → `en-AU`; International English uses `en-US` and the screen says so |

## Privacy and retention (as found)

| Data | Where | Kept |
|---|---|---|
| Recording file | the phone's cache | deleted right after it was read (before sending) |
| Recording bytes | server memory during the request; sent to Azure | not stored by Vocabist; Azure's own processing terms apply |
| Recognised text | response to the app | not stored |
| `speaking_attempt` event | `analytics_events` | no retention limit in code; deleted with the account (`ON DELETE CASCADE`, migration 006) |
| Usage row | `ai_usage` | task, provider, success, latency, user id; no audio or text |
