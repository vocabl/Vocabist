# Track B admin review readiness

Prepared 2026-12-15 on branch `feat/track-b-review-readiness` (from `main` at `477c517`). This work used only
repository code, the committed dataset and local or CI-only test data. It did not connect to production, change
any production row, run an import, migration or backup, or approve, reject or publish anything.

**Automated tests passing does not mean the content is correct. A person must review every record before it is
published.**

## Inventory under review

| Collection | Records | State in production |
|---|---|---|
| Words | 1,152 | REVIEW, AI_GENERATED. 1,143 were imported; 9 ids already held earlier words, which the import left untouched |
| Listening exercises | 385 | REVIEW |
| Listen and Repeat drills | 1,032 | REVIEW |
| Total | 2,569 | Awaiting human review |

## 1. Existing review architecture (audited)

| Area | Where | Behaviour |
|---|---|---|
| Word Review Queue (API) | `backend/admin_routes.py` `GET /api/admin/vocabulary/review` | REVIEW words, filters (search, CEFR, part of speech, provenance, entry type, quality code, collection, done in the database), offset and limit, quality codes per word |
| Word detail, edit, audit | `GET/PATCH /api/admin/vocabulary/{id}`, `GET …/{id}/audit` | Structural validation (`content_validation`, including broken related-word references) and publish readiness (`content_quality`). Edits limited to `EDITABLE_WORD_FIELDS` and audited (field names) |
| Word publish | `POST …/{id}/publish`, `/approve`, `bulk-approve` | Structural plus quality gate. AI content needs `reviewed: true` (`AI_NOT_REVIEWED`). Compare-and-swap on the status the reviewer saw |
| Word reject | `POST …/{id}/reject`, `/archive`, `bulk-reject` | Archives (status ARCHIVED) through `set_word_status` (migration 021): row lock, CAS, audit row |
| Listening and drills (API) | `backend/admin_content_v2.py` `/api/admin/content/{kind}` | List (dataset joined with stored rows, filters for status, level, group, collection, flag and title search, pagination, facets), detail (draft, stored row, learner preview, publish checks, audit), publish (`reviewed: true` plus the `validate_listening` or `validate_drill` gate), reject (reason ≥ 3), bulk (REVIEW only, typed count, reason or reviewed) |
| Status functions | migration 030 `set_listening_status`, `set_drill_status` | Status change plus audit row in one transaction, CAS (`p_expected_status`), service_role only |
| Authorization | `get_current_admin` (`admin_routes.py`) | Server-side on every route: admin e-mail allow-list (plus optional user-id list). One role: every admin can review and publish |
| Mobile admin UI | `frontend/app/admin/review.tsx`, `frontend/app/admin/content.tsx` | Review Queue for words; the collections screen for listening, drills and word collections |
| Admin web | `apps/admin-web` | Word detail with publish and reject dialogs. There are no listening or drill pages |
| Editorial corrections | `tools/content_v2_import.py` stages `correct` / `correct-apply` | Gated workflow, REVIEW rows only, one audit row per change, never publishes |

## 2. What already worked

- Publishing AI content always needs an explicit "I reviewed this", and the gates re-run on the server.
- Status changes on listening and drills are compare-and-swap and audited. Word publish was CAS too.
- Listening and drill bulk actions: REVIEW rows only, typed count, reason to reject.
- Generation flags and the `answer_length_cue` check are visible and filterable on the API.
- Learners never see REVIEW, DRAFT or ARCHIVED rows (`test_review_drafts_are_invisible_on_every_learner_route`).
- Every admin route checks admin rights on the server.

## 3. Problems found

| # | Problem | Evidence (before this branch) |
|---|---|---|
| 1 | A rejected (ARCHIVED) word could be published directly, alone or in bulk | `_publish_one` and `bulk_approve` did not look at the current status |
| 2 | A rejected listening exercise or drill could be published directly, and so could a DRAFT one | `content_publish` checked only the gate; its own docstring said "only through review" |
| 3 | Rejecting a word needed no reason, and was not a compare-and-swap (a concurrent publish could be overwritten) | `RejectBody.reason` optional; `reject` passed no expected status. The app sent no reason (`adminApi.reject(w.id)`) |
| 4 | Bulk reject of words: no reason required (defaulted to "Bulk rejected by admin"), no CAS, and it archived PUBLISHED words | `bulk_reject` |
| 5 | No way back from a mistaken rejection other than a direct publish (problem 1) | No reopen route |
| 6 | Review Queue screen: no collection filter and no pagination, so only the first 50 of 1,152 words were reachable | `reviewQuery` had no `collection` or `offset` |
| 7 | Review Queue screen: no review history, no confirmation before publishing, no distinct message for a concurrent change | `review.tsx` |
| 8 | Collections screen: word preview showed the dataset draft, not the stored word, and only the definition and example | `d.draft.simple_definition` |
| 9 | Collections screen: the 9 same-id earlier words looked like imported drafts | `item()` had no same-id marker |
| 10 | Word detail in the collections screen did not run the publish route's structural checks (broken related-word references), and readiness ignored the library | `content_one` called `publish_readiness` without `known_headwords` |
| 11 | No level or flag filter in the collections screen (the API had both) | `content.tsx` |
| 12 | A content id (`i-m-afraid`) could not be found from the Review Queue search (headword search only) | `review_queue` |
| 13 | The post-import audit's `skipped` block counted only same-headword conflicts, so the 9 same-id skips showed as "skipped 0" | `run_audit` / `audit_sql` |
| 14 | The listening publish gate crashed (HTTP 500, `IndexError`) on a question whose answer index is outside its options, instead of refusing it | `content_pipeline/records.py` `validate_listening`; found by the new test in CI run 49620024722 |

