# Games Hub verification evidence (historical recording follow-up)

All evidence produced locally with in-memory repositories; no database, AI provider or
production data. Screenshots come from the real web build of the app against the real FastAPI
routes (`demo_server.py`, in-memory game persistence, fixed demo learner), captured with
`capture_screenshots.js` (Playwright, Chromium). They stand in for a phone: no physical Android
device or emulator was available.

| Screenshot | What it shows |
|---|---|
| `01_games_hub` | Featured game with custom artwork, daily challenge, stats (Completed / Accuracy / Best score / Day streak), difficulty + category filters. |
| `02_memory_cards_face_down` / `03_memory_cards_revealed` | Memory Cards: hidden pairs; flipping reveals the word or its own meaning. |
| `04_match_cards` | Match Cards with real canonical definitions (capital → business money; achieve → succeed after effort). |
| `05_speed_blitz` | Timed meaning MCQ. |
| `06_word_builder` | Letter tiles matching the target exactly. |
| `07_crossword` | Connected validated grid + clue list. |
| `08_gravity_challenge` | Falling options with fair fall-speed floor. |
| `09_rapid_fire` | Rapid rounds; no synonym distractors; no duplicate prompts. |
| `10_guess_image_fallback` | Honestly labelled contextual-clue fallback (no fabricated image). |
| `11_daily_treasure` | Daily discovery with progressive hints. |
| `12_pause_modal` | Pause preserves progress; resume/exit choices. |
