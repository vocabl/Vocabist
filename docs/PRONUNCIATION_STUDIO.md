# Pronunciation and speaking studio: capability audit

**Verdict: speaking assessment is not implemented.** The infrastructure has no speech recognition and no
pronunciation scoring, so building an exercise would mean inventing scores. Nothing in the app claims to assess
speaking.

## What exists (audited at this commit)

| Capability | Status | Evidence |
|---|---|---|
| Audio playback | yes | `expo-audio`; `frontend/src/utils/audio.ts` |
| Dictionary recordings | yes, US/UK only when the source names the file so | `english_variants.classify_recordings` (Phase 4) |
| Generated speech (TTS) | yes, NVIDIA Magpie, en-US voice by default (`TTS_VOICE`) | `Task.SPEECH_SYNTHESIS` → `magpie-tts` |
| On-device speech | yes, requests en-US / en-GB voice; not guaranteed | `expo-speech` |
| Speech recognition (ASR) | **no** | the gateway has no ASR task or model (`ai/schemas.py`, `ai/router.py`, `ai/registry.py`) |
| Transcription | **no** | same |
| Pronunciation / phoneme assessment | **no** | no provider, no phoneme alignment |
| Audio recording | **no** | `RECORD_AUDIO` is in `blockedPermissions`; expo-audio and expo-image-picker have `microphonePermission: false` (`frontend/app.json`) |
| Audio upload endpoint | **no** | none in `server.py` |

Transcription would not be enough on its own. An ASR transcript says which words were recognised, not whether
sounds, stress or rhythm were right, so it must not be labelled a pronunciation score.

## Accent handling (kept)

- International English is the default; American, British, Canadian and Australian are learner choices.
- Country never sets the accent (`test_preferences.py`).
- Recordings with an unknown accent are returned as `url` and played without a label. A US or UK button appears only
  for recordings the source labels that way (`frontend/tests/learning.test.mjs`).

## What a real implementation needs

1. **Provider.** A pronunciation-assessment capability (phoneme-level scores against a reference text), not plain
   ASR. Examples to evaluate include Azure Speech pronunciation assessment, or NVIDIA Riva ASR combined with a
   separate forced-alignment and scoring step.
   - It must be added as a new gateway task (for example `PRONUNCIATION_ASSESSMENT`) with routing, usage limits and
     usage tracking, like the other tasks. It must not be a second gateway.
2. **App.**
   - Remove `RECORD_AUDIO` from `blockedPermissions` and enable the expo-audio microphone permission.
   - Ask for permission only when the learner taps "Record".
   - Record only while the button is held or active.
3. **Privacy.**
   - Process audio in memory and do not store it.
   - Never log raw audio or transcripts.
   - Document the provider's retention in `docs/PRIVACY_FACTS.md`, and update the privacy policy and the Play Store
     data-safety form (voice recordings are personal data).
   - Provide deletion if anything is ever stored.
4. **Content.** Accent-labelled reference IPA (US and UK) from a licensed dictionary. The bank has 1 word with both
   today (`docs/CONTENT_READINESS.md`).

Until then the app offers listening, labelled recordings and IPA, which already exist, and no speaking score.