## 4. Improvements implemented

**Lifecycle (server-side, both kinds):**

- **Only REVIEW is publishable** for listening and drills. DRAFT gets 409, and ARCHIVED gets 409 "Reopen it for review".
- **Archived words are never published** by `/publish`, `/approve` or `bulk-approve`.
- **Reopen:** `POST /api/admin/vocabulary/{id}/reopen` and `POST /api/admin/content/{kind}/{id}/reopen` move a record from ARCHIVED to REVIEW. A reason is required, the change is a CAS from ARCHIVED, and it is audited. The record then needs a fresh review and the full gate.
- **Reasons:**
  - Word reject and archive need a reason of at least 3 characters (422 otherwise).
  - Both are compare-and-swap, so a concurrent change gives 409.
- **Bulk reject of words:**
  - A reason is required.
  - It touches REVIEW and DRAFT words only, reports published and archived words as `skipped`, and uses CAS.
- **Review Queue search:** an exact content id also finds the word, within the collection filter.

**Reviewer visibility:**

- **Word detail in `/api/admin/content/words/{id}`:**
  - It now runs `validate_word` against the library (broken related-word references) and returns it as `validation`.
  - Readiness uses the library's headwords, so `RELATION_UNRESOLVED` shows.
- **Same-id earlier words:**
  - An item whose stored row is a different, earlier word gets the flag `same_id_existing_word` and `stored_differs: true`.
  - The flag is filterable, so `?flag=same_id_existing_word` lists exactly those words.
- **Collections screen search** matches an exact id as well as titles.

**Mobile admin UI:**

- **Review Queue:**
  - collection chips;
  - Previous and Next paging (50 per page) with a "Showing x–y of n" line;
  - search by headword or id;
  - IPA, collection and id shown on each word;
  - a reject reason field (the Reject button stays disabled until it holds at least 3 characters);
  - a Publish… confirmation step;
  - the review history per word;
  - an error state;
  - after a 409, the message says the list was reloaded, and it is.
- **Collections screen:**
  - level and flag chips;
  - the word preview shows the stored word: every field a reviewer checks, with unresolved related words marked;
  - a red note on same-id words;
  - publish blockers, warnings and structural errors;
  - the full review history (all rows, with from → to status, actor and reason);
  - a Publish… confirmation;
  - Publish only on REVIEW;
  - **Reopen for review** on archived records (words included);
  - the same 409 handling.

**Import reporting (`tools/content_v2_import.py`):**

- **Dry-run and import summaries** add `skip_existing_by_reason`: `same_id_content_differs` and `same_identity_other_id`. A markdown line states that these records are never overwritten.
- **The post-import audit adds `reconciliation`.** Every dataset record lands in exactly one category:
  - inserted by this import;
  - same id stored with different content (skipped);
  - same id stored with identical content but no import audit row;
  - same headword stored under another id;
  - missing;
  - invalid in the dataset.
- **The reconciliation also reports:**
  - whether the categories add up;
  - updated-after-insert, split into imported versus pre-existing same-id rows;
  - audit anomalies (several import rows for one id, or an import row without a stored record).
- **The audit markdown** prints this as a table and explains that `present` counts every id found in the table, whoever wrote it.
- **Output is counts only:** no id leaves the tool. Existing audit keys are unchanged, and no production record or historical audit row is touched.

**Validator:** `validate_listening` reports `answer_out_of_range` (blocking) for a bad answer key instead of
raising, so the gate gives a clear 400.

**QA sample:** `backend/tools/track_b_qa_sample.py` generates `docs/TRACK_B_QA_SAMPLE.md` (section 8).

## 5. Files changed

