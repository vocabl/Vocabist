# Speech and audio for listening exercises and Listen and Repeat drills

## What exists

No audio file exists for any Track B record. No record stores an audio URL, and none claims a
recording: every dataset record says `"audio": {"status": "not_generated"}`.

The app produces audio in one of two ways:

| Source | When | Voice |
|---|---|---|
| Generated speech (NVIDIA Magpie TTS Multilingual over NVCF gRPC) | Only when the API has `CONTENT_AUDIO_TTS=on`. Generated on demand for one clip at a time, then cached by text hash in `tts_cache`. | `TTS_VOICE`, default `Magpie-Multilingual.EN-US.Sofia`. `EN-US.Ray` has also been verified. |
| The phone's own speech engine (`expo-speech`) | Generated audio is off, refused (rate limit or provider error) or fails to play. | The device's en-US or en-GB voice, following the learner's accent setting. |

### Routes

All routes serve published records only, and every clip is addressed by index. The client can
never send free text to be spoken.

| Route | What it plays |
|---|---|
| `GET /api/listening/{id}/audio?turn=N&chunk=M` | One transcript turn. A turn longer than 300 characters is split at sentence ends into whole clips; the response says how many (`chunks`). 95 of the 3,255 turns are that long, and the longest needs 7 clips. |
| `GET /api/drills/{id}/audio?part=N` | One drill part: the target, a contrasting word, or an example. All 1,647 parts fit in one clip; the longest is 112 characters. |

The limits are 60 clips an hour per free user and 240 per pro user. With generated audio off, the
routes answer 503 and the app switches to device speech for the rest of the session.

### Learner screens

- **Listening:** plays all turns in order or replays one turn, at normal or slower speed.
- **Drills:** plays each part at normal or slower speed.
- Both screens say plainly which source is playing. Generated audio is described as "generated
  speech (a US English voice)". No screen claims a British, Indian or other accent.

## Accents

NVIDIA's voice naming guide lists Magpie Multilingual locales such as EN-US, ES-US, FR-FR, DE-DE,
HI-IN and others. It lists no EN-GB English locale
([NVIDIA Speech NIM: Voices](https://docs.nvidia.com/nim/speech/latest/tts/voices.html)). The same
page notes that a voice from one locale can read English text with that locale's accent. That is
accented speech, not a verified regional English voice.

Rules for the app:
- Only EN-US voices are verified. Nothing may be labelled British English, Indian English or any
  other accent until a person has listened to the voice and approved it.
- The audio benchmark (`backend/tools/audio_benchmark.py`, workflow `audio-benchmark.yml`) asks
  the endpoint which voices it serves. It also tries EN-GB and EN-IN voice names and records
  whether the service accepts them. It records "accepted" only; `accent_verified` is always false.
- The device fallback can use an en-GB system voice when the learner prefers UK. That voice comes
  from the phone, and its quality varies by device.

## Pronunciation details

- **IPA:** shown as `/…/ (guide, not checked by a phonetician)`. 274 drills have an IPA guide
  written by the author. 23 use UK-only symbols and 1 uses a US-only symbol. All use IPA characters
  only (see `docs/CONTENT_QA_TRACK_B.md`).
- **Syllable counts:** never guessed. No record has one, so none is shown.
- **Feedback on a recording:** available only where the server reports a configured speech
  assessment provider (`/api/speaking/status`). A drill part is assessed against the server's own
  stored text (`kind: "drill"`). Recording is local, and audio is sent only when the learner taps
  Send.

## Cost and volume

NVIDIA publishes no per-request or per-character price for the hosted Magpie endpoint used here.
Usage is recorded by the AI gateway with estimated tokens (characters / 4) and counts against the
NVIDIA account. No currency cost is calculated.

Volume if every clip were generated once:

| Content | Clips | Characters |
|---|---|---|
| Listening turns (after splitting) | 3,399 | 332,430 |
| Drill parts | 1,647 | 42,485 |

Clips are generated only when a learner plays them, and each is cached, so real volume follows use.

## Benchmark result (run 49378008341, 14 Dec 2026, 30 calls)

The sample was 21 clips with `EN-US.Sofia`: one per drill focus and one per listening genre.

- **Success:** all 21 clips succeeded.
- **Latency:** median 265 ms, p95 515 ms, maximum 642 ms. The real-time factor was 0.092, so
  generation takes about a tenth of the audio's length.
- **Audio size:** about 0.062 s of audio per character and 44,113 bytes per second (22.05 kHz
  mono WAV).
- **Projection for all 5,046 clips (374,915 characters):** about 6.4 hours of audio and about
  1.0 GB of WAV in `tts_cache`. Generating them one at a time would take about 0.4 hours. This is
  an estimate from the sample.
- **Voice probes:**
  - accepted: EN-US Ray, Aria, Jason, Leo and Mia;
  - refused (`bad_request`): `EN-GB.Sofia`, `EN-GB.Ray` and `EN-IN.Sofia`.
- **Voices the endpoint reports:** English voices are EN-US only. HI-IN voices exist, but they are
  Hindi-locale voices. None is verified as Indian English, and none is offered.
- **Clips for listening:** the WAV clips are in the run's artifact `audio-benchmark` (kept 14
  days). A person should listen to them before generated audio is switched on.

## Storage risk before switching audio on

`tts_cache` stores each clip as WAV bytes inside the production PostgreSQL database
(`db/supabase_repo.insert_tts_cache`). A Supabase Free project has a 500 MB database
([Supabase: database-only cost](https://supabase.com/kb/faqs/platform/database-only-cost)). A
project over its size limit can go into read-only mode
([Supabase: database size](https://supabase.com/docs/guides/platform/database-size)).

At 44 KB per second of audio:
- the whole Track B content (about 1.0 GB) cannot fit;
- each 100 MB of cache is about 38 minutes of audio.

Before setting `CONTENT_AUDIO_TTS=on`, the owner should decide on one of these:
- **Keep it off.** Device speech works with no storage at all.
- **Turn it on and watch `tts_cache` size.** Turn it off again well before the limit.
- **Change the format or location first.** Store compressed audio, or keep it outside the
  database (for example object storage). This is a code change that has not been built.

Bulk pre-generation is not built and must not be started without the owner's approval.
