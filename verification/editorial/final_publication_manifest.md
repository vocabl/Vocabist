# Final Publication Manifest — 30 Approved Listen & Repeat Drills

- **Status:** `PENDING OWNER APPROVAL` (no production writes executed)
- **Production project fingerprint prefix:** `37c18288` (`37c182885dcecd46c8369e28562a6d4eb99b7e247a03ba376717e16af631065d`)
- **Verified backup:** run `53162455446` (`vocabist-full-db-backup-53162455446`)
- **Live read-only verification:** dry run `53164663014` (`dry_run_ok`), audit `53164666344` (`audit_ok`)
- **Total candidates:** **30** (all 30 match source `listen_repeat.jsonl`, imported dataset `15fbc34`, and pass `drill_readiness` with `reviewed=True`)
- **Excluded exceptions:** `lr-bit-beat`, `lr-bet-bat`, `lr-ship-sheap`
- **Audio policy:** `audio_available: false`, `audio_url: null`, `CONTENT_AUDIO_TTS = False`
- **Operation upon approval:** `POST /api/admin/content/drills/{id}/publish` with `{"reviewed": true}` via `backend/tools/editorial_drills_publish.py`

| # | ID | Headword / Pair | Level | Focus | Verdict | Pre-Status | Match | Validator (`reviewed=true`) | Audio |
|---:|---|---|---|---|---|---|---|---|---|
| 1 | `lr-think` | think | A1 | `consonant` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 2 | `lr-cat` | cat | A1 | `vowel` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 3 | `lr-hello-how-are-you` | Hello, how are you? | A1 | `sentence` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 4 | `lr-pen-pan` | pen / pan (pen / pan) | A1 | `minimal_pair` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 5 | `lr-bad-bed` | bad / bed (bad / bed) | A1 | `minimal_pair` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 6 | `lr-colonel` | colonel | A2 | `word` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 7 | `lr-sit` | sit | A2 | `vowel` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 8 | `lr-i-would-like-a-coffee` | I would like a coffee. | A2 | `sentence` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 9 | `lr-computer` | computer | A2 | `word_stress` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 10 | `lr-are-you-ready` | Are you ready? | A2 | `intonation` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 11 | `lr-turn-off-the-lights` | Turn off the lights. | A2 | `linking` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 12 | `lr-im-gonna-call-you-later` | I'm gonna call you later. | A2 | `reduced_form` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 13 | `lr-i-want-a-cup-of-coffee` | I want a cup of coffee. | A2 | `sentence_stress` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 14 | `lr-clothes` | clothes | B1 | `consonant` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 15 | `lr-i-really-enjoyed-the-film-but-i-thought-it-was-a-b` | I really enjoyed the film, but I thought it was a bit too long. | B1 | `long_sentence` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 16 | `lr-i-need-to-go-home` | I need to go home. | B1 | `sentence` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 17 | `lr-what-do-you-want-to-do-tonight` | What do you want to do tonight? | B1 | `connected_speech` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 18 | `lr-photograph` | photograph | B1 | `word_stress` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 19 | `lr-i-didnt-say-she-stole-the-money` | I didn't say she stole the money. | B1 | `sentence_stress` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 20 | `lr-im-gonna-pick-up-some-groceries-after-work` | I'm gonna pick up some groceries after work. | B1 | `reduced_form` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 21 | `lr-measure` | measure | B2 | `consonant` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 22 | `lr-id-love-to-help-you-move-house-this-weekend-but-i` | I'd love to help you move house this weekend, but I already promised my brother I'd visit him. | B2 | `long_sentence` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 23 | `lr-we-need-to-finish-the-report-by-friday` | We need to finish the report by Friday. | B2 | `sentence_stress` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 24 | `lr-id-love-to-help-but-i-have-a-meeting` | I'd love to help, but I have a meeting. | B2 | `intonation` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 25 | `lr-turn-it-off-before-you-leave` | Turn it off before you leave. | B2 | `linking` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 26 | `lr-specific` | specific | B2 | `word` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 27 | `lr-i-was-going-to-call-you-earlier-but-my-phone-batte` | I was going to call you earlier, but my phone battery died and I completely forgot until now. | C1 | `long_sentence` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 28 | `lr-i-completely-agree-with-your-point` | I completely agree with your point. | C1 | `intonation` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 29 | `lr-colleague` | colleague | C1 | `word` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
| 30 | `lr-the-committee-will-announce-the-final-decision-tom` | The committee will announce the final decision tomorrow afternoon. | C1 | `sentence_stress` | `approved_for_publication` | `REVIEW` | EXACT | PASS (0 blocking) | `not_generated` / `null` |