| File | Change |
|---|---|
| `backend/admin_routes.py` | Archived words not publishable; reasons and CAS for reject and archive; reopen route; stricter bulk reject; id search in the queue |
| `backend/admin_content_v2.py` | Publish only from REVIEW; reopen route; same-id flag; word validation and library-aware readiness in detail; id search |
| `backend/content_pipeline/records.py` | `answer_out_of_range` instead of a crash in `validate_listening` |
| `backend/tools/content_v2_import.py` | `skip_reasons`, `reconcile_sql`, `reconcile`, reconciliation in the audit report and markdown |
| `backend/tools/track_b_qa_sample.py` | New: deterministic 25-item sample and checklist |
| `frontend/app/admin/review.tsx`, `frontend/app/admin/content.tsx` | The UI improvements above |
| `frontend/src/api/admin.ts`, `frontend/src/utils/adminReview.ts`, `frontend/src/utils/adminContentV2.ts` | API calls (`wordAudit`, `reopen`, `contentV2Reopen`, reject with a reason, queue offset); pure helpers (`reviewQuery` collection and offset, `reasonReady`, `reviewErrorText`, `auditLine`, `wordReviewLines`, `FLAG_NAMES`) |
| `backend/tests/test_track_b_review_readiness.py`, `backend/tests/test_track_b_qa_sample.py`, `backend/tests/test_content_v2_import.py`, `frontend/tests/track-b-review.test.mjs` | Tests (section 7) |
| `.github/workflows/backend-auth-tests.yml`, `frontend/package.json` | New tests and the new tool added to CI |
| `docs/TRACK_B_REVIEW_READINESS.md`, `docs/TRACK_B_QA_SAMPLE.md`, `docs/TRACK_B_OPERATIONS_RUNBOOK.md` §5 | This report, the sample, the updated editor procedure |

## 6. Database and API changes

- **Database:** none. There is no migration and no schema change. The existing status functions already support every transition used here.
- **New API endpoints:**
  - `POST /api/admin/vocabulary/{id}/reopen` `{reason}`
  - `POST /api/admin/content/{kind}/{id}/reopen` `{reason}` (listening, drills)
- **Changed behaviour:**
  - **Word publish, approve and bulk-approve:** 409 or `failed` for ARCHIVED words.
  - **Word reject and archive:** 422 without a reason; 409 on a concurrent change.
  - **Word bulk reject:** 422 without a reason; it skips PUBLISHED and ARCHIVED words, and the response gains `skipped`.
  - **v2 publish:** 409 unless the record is in REVIEW.
  - **v2 word detail:** gains `validation`; v2 word items can carry `same_id_existing_word` and `stored_differs`.
  - **Review queue:** finds an exact id.
- **Compatibility:**
  - `apps/admin-web` already sends a reason of at least 3 characters and hides Publish on archived items.
  - No caller in the repository relied on reasonless rejects or on publishing archived items.

## 7. Automated tests

**New or extended tests:**

| Test | Covers |
|---|---|
| `test_track_b_review_readiness.py` (10 tests) | Reasons and audit for reject; archived not publishable (single, approve, bulk); reopen rules and audit; CAS on reject; bulk reject scope; collection filter, paging and id search; v2 publish only from REVIEW; v2 reopen; v2 concurrent change gives 409 with nothing written; drill and listening checks block publishing; v2 id search and level filter; word preview (stored word, same-id flag and filter, validation, `RELATION_UNRESOLVED`); admin-only access |
| `test_track_b_qa_sample.py` (4 tests) | The 25-item mix, reproducibility, spread over levels and types, empty decision fields, and the committed checklist in sync with the generator |
| `test_content_v2_import.py` (3 new, 1 extended) | Skip reasons; reconciliation categories add up, with counts only; on PostgreSQL 17, a same-id earlier word is reported as `same_id_conflict_content_differs`, and its later update as `pre_existing_same_id`; the existing audit test checks the reconciliation |
| `frontend/tests/track-b-review.test.mjs` (7 tests) | Query building, reason rule, 409 text, audit lines, word preview lines, level and flag query, screen wiring |

**Existing tests still cover:**

- review filtering (`test_review_queue_filters_and_shows_quality_codes`);
- publish permissions (`test_only_administrators_can_publish`);
- gates (`test_word_that_fails_the_quality_gate_stays_in_review`, `test_admin_publish_needs_review_and_reject_needs_a_reason`);
- audit rows (`test_ready_word_publishes_with_an_audit_entry`);
- CAS on publish (`test_a_status_change_in_between_is_refused`);
- learner invisibility of drafts;
- the import regression suite (`test_import_then_rerun_and_nothing_else_changes`, `test_audit_after_import_accounts_for_every_record_and_writes_nothing`).

**CI on `e582ac8`** (the last code commit):

