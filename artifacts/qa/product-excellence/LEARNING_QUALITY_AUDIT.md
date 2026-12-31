# Learning & Vocabulary Content Quality Audit

## 1. Scope & Sources Audited

Audited every vocabulary dataset committed in the repository (`1,655` active/library entries across 9 sources plus `84` pending-review Indian exam items, `278` confused-word comparison sets, and `100+` scenario dialogues):

| Dataset / Source | File / Module | Entries | Status / Role |
| --- | --- | --- | --- |
| Curated core seed | `backend/seed_data.py` (`WORDS`) | `20` | Published core seed (full phonetic US/UK, collocations, contextual examples) |
| Curated CEFR word bank | `backend/word_bank.json` | `210` | Core CEFR curriculum (`A1:36, A2:36, B1:36, B2:36, C1:33, C2:33`) |
| Batch words A1–A2 | `backend/content_batches/words_a1_a2.py` | `101` | Level batch (`A1:51, A2:50`; deduplicated from overlapping sublists) |
| Batch words B1 | `backend/content_batches/words_b1.py` | `75` | Level batch (`B1:75`) |
| Batch words B2–C2 | `backend/content_batches/words_b2_c2.py` | `75` | Level batch (`B2:50, C1:15, C2:10`) |
| Batch expressions P7 | `backend/content_batches/expressions_p7.py` | `22` | Phrase/expression batch (`A1..C2`) |
| V2 Phrasal verbs | `backend/content_library/v2/phrasal_verbs.jsonl` | `195` | `REVIEW`-staged v2 dataset |
| V2 Idioms & expressions | `backend/content_library/v2/idioms_expressions.jsonl` | `350` | `REVIEW`-staged v2 dataset |
| V2 Real-world English | `backend/content_library/v2/real_world_english.jsonl` | `607` | `REVIEW`-staged v2 dataset |
| Indian exam English pack | `backend/data/indian_exam_content_v1.json` | `84` | Exam vocabulary (`review_status: pending_review` — strictly unpublished) |

## 2. Deterministic Audit Findings & Safe Defect Fix

### Fixed in This Branch
1. **`DUPLICATE_RELATION` in `backend/content_library/v2/real_world_english.jsonl` (line 33, `"back burner"`):**
   - **Defect:** `record.related` contained `["priority", "postpone", "postpone"]` (exact duplicate `"postpone"`), while `meta.content_hash` was `85a17be4b58ca98b05fbe00e29eeeba7546e05609b6292357726e6f07eb5be1f`.
   - **Fix applied:** Removed the duplicate `"postpone"` entry (`["priority", "postpone"]`) and recomputed `meta.content_hash` via `content_pipeline.normalize.content_hash` (`bd732e4e4d241bbc06c62057f9de355c4ce026566d69ec531d1a621663f94e61`).
   - **Preservation:** No definitions, examples, CEFR levels, provenance flags, or `review_status` fields were altered.

### Verified Clean Invariants
- Zero entries with missing headword, missing definition, invalid CEFR (`A1`–`C2`), invalid part of speech, circular definition (`CIRCULAR_DEFINITION`), `SELF_RELATION`, `SYNONYM_ALSO_ANTONYM`, or invalid IPA syntax (where IPA is present).
- All `84` `vocabulary_items` in `backend/data/indian_exam_content_v1.json` remain `review_status == "pending_review"` (no unreviewed content promoted or published).
- Automated regression test added: `backend/tests/test_vocabulary_quality_benchmark.py`.

## 3. Genuine Content Quality Gaps & Editorial Review Queue (Not Auto-Modified)

In accordance with safety constraints (never invent IPA, definitions, or silently publish unverified rewrites), the following gaps were cataloged for human editorial review rather than auto-rewritten:

1. **Missing IPA transcriptions in `content_batches` words (`251 / 251` entries) & v2 multi-word sets (`1,152 / 1,152`):**
   - `batch_words_a1_a2` (101), `batch_words_b1` (75), `batch_words_b2_c2` (75) currently lack `phonetic` / `phonetic_us` / `phonetic_uk` metadata (`0%` coverage vs `100%` in `seed_words` and `word_bank.json`). Needs phonetician/dictionary verification before enrichment.
2. **`DEFINITION_TOO_SHORT` (`< 3` words, `28` entries flagged by `content_audit_rules.py`):**
   - `word_bank` (`2`): `clean` (`"Not dirty."`), `open` (`"Not closed."`) — overly terse binary opposites that obscure polysemy (e.g., *clean data*, *open a business / open-minded*).
   - `batch_words` (`5`): `easy` (`"not difficult"`), `boring` (`"not interesting"`), `wrong` (`"not correct"`), `exhausted` (`"extremely tired"`), `crucial` (`"extremely important"`).
   - `v2_idioms_expressions` (`10`): `be that as it may` (`"despite that"`), `on cloud nine` (`"extremely happy"`), `drop dead gorgeous` (`"extremely attractive"`), `once in a while` (`"occasionally"`), `hold true` (`"remain valid"`), `from time to time` (`"occasionally"`), `as a rule` (`"usually; normally"`), `lose touch` (`"stop communicating"`), `not bad` (`"quite good"`), `at once` (`"immediately"`).
   - `v2_real_world_english` (`11`): `pls` (`"please"`), `thx` (`"thanks"`), `cost an arm and a leg` (`"very expensive"`), `once in a blue moon` (`"very rarely"`), `run late` (`"be delayed"`), `right away` (`"immediately"`), `I'm chuffed` (`"very pleased"`), `give me a call` (`"phone me"`), `Bit chilly` (`"slightly cold"`), `in a moment` (`"very soon"`), `rings a bell` (`"sounds familiar"`).
   - *Note:* None of these are inaccurate, so auto-expanding them without editorial sign-off was avoided, though `clean` and `open` are strong candidates for multi-sense `meanings` expansion.
3. **`EASY_EXAMPLE_SAME_AS_EXAMPLE` (`524` entries total):**
   - `batch_expressions_p7` (`22/22`), `v2_phrasal_verbs` (`195/195`), `v2_idioms_expressions` (`155/350`), `v2_real_world_english` (`152/607`) repeat the exact `example` string in `easy_example`. While safe structurally, learners get less scaffolded contrast.
4. **Missing relations in `content_batches` words (`235 / 251`) & Polysemy depth:**
   - Only `16 / 251` batch words (`10` A1–A2, `2` B1, `4` B2–C2) carry `synonyms`/`antonyms`/`related`/`word_family`, and `seed_words` (`0/20`) + `word_bank` (`0/210`) do not split secondary senses into multi-sense `meanings[]`.
5. **External / Unresolved relation targets & Near-duplicate examples:**
   - Earlier full graph checks showed external text relation strings (`60` in `seed_words`, `539` in `word_bank`) referencing words outside the local bundle; `WordDetail` handles unresolved targets gracefully without broken links. Three casual phrases (`mind if I`, `quiet weekend`, `have a point`) share close phrasing across RWE/idioms (`Do you mind if I...`, `I had a quiet weekend`, `you have a point`) and are harmless as-is, queued for optional variety review.
