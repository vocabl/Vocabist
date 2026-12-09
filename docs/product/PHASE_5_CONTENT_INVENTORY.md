# Phase 5 content inventory

What vocabulary content Vocabist has, where it lives and how it reaches learners. It is
based on the repository at commit `c660ceb` (9 December 2026) and the read-only tools listed
below.

**Scope:**
- **Repository content: inspected completely.** All 523 entries were read by a person (the
  assistant) and checked by the audit.
- **Production content (Supabase): not inspected.** This sandbox cannot reach the database,
  and no production data was copied.

The owner can count production content read-only with
`python backend/tools/content_inventory.py --database`. Production counts may differ:
production was migrated from MongoDB, and imports or edits may have added or changed words.

## Architecture

| Layer | Where | Notes |
|---|---|---|
| Word records | table `words` (migrations 002, 021, 023) | One row per entry: `id` (stable, slug-like) and `canonical_key` (normalised headword, unique). Fields below |
| Relations | `synonyms`, `antonyms`, `related`, `confusing_words`, `word_family` (text arrays) and `relations` (JSONB, `{ref, headword}` resolved to canonical ids by `graph_service.py`) | Targets that are not entries are kept as text and shown without a link |
| Senses | `meanings` (JSONB list of `{part_of_speech, definition, example}`) | First sense = the main definition |
| Pronunciation | `phonetic`, `phonetic_us`, `phonetic_uk` (IPA text), `pronunciation` (JSONB), `audio` (JSONB: `us_url`, `uk_url`, `url`, `tts_url`) | See "Pronunciation and audio" |
| Topics | table `topics` (6 slugs: everyday, academic, business, science, emotions, society) | `words.topic` references `topics.slug` |
| Exams | table `exams` (IELTS, TOEFL, GRE, SAT, GMAT, CEFR); membership = `words.exam_relevance` contains the slug | An exam list counts PUBLISHED words only (`count_words_by_exam`) |
| Expressions | rows in `words` with `entry_type` `phrasal_verb` / `idiom` / `expression` (migration 023) plus authored `practice_items` | Same lifecycle and progress as words |
| Comparisons, scenarios, articles | tables `word_comparisons`, `scenarios`, `articles` | Not vocabulary entries; outside this audit except where they link to words |
| Lifecycle | `status` DRAFT / REVIEW / PUBLISHED / ARCHIVED, `provenance` CURATED / AI_GENERATED / …, `human_reviewed` | The publish gate (`content_quality.publish_readiness`) blocks AI-generated entries until a person reviews them (`AI_NOT_REVIEWED`) |
| Editorial pre-review | table `content_prereviews` (migration 024) | Optional AI pre-review, stored apart from the content; never publishes or edits |
| Edit history | table `content_audit_log` | Admin edits are recorded |
| Learner data linked to words | `user_word_progress`, `saved_words`, `learning_sessions`, `learning_paths`, `analytics_events` | Keyed by word `id`; this phase never changes ids |

API endpoints that serve content:
- `GET /api/words`, `GET /api/words/{id}` (word, graph, exams, regional notes);
- `/api/search/hybrid`;
- `/api/topics`, `/api/exams`, `/api/exams/{slug}`;
- `/api/discover/overview`;
- `/api/words/{id}/connections`;
- the practice endpoints (questions built by `practice_engine.py`);
- the admin content and pre-review routes.

## Sources in the repository

| Source | Entries | Status when imported | Provenance | Levels |
|---|---|---|---|---|
| `backend/seed_data.py` `WORDS` | 20 | PUBLISHED (seeded only into an empty database) | CURATED | B1 2, B2 10, C1 8 |
| `backend/word_bank.json` | 210 | REVIEW (only with `SEED_WORD_BANK=1`, only new ids) | AI_GENERATED | A1 36, A2 36, B1 36, B2 36, C1 33, C2 33 |
| `backend/expression_content.py` | 20 | REVIEW | AI_GENERATED (relabelled in Phase 7.1) | A2 4, B1 11, B2 5 |
| `backend/content_batches/` words (Phase 7) | 251 | REVIEW | AI_GENERATED | A1 51, A2 50, B1 75, B2 50, C1 15, C2 10 |
| `backend/content_batches/` expressions (Phase 7) | 22 | REVIEW | AI_GENERATED | A1 1 … C2 1 |
| **Total** | **523** | **20 publishable at startup; 503 awaiting human review** | | |

Additional points:
- **No duplicate headwords:** no headword appears in more than one source (`normalize_headword`).
- **Seeding:** startup seeding never overwrites an existing row. The seed words go into an
  empty database only, and the word bank adds only ids that are new (`server.seed_content`).
  So a change to these files does not change a production row.
- **Generation:** the word bank and the batches were drafted by AI assistants
  (`generate_words.py`, `expand_vocabulary.py`, and the Phase 7 batches written by the
  implementing assistant). None of them has been reviewed by a person yet.

## Fields present

| Field | Seed (20) | Word bank (210) | Phase 6 expressions (20) | Phase 7 batches (273) |
|---|---|---|---|---|
| Definition and example | 20 | 210 | 20 | 273 |
| Easy example | 20 | 210 | 20 | 273 |
| Senses (`meanings`), more than one | 0 | 0 | 7 | 49 |
| Collocations | 20 | 0 | 12 | 261 |
| Grammar patterns | 0 | 0 | 6 | 67 |
| Synonyms / antonyms | 20 / 20 | 205 / 133 | 0 / 0 | 0 / 16 |
| IPA, labelled US/UK | 1 | 0 | 0 | 0 |
| IPA, unlabelled | 19 | 210 | 0 | 0 |
| Audio stored | 0 | 0 | 0 | 0 |
| Translations | 0 | 0 | 0 | 0 |
| Exam tags | 20 | 210 | 0 | 0 |

## Pronunciation and audio

- **IPA:**
  - Only the seed and the word bank have IPA, and almost all of it is unlabelled. 47 entries use
    British-only symbols (/ɒ/, /əʊ/) and 7 use American-only symbols (/oʊ/, rhotic /ɑːr/).
  - The batches have no IPA. It was deliberately left empty because no verified source was
    available.
  - IPA is never generated.
- **Audio:**
  - Audio is looked up when a word is opened. The server looks for recordings on the Free
    Dictionary API (`api.dictionaryapi.dev`) and checks that each URL works before storing it.
  - Accents are labelled only from the recording file name (`english_variants.classify_recordings`).
  - With no recording, the server uses NVIDIA text-to-speech, and failing that the device's
    speech engine, so the voice is synthetic.
  - The app says when no audio is available.
- **Pronunciation scoring:** needs Azure AI Speech credentials (`ai/speech_assessment.py`).
  Without them the Speaking screen is "Listen & Repeat" with no score (Phase 4).

## Lookup of words that are not entries

- **Order of sources:** the reading lookup and capture tools use the Free Dictionary API
  first, then an AI definition (`dictionary_lookup` → `ai_define`). The AI definition carries
  `source: "ai"`, and the reader shows a provenance note.
- **What gets saved:** imported or captured words enter the dictionary as AI_GENERATED / REVIEW.

## Data protection

- **Read-only tools:** none of the audit tools writes to a database or a content file.
  - `tools/phase5_audit.py` writes only its output files.
  - `tools/content_inventory.py --database` only reads.
- **The correction tool:** `tools/apply_content_corrections.py` is a dry run unless `--apply`
  is given. It changes one field per correction, and only if the field still has the value
  the correction was written against. It never changes ids, status, provenance or learner data.
  It was not run against any database in this phase.
- **Reports:** no credentials or production rows appear in any report.