| Workflow | Run | Result |
|---|---|---|
| Backend tests, `test` job | [49621274695](https://github.com/vocabl/Vocabist/actions/runs/49621274695) | 1,837 passed, 0 failed, 16 skipped. The skipped tests need PostgreSQL and run in the jobs below |
| Backend tests, `postgres17` | same run | 72 passed, including the content import, backup and v2 workflow tests and the new reconciliation test |
| Backend tests, `postgres` | same run | 259 passed and 2 passed |
| Backend tests, `e2e-api`, `docker`, `powershell-5-1` | same run | passed |
| Frontend checks | [49621280124](https://github.com/vocabl/Vocabist/actions/runs/49621280124) | 426 of 426 tests; typecheck and lint clean; Expo SDK "Dependencies are up to date" |
| Admin web checks | [49621286293](https://github.com/vocabl/Vocabist/actions/runs/49621286293) | unit 25/25, UI 35/35; lint and typecheck clean; production build and smoke test passed |
| Secret scan | [49621276169](https://github.com/vocabl/Vocabist/actions/runs/49621276169), [49621289494](https://github.com/vocabl/Vocabist/actions/runs/49621289494) | passed |

The first CI run on `ee93b14` ([49620024722](https://github.com/vocabl/Vocabist/actions/runs/49620024722)) failed one new test.
It exposed problem 14, fixed in `e582ac8`; no test was weakened.

## 8. The 25-item QA sample

The sample is `docs/TRACK_B_QA_SAMPLE.md`, generated by
`python tools/track_b_qa_sample.py --seed track-b-qa-1 --out ../docs/TRACK_B_QA_SAMPLE.md`.

- **Contents:** 10 words (4 Real-world English, 3 Idioms and expressions, 3 Phrasal verbs), 8 listening exercises (one per genre) and 7 drills (one per focus), spread over A1–C2.
- **Reproducible:** each record is ranked by `sha256(seed:id)`, and strata are filled round-robin, preferring levels not yet taken. The same seed and dataset always give the same 25 ids, and a test enforces it.
- **Per item:** id, collection, content type, level, the required checks, the automated warnings, and empty decision and notes fields.
- **Warnings** come from generation flags, the NVIDIA pre-check outcome, answer-length cues, `content_v2_qa.py` heuristics, committed corrections, and the Priority-2 list in `TRACK_B_CONTENT_CORRECTIONS.md`. For example, `metaphorical-language` is in the sample and flagged there.

## 9. Human-review checklist (every record)

1. Open the record in Admin and review the **stored** record. If a word shows "Same id: an earlier word is stored", the stored word is not the Track B draft.
2. Words:
   - headword in base form;
   - correct type and part of speech;
   - accurate, simple definition;
   - a natural example that uses the word in this sense;
   - real synonyms and antonyms;
   - correct phrasal-verb details;
   - correct IPA;
   - fitting CEFR, collection and topic;
   - related words resolved or acceptable;
   - no near-duplicate.
3. Listening:
   - natural transcript;
   - one supported answer per question;
   - plausible distractors, with no length cue;
   - the right question type;
   - a fitting level;
   - transcript, questions and explanations consistent.

   No audio is stored, and generated audio is off. Review the text.
4. Drills:
   - accurate, useful target phrase;
   - correct tip, IPA and stress (expert check; every drill carries `pronunciation_detail_needs_expert_check`);
   - the right pattern or focus;
   - correct examples;
   - a fitting level.
5. Decide:
   - **Publish:** tick "I reviewed this", tap Publish…, then confirm.
   - **Reject:** a reason of at least 3 characters.
   - **Correct first:** edit the word in the Review Queue. For listening and drills, use the gated `correct` workflow, never a direct database edit.
6. Never publish from bulk without having read every selected record.

## 10. Remaining blockers and limitations

- **Human review is the blocker for publication.** None of the 2,569 records has been reviewed, and this branch reviewed none.
- **The 9 same-id words** keep their earlier content and no collection. An editor decides whether to keep, edit or reject each one. Assigning collections would be an editor change, not an import.
- **One admin role.** Any admin can review and publish. A separate reviewer role or a second-reviewer rule would be a new design decision.
- **apps/admin-web has no listening or drill pages.** Review them in the mobile admin app.
- **Edit audit rows store field names, not old and new values.** Corrections made through the gated workflow store both.
- **Some updates write no audit row:** relation back-fill, audio caching and "regenerate field" change `updated_at` without one (see the earlier investigation of `expedient`, `really` and `yes`).
- **Frontend checks run only in CI:** typecheck and lint need the CI install, because this sandbox cannot install npm packages. The frontend workflow is not triggered by pull requests, so it is dispatched manually.
- **Not done yet:** this branch is not merged or deployed. The production API still runs the code deployed before it.

## 11. Production safety confirmation

- **Production was not accessed.** No connection was made to the production Supabase project or the production API.
- **Nothing was run against production:** no SQL, import, migration, rollback or backup.
- **No content was changed:** no record was created, changed, approved, rejected or published.
- **No secrets were used.** The audio architecture and the TTS setting are unchanged.
