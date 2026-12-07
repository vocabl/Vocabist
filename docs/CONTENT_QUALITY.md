# Vocabulary content quality and publishing

## Inventory: repository, not production

`python backend/tools/content_inventory.py` reports what the repository ships;
`--database` adds the configured database (read-only). Repository numbers are not
production numbers: a database can hold imported, AI-drafted or edited words, and
seeding adds the seed words only to an empty database. Production was not queried
for this document.

Repository, December 2026 (after the changes in this release):

| | `seed_data.WORDS` | `word_bank.json` |
|---|---|---|
| Words | 20 | 210 |
| Loaded | at startup into an empty database, PUBLISHED | only with `SEED_WORD_BANK=1`, as REVIEW / AI_GENERATED |
| CEFR | B1 2, B2 10, C1 8 | A1-B2 36 each, C1 33, C2 33 |
| Pass the automatic checks | 20 | 210 (2 failed before the relation fix below) |
| Ready to publish | 20 | 0: all are AI-generated and need a person's review (`AI_NOT_REVIEWED`); see `docs/CONTENT_READINESS.md` |
| Collocations | 20 (written by an AI assistant (Kiro), 3 each) | 0 |
| Contextual examples | 20 (one each, with a context label) | 0 |
| US and UK IPA | 1 (`abate`) | 0 (only an IPA with no stated accent) |
| Recorded audio | 0 | 0 |

Reading articles: 7, one or more at every CEFR level (A1, B1 and C2 added in this
release). Existing databases get new articles only with
`python backend/tools/seed_missing_articles.py --apply` (dry run without `--apply`).

## Publish gate

`backend/content_quality.py` (`publish_readiness`) runs with
`content_validation.validate_word` on `publish`, `approve` and `bulk-approve`.

Blocking: no example; the example does not use the word (or a form of it); an IPA
string that is not `/.../` or `[...]` or contains digits or capital Latin letters;
collocations that are not 2-6 word phrases containing the word; malformed
contextual examples; a word listed both as synonym and antonym (or antonym and
related); AI-generated content without an explicit review (`{"reviewed": true}` in
the publish request, recorded in the audit log).

Warnings (publishing allowed): no collocations, fewer than 2 examples, a circular
definition (COBUILD-style "To study means ..." is not circular), US and UK IPA
identical or no accent stated, a synonym also listed as a confusing word, a relation
not in the word bank.

Ingestion applies the blocking rules too: a CURATED or ADMIN_CREATED word requested
as PUBLISHED that fails one goes to REVIEW. AI_GENERATED words always go to REVIEW;
IMPORTED dictionary words (a learner's own import) keep the existing behaviour.

## Audit trail

Every status change made through the admin API goes through
`public.set_word_status` (migration 018): the word is locked, its status must still
be the one the editor saw (otherwise 409), and the change and its
`content_audit_log` row (actor, from, to, reason, the warnings it was published
with) are written in one transaction. `GET /api/admin/vocabulary/{id}/audit` returns
the history; `GET /api/admin/vocabulary/{id}/readiness` the checks.
On MongoDB/test backends the change is written to `analytics_events`
(`content_status_changed`) and is not atomic.

## Content changes in this release

- Pronunciation: a flat `phonetic` was copied into both the US and UK IPA. Many
  forms differ (the word bank's `class` is `/klɑːs/`, British; American is `/klæs/`).
  It is now kept as `pronunciation.ipa` with no accent; US/UK come only from
  `phonetic_us` / `phonetic_uk`. Stored words keep their existing `pronunciation`
  until edited.
- Word bank: `question` and `answer` were listed as each other's antonym and related
  word; the antonym entry was removed.
- Regional English: 8 spelling pairs (fiber/fibre, tumor/tumour, mustache/moustache,
  maneuver/manoeuvre, enrollment/enrolment, pediatric/paediatric, plow/plough,
  dialog/dialogue) and 3 vocabulary pairs (principal/head teacher, resume/CV,
  schedule/timetable). Meaning-dependent spellings (story/storey, draft/draught)
  were left out, because the app would respell every use.
- The English variant chosen by the learner already sets the pronunciation accent
  (American -> US, British -> UK; other variants keep the learner's accent choice,
  because only US and UK recordings exist).

## Deployment order

Run 018 in the Supabase SQL editor, then deploy the API (the API writes
`collocations` and calls `set_word_status`). 018 publishes nothing.
