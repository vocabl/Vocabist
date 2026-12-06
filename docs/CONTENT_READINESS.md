# Content readiness

Measured on the repository at this commit with
`python backend/tools/content_inventory.py` (read-only). **Production content was not
queried** (no production access from this environment); run the tool with `--database`
against production to get its numbers.

## Inventory

| | Seed words (`seed_data.WORDS`) | Word bank (`word_bank.json`) |
|---|---|---|
| Words | 20 (B1 2, B2 10, C1 8) | 210 (A1-B2 36 each, C1 33, C2 33; 92 nouns, 59 adjectives, 56 verbs, 3 adverbs) |
| How they reach a database | published into an empty database at startup | only with `SEED_WORD_BANK=1`, as REVIEW, provenance AI_GENERATED |
| Pass the automatic publish checks | 20 | 210 |
| Publishable today | 20 | **0**: AI-generated, every entry needs a person's review |
| Collocations | 20 (3 each, hand-written) | 0 |
| Contextual examples | 20 (1 each) | 0 |
| US and UK IPA | 1 (`abate`, identical in both, which is correct for that word) | 0 |
| IPA with no stated accent | 19 | 210 |
| Recorded audio | 0 | 0 |
| Reading articles | 7 (A1, A2, B1 x2, B2, C1, C2) | - |

## Passes quality checks

- All 20 seed words: no blocking issue; examples use the word; collocations and
  contextual examples written by hand and checked by `content_quality.py`.
- 7 reading articles: original text, valid topics, one or more per CEFR level.

## Needs human review before publishing (word bank)

Found by reading a sample of 24 entries and by the new warnings:

| Issue | Count | Examples |
|---|---|---|
| Antonyms forced onto nouns (contrasts, not opposites) | 90 of 92 nouns (`CHECK_NOUN_ANTONYMS`) | class: individual, solitude; exam: break, recreation; corollary: cause, origin; bureaucracy: flexibility, spontaneity |
| Word family lists the word itself | 9 (`FAMILY_INCLUDES_WORD`) | enemy, market, cost, salary, order, corollary, fiduciary, insolvency, arbitrage |
| Word family includes plain inflections | several | class: classes; maintain: maintained |
| Invented or loose synonyms | some | molecule: "chemical unit", "microscopic unit" |
| IPA of mixed accents in one unlabelled field | 44 entries with British markers (/əʊ/, /ɒ/, (r)), 13 with American markers, 153 with neither | answer /ˈɑːnsə(r)/ (UK), hot /hɒt/ (UK) |
| No collocations or contextual examples | 210 | - |
| Relations pointing to words not in the bank | 1,368 links | expected until the bank grows |

Fixed in the repository: the `question`/`answer` antonym conflict (blocking).

Regional pronunciation was **not** invented: unlabelled IPA stays accent-neutral
(`pronunciation.ipa`), US/UK fields are filled only from explicitly labelled data, and the
publish gate warns when US and UK are identical or missing. To add regional IPA, take it
from a dictionary source that labels the accent.

## Publishing workflow (verified)

Every path to PUBLISHED applies the same gate (`content_validation` +
`content_quality`) and writes an audit row (`set_word_status`, migration 018):

| Path | Gate | Audit | Test |
|---|---|---|---|
| Admin publish / approve | yes; AI content needs `{"reviewed": true}` | yes, actor = admin id | `test_admin_publish_api.py` |
| Admin bulk approve | yes, per word | yes | same |
| Ingestion of CURATED / ADMIN words | blocking rule -> REVIEW | n/a (created) | `test_content_quality.py` |
| `maintenance.py promote_reviewed` | **fixed in this review**: it published every structurally valid REVIEW word without the quality gate, the AI review or an audit row; now dry run by default, `--apply` publishes only gated words, audited | yes | `test_admin_publish_api.py::test_maintenance_promotion_uses_the_same_gate_and_is_a_dry_run_by_default` |
| Learner dictionary import (`/words/import`, IMPORTED) | **no**: published at once so the learner can practise it; visible to everyone | no | risk, see below |

Risk: a learner's dictionary import becomes a PUBLISHED word for all learners without
review. Changing it needs a product decision (for example: visible only to the importer
until reviewed), so it was not changed here.

## International learning

Verified in the repository:

- Defaults: interface English, explanations English, **International English**, no
  country, device time zone (`preferences.defaults`).
- Country never sets the learning or explanation language or the English variant
  (`test_preferences.py`, including Germany / German explanations / American English /
  Berlin).
- English variant sets only the pronunciation accent: American -> US, British -> UK;
  International, Canadian and Australian keep the learner's own accent choice (only US
  and UK recordings exist).
- Seed words, word bank and articles contain no India-specific references (rupee,
  lakh, crore, cricket, Indian cities): checked by search. The only such strings in the
  app are a time-zone example in a code comment and India in the full country list.
- Regional vocabulary: 42 spelling variants and 51 US/UK vocabulary pairs, labelled as
  preferences, not errors; meaning-dependent pairs (story/storey) are deliberately absent.

## Recommended next content work

1. Review the word bank in the admin console: fix noun antonyms, word families and loose
   synonyms; then publish with `reviewed: true` (or `maintenance.py promote_reviewed --apply`
   after marking entries `human_reviewed`).
2. Add collocations and one contextual example per word (A1-B1 first: those learners
   need them most).
3. Source accent-labelled IPA (US and UK) and recorded audio from a licensed dictionary.
4. Grow B1-B2 high-frequency words; the published set is small (20) and skewed to B2-C1.
5. More reading at A1-A2, linked to published words.
