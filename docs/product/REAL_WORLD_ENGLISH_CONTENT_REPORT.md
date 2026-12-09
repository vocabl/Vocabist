# Real-world English: content report

Library version `library-2026-12-v1` (`backend/content_batches/library.py`). December 2026.

## Summary

- **100 new situations** in 4 batch files, 25 each.
- **Status: all 100 are drafts. 0 are published.** Nothing reaches learners until an
  administrator reviews and publishes each one.
- **Provenance: `AI_GENERATED`.** The situations were drafted with AI assistance. No editor,
  teacher or native speaker has reviewed them yet. They carry no citations, no recordings and no
  verification claims.
- **Every record passes** the publish gate (`scenarios.readiness`, run as if reviewed) and the
  library quality checks (`backend/library_quality.py`). `tests/test_content_library.py` checks
  this on every CI run.
- **Import needs proposed migration 026 for 60 of them.** Those 60 use 12 new categories that the
  current table CHECK rejects. The other 40 can be imported today.

| Batch (`content_batches/__init__.py`) | File | Situations |
|---|---|---|
| `lib-rwe-everyday` | `rwe_everyday.py` | 25 |
| `lib-rwe-work-study` | `rwe_work_study.py` | 25 |
| `lib-rwe-communication` | `rwe_communication.py` | 25 |
| `lib-rwe-services-social` | `rwe_services_social.py` | 25 |
| **Total** | | **100** |

## Categories

All 20 requested categories are covered. "Meetings and presentations" uses the two existing
categories `meetings` and `presentations`.

| Requested category | Slug | Situations | Import today? |
|---|---|---|---|
| Everyday conversations | `everyday` | 5 | yes |
| Shopping | `shopping` | 5 | yes |
| Restaurants | `dining` | 5 | after 026 |
| Travel and airports | `travel` | 5 | yes |
| Hotels | `hotels` | 5 | after 026 |
| Public transport | `transport` | 5 | after 026 |
| Healthcare | `health` | 5 | after 026 |
| Education and university | `education` | 5 | yes |
| Workplace | `workplace` | 5 | yes |
| Job interviews | `job_interviews` | 5 | after 026 |
| Telephone | `telephone` | 5 | after 026 |
| Emails and professional communication | `correspondence` | 5 | yes |
| Directions | `directions` | 5 | after 026 |
| Making requests | `requests` | 5 | after 026 |
| Apologies and disagreements | `disagreements` | 5 | after 026 |
| Social introductions | `meeting_people` | 5 | yes |
| Emergencies | `emergencies` | 5 | after 026 |
| Banking and everyday services | `services` | 5 | after 026 |
| Online communication | `online` | 5 | after 026 |
| Meetings and presentations | `meetings` / `presentations` | 2 / 3 | yes |

## CEFR distribution

| A1 | A2 | B1 | B2 | C1 | C2 | Total |
|---|---|---|---|---|---|---|
| 6 | 21 | 36 | 25 | 11 | 1 | 100 |

## What each situation contains

Every situation has these fields; the test enforces each one.

- Title, category and CEFR level.
- An objective and a context.
- A dialogue of at least 4 lines (594 lines in total).
- Useful expressions (`key_expressions`). The publish gate checks that each one appears in the
  context or dialogue.
- Vocabulary with notes. The gate checks that each word appears in the text.
- 4 questions, each with options, one right answer and an explanation (400 questions in total).
  Each situation uses at least 3 question types:

  | Type | Questions |
  |---|---|
  | Meaning in context | 120 |
  | Most natural expression | 100 |
  | Complete the conversation | 74 |
  | Collocation | 74 |
  | Formal or informal | 18 |
  | Replace the awkward word | 11 |
  | Fix the inappropriate expression | 3 |

- A learner response activity: a reply task with a target expression and a model answer that
  uses it, plus a short writing task.
- UK/US notes on 33 situations. They are added only where usage really differs (for example
  "the bill" and "the check", "take away" and "to go", "on holiday" and "on vacation", and the
  ground floor being called the first floor in the US). The other 67 have none rather than a
  forced note.

## Quality checks

`library_quality.py` runs on every record, in addition to the publish gate:

- database length limits (title, objective, context);
- every learner-visible sentence starts with a capital letter and ends with punctuation (email
  sign-offs such as "Kind regards" are exempt), has no doubled words, and has balanced quotes
  and brackets;
- each question has distinct options, one right answer within range, and an explanation;
- the answer-leakage rule (`answer_leak.py`): the right option is never printed in the prompt;
- answers are spread across positions (no position holds more than half the right answers).

These checks are not a grammar checker. They catch structural and typing faults, not every
unnatural sentence. Human review is still required, and the publish gate enforces it with
`AI_NOT_REVIEWED`.

## Review workflow

1. **Preview.** Admin → Content library, or `GET /api/admin/library?kind=scenarios`. It reads the
   repository files, so it works before any import or migration. You can search, filter by
   category, CEFR level, status and batch, and page through results. Each record shows its stored
   status (`NOT_IMPORTED`, `REVIEW`, `PUBLISHED`, `ARCHIVED`), any quality problems, and whether
   it needs migration 026.
2. **Import.** `POST /api/admin/library/import {"kind": "scenarios"}` (an optional `batch` imports
   one batch). Records go in as `REVIEW` with provenance `AI_GENERATED`, and are reported as
   pending review. Import never overwrites an existing row and never publishes. Each import is
   audited with its batch and library version. Records in the 12 new categories are reported as
   `needs_migration` until 026 is applied.
3. **Edit.** Use the JSON edit box (editable fields only), which calls `PATCH
   /api/admin/scenarios/{id}`. Editing a published row now works: the earlier `AI_NOT_REVIEWED`
   block on published AI rows was fixed. A published row must still pass every other check.
4. **Approve and publish.** Tick "I reviewed this", then publish. Publishing sends
   `{"reviewed": true}` and the gate runs again.
5. **Reject.** Rejecting archives the row and records the reason in the audit trail.

Learners see only `PUBLISHED` rows. Their list (`GET /api/scenarios`) now supports `q`,
`category`, `level`, `offset` and `limit`, and returns `total`, `has_more` and category and level
counts. The app shows search, category and level chips, and a Load more button.

## Owner actions

- **Approve and apply proposed migration 026**
  (`backend/migrations/proposed/026_scenario_categories.sql`). It replaces one CHECK constraint
  with a wider one and changes no rows. It is tested in PostgreSQL
  (`tests/test_pg_scenario_categories.py`). It is not applied anywhere.
- **Have an editor review each situation before publishing.**
