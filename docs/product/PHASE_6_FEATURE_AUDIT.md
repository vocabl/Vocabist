# Phase 6 feature audit: Reading and learning tools

The state of Reading, tap-to-learn, Learn from Text, Capture Words and saving words at commit
`4069a63`, before any Phase 6 change. It is based on reading the code; line references are to
that commit. What was then changed is in `PHASE_6_IMPLEMENTATION_REPORT.md`.

## Architecture

| Part | Frontend | Backend (server.py) | Storage |
|---|---|---|---|
| Article list | `app/read/index.tsx`, query `['articles', level]`, `['articles-recommended']` | `GET /articles?level&topic`, `GET /articles/recommended` (`reading_intelligence.recommend_articles`) | `articles` (migration 021: status, provenance, questions, key_expressions, vocabulary) |
| Reader | `app/read/[id].tsx` | `GET /articles/{id}` (answers stripped), `GET /articles/{id}/words`, `POST /articles/{id}/check` | event `article_completed` in `analytics_events` |
| Tap-to-learn | `src/utils/wordLookup.ts`, sheet in the reader | `GET /lookup` → published word, else `dictionary_lookup` (dictionaryapi.dev) → `ai_define` (AI Gateway, labelled "ai") | none (no cache) |
| Saving | reader sheet, word page, Discover | `POST/DELETE /words/{id}/save`, `GET /saved`; `POST /words/import` → `ensure_word` creates an IMPORTED, PUBLISHED entry | `saved_words(user_id, word_id, created_at)`, unique per user and word; no context columns |
| Learn from Text | `app/import.tsx` | `POST /extract`, `POST /extract-pdf` (pypdf, 8 MB, 20 pages) → `tokenize_vocab` + `classify_words` | nothing until a session starts (`/session?source=list`) |
| Capture Words | `app/visual-capture.tsx` (gated by `/capabilities` `visual_capture_ai`) | `POST /visual-capture/extract` (vision model via the gateway), `POST /visual-capture/import` → `bulk_ingest` as AI_GENERATED / REVIEW | `words` (REVIEW) |
| Review | Smart Review, sessions | FSRS-6 (`fsrs_scheduler.py`, `smart_review.py`) | `user_word_progress` |

**Progress rule (verified).** The only writes to word progress and the only `answer_submitted`
events are in the answer handler (`server.py` around line 1802). Reading, lookups, saving,
extraction and capture never reach it. So they cannot change "words practised today" or any
other daily metric.

## Feature inventory

### Reading

| | Finding |
|---|---|
| Works | 17 articles in the repository (11 seeded at startup, 6 in `content_batches/articles_p7.py` published through the admin route). All A1–C2 levels; 3 comprehension questions each, with answers checked on the server and explanations; vocabulary notes linked to published words; "Picked for you" from level, goals and known words; "Read" mark |
| Partial | Level is the only filter (the API also supports `topic`); no search; the topic is not shown on cards |
| Broken | **No error state:** a failed or 404 article shows the loading skeleton forever; a failed list is blank. Retrying the questions logs another `article_completed`, so Progress counts one article several times. The recommended list is not refreshed after an article is finished |
| Missing | Reading position, continue reading, recently opened, a progress indicator, any completion summary beyond the score |
| Keep | Articles are plain text; the server-side answer check; reading never changing word progress |

### Tap-to-learn

| | Finding |
|---|---|
| Works | Loading, error with retry, not found; late answers ignored; source labels ("From a free online dictionary", "Machine-written definition") |
| Broken | The whole whitespace chunk was the tap target ("word," with punctuation). Apostrophes, hyphens and accents were stripped: "don't" became "dont", "well-known" became "wellknown", "café" became "caf". The lookup matched exact headwords only, so "studies" or "borrowed" missed the entry. The cached result kept "Save word" after the word was saved |
| Missing | The sentence was never sent, so the first dictionary meaning was always shown, whatever the context. Part of speech was returned but not shown. No synonyms, no link to the full lesson, no selected-word highlight, no lookup cache (every tap repeated dictionary or AI calls) |

### Capture (saving words)

| | Finding |
|---|---|
| Works | Saving is idempotent (unique per user and word). Unsaving keeps progress. The Saved tab has loading, error and empty states |
| Partial | Saving a word that is not in the dictionary first creates an entry through `ensure_word`, which had the same apostrophe and hyphen problem and did not reuse a base form |
| Missing | `saved_words` has no columns for the sentence, source or article, so the context of a save is lost |

### Learn from Text

| | Finding |
|---|---|
| Works | Paste or PDF; words split into new, learning and known; deselect; hand-off to a `list` session |
| Broken | **Silent 15-word cap:** the button said "Learn 40" but a session uses 15. PDF errors (too large, no text) were shown as one generic message, with no timeout and no guard against a second upload |
| Partial | Extraction took the first 60 tokens: names included, contractions kept ("don't"), word forms listed separately, no context sentence, exact-headword matching only. No input length limit on either side |
| Keep | Nothing is saved and no progress is created until the session starts |

### Capture Words (photos)

| | Finding |
|---|---|
| Works | Honest unavailable state without AI; dedupe by headword and canonical key; semantic hints never mark duplicates; images not stored |
| Broken | Untyped payloads: `max_words: "lots"` caused a 500; any field reached `bulk_ingest` |
| Partial | Captured words go to the editors' review queue (correct, since they are AI-written), but the app only said "sent to review queue" and offered no learning step |

## Proposed improvements (all implemented unless marked)

1. Error and not-found states for the article list and reader.
2. Tappable words without punctuation; keep apostrophes, hyphens and accents; highlight the tapped word.
3. Send the sentence with a lookup. Choose the stored or dictionary meaning that fits it, and say so. Give the AI fallback the sentence.
4. Map word forms to entries in lookup, saving and extraction.
5. A bounded lookup cache on the server.
6. Lookup sheet: part of speech, synonyms, saved state after saving, a link to the full lesson.
7. Reading position, continue reading and recently opened, kept on the device and labelled so.
8. Topic filter (only topics that have articles), search, topic on cards.
9. One `article_completed` per article.
10. Learn from Text: an explained limit, the word's sentence, names and contractions left out, forms merged, input limits, retry, a PDF timeout and error details.
11. Capture Words: typed payloads; explain review; learn the words that already exist.
12. The sentences a word was saved from, shown on the word page (device).
13. *Not implemented:* server-side storage of save context. It needs a new table; see the implementation report.
