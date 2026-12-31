# Reproducible Vocabulary Quality Benchmark (`test_vocabulary_quality_benchmark.py`)

## 1. Transparent 8-Point Scoring Rubric

Every vocabulary record is evaluated deterministically by `backend/tests/test_vocabulary_quality_benchmark.py:score_record()` (`1` point per satisfied criterion, max `8` per entry):

1. **`headword_present`** — Non-empty headword string.
2. **`valid_pos`** — Part of speech matches canonical closed taxonomy (`noun`, `verb`, `adjective`, `adverb`, `preposition`, `conjunction`, `pronoun`, `determiner`, `interjection`, `phrasal_verb`/`phrasal verb`, `idiom`, `expression`).
3. **`valid_cefr`** — Valid CEFR tag in `{A1, A2, B1, B2, C1, C2}`.
4. **`clear_definition`** — Non-circular definition (`>= 2` tokens, zero `CIRCULAR_DEFINITION` findings via `content_audit_rules.py`).
5. **`example_uses_headword`** — Primary `example` uses the inflected/base target word (`content_quality.uses_word`).
6. **`has_ipa`** — Valid IPA in `phonetic`, `phonetic_us`, or `phonetic_uk` passing `content_quality.ipa_problems(...) is None`.
7. **`has_distinct_easy_example`** — Non-empty `easy_example` distinct from `example` (`casefold`) and containing the headword.
8. **`clean_relations`** — Contains `>= 1` `synonyms`/`antonyms`/`related`/`word_family` entry with zero `SELF_RELATION`, `DUPLICATE_RELATION`, or `SYNONYM_ALSO_ANTONYM` findings.

Reproduce locally anytime:
```bash
/tmp/vocabist-backend-venv/bin/python3 backend/tests/test_vocabulary_quality_benchmark.py
DB_BACKEND=mongo VOCABIST_ALLOW_LEGACY_DB=1 FSRS_REFERENCE_REQUIRED=1 /tmp/vocabist-backend-venv/bin/pytest -v backend/tests/test_vocabulary_quality_benchmark.py
```

## 2. Verified Benchmark Results (`1,655` Entries across 9 Datasets)

| Dataset | Count | Avg Score (`/ 8`) | Quality % | CEFR Distribution | Deterministic Findings |
| --- | --- | --- | --- | --- | --- |
| `seed_words` | `20` | `8.000` | `100.0%` | `B1:2, B2:10, C1:8` | None |
| `word_bank` | `210` | `8.000` | `100.0%` | `A1:36, A2:36, B1:36, B2:36, C1:33, C2:33` | `DEFINITION_TOO_SHORT: 2` (`clean`, `open` — still 2 tokens each) |
| `batch_words_a1_a2` | `101` | `6.099` | `76.2%` | `A1:51, A2:50` | `has_ipa: 0/101`, `clean_relations: 10/101`, `DEFINITION_TOO_SHORT: 3` |
| `batch_words_b1` | `75` | `6.027` | `75.3%` | `B1:75` | `has_ipa: 0/75`, `clean_relations: 2/75`, `DEFINITION_TOO_SHORT: 1` |
| `batch_words_b2_c2` | `75` | `6.053` | `75.7%` | `B2:50, C1:15, C2:10` | `has_ipa: 0/75`, `clean_relations: 4/75`, `DEFINITION_TOO_SHORT: 1` |
| `batch_expressions_p7` | `22` | `5.091` | `63.6%` | `A1:1, A2:6, B1:5, B2:6, C1:3, C2:1` | `has_ipa: 0/22`, `EASY_EXAMPLE_SAME_AS_EXAMPLE: 22`, `clean_relations: 2/22` |
| `v2_phrasal_verbs` | `195` | `6.000` | `75.0%` | `A1:16, A2:21, B1:41, B2:50, C1:54, C2:13` | `has_ipa: 0/195`, `EASY_EXAMPLE_SAME_AS_EXAMPLE: 195` |
| `v2_idioms_expressions` | `350` | `6.534` | `81.7%` | `A2:27, B1:78, B2:149, C1:80, C2:16` | `has_ipa: 0/350`, `EASY_EXAMPLE_SAME_AS_EXAMPLE: 155`, `DEFINITION_TOO_SHORT: 10`, `clean_relations: 347/350` |
| `v2_real_world_english` | `607` | `6.712` | `83.9%` | `A1:56, A2:140, B1:162, B2:164, C1:81, C2:4` | `has_ipa: 0/607`, `EASY_EXAMPLE_SAME_AS_EXAMPLE: 152`, `DEFINITION_TOO_SHORT: 11`, `clean_relations: 592/607` (`DUPLICATE_RELATION` reduced `1 -> 0`) |
| **Combined Total** | **`1,655`** | **`6.650`** | **`83.1%`** | Full `A1`–`C2` coverage | `11,005 / 13,240` criteria passed; zero blocking label/relation errors |

Additionally, `backend/data/indian_exam_content_v1.json` (`84` `vocabulary_items`) was validated separately: `84/84` carry non-empty `term`, `definition`, `example`, valid `pos`, and `review_status == "pending_review"` (unpublished).
