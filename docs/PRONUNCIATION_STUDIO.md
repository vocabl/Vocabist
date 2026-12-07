# Speaking and pronunciation studio

Phase 5 found no speech recognition or pronunciation scoring. Phase 6 adds a real pronunciation-assessment
integration. It is **off until you configure a provider key**; without one, the app offers listen-and-repeat only
and never uses the microphone.

## Provider research (December 2026, official sources)

| Option | Speech to text | Pronunciation scoring | Fit |
|---|---|---|---|
| **Azure AI Speech, pronunciation assessment** | yes | yes: accuracy, fluency, completeness and an overall score, per word with error types (mispronunciation, omission, insertion) | **chosen** |
| Google Cloud Speech-to-Text | yes | no: it returns transcription confidence, which is not a pronunciation score | not suitable alone |
| NVIDIA Riva / Parakeet ASR (build.nvidia.com) | yes (gRPC; NIM self-hosting) | no scoring | would need custom alignment and scoring; not built |
| Open-source ASR (for example Whisper) | yes | no | same as above; extra hosting |

Sources used:
- Microsoft Learn, ["Use pronunciation assessment"](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/how-to-pronunciation-assessment).
- Microsoft Learn, ["Speech to text REST API for short audio"](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-speech-to-text-short):
  pronunciation assessment audio must be 30 seconds or less.
- Microsoft Learn, ["Data, privacy, and security for Speech to text"](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/speech-service/speech-to-text/data-privacy-security).
- Google Cloud, ["Enable word-level confidence"](https://docs.cloud.google.com/speech-to-text/docs/v1/word-confidence).
- NVIDIA, [Parakeet ASR models](https://build.nvidia.com/nvidia/parakeet-tdt-0_6b/api).

Content was rephrased for compliance with licensing restrictions.

**Cost.** Microsoft states that pronunciation assessment is billed like standard real-time speech to text. Q&A answers
on Microsoft Learn quote **about $1 per audio hour** at standard pricing (November 2025). Check the
[Azure Speech pricing page](https://azure.microsoft.com/pricing/details/speech/) for your region and tier before
enabling. One attempt is at most 30 seconds. The server limits each learner to 20 assessed recordings per hour
(100 on Pro), so the worst case per free learner is 10 audio minutes per hour.

## Architecture

- `backend/ai/speech_assessment.py` is a specialised speech service next to the AI Gateway. It is not a second
  gateway: chat, translation, embeddings and TTS still go through the gateway's NVIDIA routes.
- Calls are recorded in the existing AI usage log (`ai/usage.py`, task `pronunciation_assessment`), without audio
  or text.
- The provider is Azure short-audio REST with the `Pronunciation-Assessment` header. Settings: reference text, 0-100
  scores, word granularity, miscue detection.
- **Audio handling.**
  - iOS records 16 kHz mono WAV, which is passed through.
  - Android can only record AAC, so the API converts it to 16 kHz mono WAV with `ffmpeg`, through pipes in memory.
    `ffmpeg` was added to `backend/Dockerfile`.
  - Recordings over 30 s or 1.5 MB are refused.
- **Failures.**
  - Timeout (15 s): reported to the learner and not retried, so a slow request is never charged twice.
  - A 429/503 refusal before processing is retried once.
  - "No speech" and other provider errors are reported in plain language.
  - Normal learning never depends on the provider.
- **Retries and duplicate charges.** The app sends a `request_id` and keeps it for an offline retry. The server
  returns the stored result for the same id for 10 minutes, without a second provider call.
- **References.** A recording is compared only with:
  - a published word;
  - that word's own example sentence;
  - the learner's own written reply to a published scenario task.

  So the endpoint cannot be used as a general transcription service.
- **Credentials.** `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION` are backend environment variables only. Nothing goes
  into the app.

## API

| Endpoint | Purpose |
|---|---|
| `GET /api/speaking/status` | `available`, the metrics offered, max seconds, and the assessment language for the learner's English variant |
| `POST /api/speaking/assess` | `{kind: word, sentence or reply, word_id or scenario_id + task + text, audio: data:audio/...;base64, request_id}` |

The response contains only what the provider returned: `scores` (a subset of pronunciation, accuracy, fluency and
completeness), `words` with issues, and `recognized_text`. It also includes a note that the scores describe
pronunciation against this text, not how native the learner sounds.

## Accents

- International English (the default) has no assessment model of its own, so US English (`en-US`) is used and the
  app says so.
- American, British, Canadian and Australian English use `en-US`, `en-GB`, `en-CA` and `en-AU`, from the learner's
  English-variant preference. Country never decides.
- Recordings of unknown accent remain unlabelled (Phase 4, unchanged).
- Confirm in the Azure portal that your region offers pronunciation assessment for each of these locales.

## App (`app/speaking/index.tsx`)

- Exercises:
  - **Listen and repeat:** a labelled recording, generated voice or device voice.
  - **Say the word.**
  - **Read a sentence aloud:** the word's example.
  - **Say your conversation reply:** from a scenario reply task.
- **Microphone permission** is requested only when the learner taps Record. If it is denied, the screen explains
  why and offers "Open settings"; listening still works.
- **Recording** stops at 30 s, or when the learner taps Stop or Cancel. Cancel discards the file.
- **After upload** the file is deleted from the phone (`expo-file-system`, already installed through `expo`, now
  declared directly).
- **Feedback** shows only the returned metrics, as "n / 100" with a plain explanation, the words with issues, and
  "We heard: …". There are no "native-like" claims.
- **Permissions:** `RECORD_AUDIO` is no longer blocked. The expo-audio permission text explains what is recorded
  and why.

## Privacy

- Audio is never stored or logged on the server, and neither is the recognised text.
- The `speaking_attempt` event keeps only the kind, word or scenario id, language and scores.
- Microsoft states that real-time speech to text and pronunciation assessment requests are processed in memory and
  not stored.
- The in-app privacy policy (`app/legal/privacy.tsx`) and `docs/PRIVACY_FACTS.md` were updated.
- **Play Store data safety:** before releasing with a key configured, declare "Audio: voice or sound recordings,
  collected, not stored, processed by a service provider".

## Tests

- `tests/test_speech_assessment.py`, with a mocked provider:
  - request shape;
  - only returned metrics, nothing invented;
  - no speech, timeout without retry, a single retry on 429, and errors;
  - audio formats and size limits;
  - the language comes from the variant, never the country;
  - usage rows contain no audio.
- `tests/test_phase6_api.py`:
  - unavailable by default;
  - published references only;
  - a retried `request_id` is not charged twice;
  - invalid audio returns 415;
  - the rate limit returns 429;
  - events contain no transcript.
- `frontend/tests/phase6.test.mjs`:
  - permission only on Record;
  - the file is deleted after upload;
  - Cancel and the unavailable state;
  - only returned metrics are shown;
  - the permission text.

**Not tested:** a real Azure call (no key in CI) and recording on a physical device. The emulator smoke test does
not record audio.
