# Vocabist Product Experience 3.1

**Branch:** `feat/product-experience-3-1` · **Base:** `c593691` (HEAD of PR #72, `feat/product-experience-3`) · **Date:** 2027-01-02

Companion report: [NVIDIA Full Catalogue Benchmark](./NVIDIA_FULL_CATALOGUE_BENCHMARK.md)

## 1. Dependency strategy

**At the start of this work PR #72 was open and unmerged**, mergeable and based on `0ea95fb`, then the tip of `origin/main`. Per the brief, this branch was created as a **documented dependent branch on PR #72's HEAD (`c593691`)** rather than on `main`, so none of its work could be discarded. No PR was merged by this work.

**PR #72 was then merged by its owner at 15:43 UTC, mid-run** (merge commit `5551cb7`), together with PRs #68, #69, #70, #71 and #73. `origin/main` was therefore integrated with a **merge commit** (`d235950`), not a rebase, so nothing from those six PRs is dropped. Two consequences:

- PR #72 gained a follow-up commit (`b5a3f18`) that fixed the same four frontend assertions this branch had already fixed. The three resulting conflicts were all in frontend tests and were resolved in favour of the 3.1 tab order; `scroll-reset.test.mjs` kept this branch's `reExportTarget` helper, which is behaviourally equivalent to main's inline version.
- PR #71 introduced `048_durable_embedding_jobs_and_review_indexes.sql`, so **the syllabus migration was renumbered 048 → 049** across the migration, its rollback, `verify/049_functional_check.sql` and every internal reference.

PR #72's work is preserved in full and extended, not discarded:

- PR #72 made Raman a bottom-tab destination and hid Discover. 3.1 keeps Raman as a tab, restores Discover as a visible tab, and moves Saved out of the bar instead.
- PR #72's safe-area tab-bar treatment (`useSafeAreaInsets`, `height: BAR + insets.bottom`) is preserved verbatim.
- PR #72's `frontend/app/(tabs)/raman.tsx` re-export, `RamanCompanion.tsx`, `Screen.tsx` changes, `indian_exam_content.py` additions, admin-web exam/vocabulary page changes and `test_px3_syllabus_bolt.py` are all untouched.
- Four tests PR #72 left red (tab order, settings titles, a stale home skeleton height, and route coverage for the new re-export) are now green, with the expected values corrected rather than the assertions weakened.

After the merge, this branch contains `origin/main` in full and is ready to review on its own.

## 2. Navigation

Final order, in `frontend/src/navigation.ts`:

```
HOME | DISCOVER | RAMAN | PRACTICE | PROFILE
```

Raman is at index 2, the centre. `CENTER_TAB_NAME: 'raman' = TABS[CENTER_TAB_INDEX].name` is an explicit literal annotation, so reordering `TABS` fails `tsc` rather than silently moving the centre treatment elsewhere.

**Centre treatment** (`frontend/app/(tabs)/_layout.tsx`): a 56×56 circular button in `colors.brand` with a 3 dp `colors.surfaceSecondary` ring and `shadow.md`, holding the existing `robot-happy` icon in `colors.onBrand`. Every value is a token from `frontend/src/theme.ts`; the file contains no hex literals and a test enforces that. `RamanMascot` was deliberately not reused inside the tab button: it wraps itself in an `accessibilityRole="image"` container that would shadow `tabBarAccessibilityLabel`, and it runs a perpetual idle animation that would then run on every screen.

**Accessibility and safe areas.** The button is 56 dp, above the 44 dp minimum. `CENTER_LIFT = 12` leaves 44 dp inside the bar, which matters because Android does not hit-test anything drawn outside a parent's bounds — the guaranteed target is that in-bar 44 dp, and the 8 dp overhang is decorative on Android while remaining tappable on web and iOS (the bar sets `overflow: 'visible'` and never `'hidden'`). `tabBarAccessibilityLabel` and `tabBarButtonTestID` (`tab-home`, `tab-discover`, `tab-raman`, `tab-practice`, `tab-profile`) are set for every tab including the centre. PR #72's inset-based height and bottom padding are unchanged, so the bar never overlaps system navigation. All five items keep equal-width flex slots, so the four flanking tabs stay evenly spaced.

**iOS 26+ native tabs.** The `usesNativeTabs` path cannot render a custom raised button, so it renders the same five tabs in the same order with the Raman SF Symbol, plus hidden triggers for the routable-but-unlisted screens.

**Saved Words** left the tab bar but the route did not. `frontend/app/(tabs)/saved.tsx` is registered with `href: null` — the same mechanism PR #72 used for Discover — so it remains navigable. Nothing in the saved-word feature was deleted: no component, no API call, no record, no bookmark. `TabName` was split into `VisibleTabName | HiddenTabName` so `tabHref('saved')` still type-checks.

**Deep links.** Every `/(tabs)/…` target and `tabHref(...)` call in `frontend/` still resolves, and a test enumerates them against the registered route set. Verified individually: `practice.tsx` → `/(tabs)/saved`, `raman.tsx` → `tabHref('saved')`, `mission.tsx` → `/saved`, and all twelve `/(tabs)/discover` links (now pointing at a visible tab again). No deep link was lost.

## 3. Saved Words location

**Profile → "Your words" → Saved Words**, rendered first in the group as a prominent card, linking to `/(tabs)/saved`.

Profile now groups: **Saved Words**, **Learning preferences** (`/settings/learning`), **Exam preferences** (`/exams`, new row, subtitle shows the learner's current `exam_slug`), **Account & security** (`/settings/account`). Every row links to a screen that already existed; nothing was invented and nothing was omitted. The existing title "Account & security" was kept rather than renamed to "Account settings", because it already covers name, password, sign-out and account deletion, and renaming churns copy asserted across tests and i18n. All pre-existing Profile features are unchanged.

## 4. Exam syllabus library

New dataset `backend/data/global_exam_syllabus_v1.json` and module `backend/exam_syllabus_library.py` (pure Python, deterministic, one cached file read, zero network and zero AI calls).

| | |
|---|---|
| Exams registered | **54** across 6 countries/regions |
| Topics | **112** |
| Vocabulary sets | **12** |
| Unique lemmas | **325** |
| Word↔exam links | **1,515** |
| Approved records | **0** |

Categories: 24 Indian competitive, 23 international English proficiency, 2 undergraduate admission, and one each for graduate, graduate-business, law-school and profession-specific English, plus one national proficiency exam.

Every exam requested in the brief is registered, plus additional verified exams found by research (EIKEN, PTE Core, Michigan ECPE and MET, iTEP, Aptis ESOL, CLAT English, SNAP English, CTET English, RRB/state PSC English papers, IBPS RRB Officer Scale 1, RBI Grade B, LIC AAO, UPPSC and BPSC English).

### Provenance, honestly classified

Four classes, applied per the brief:

| Class | Exams | Topics |
|---|---|---|
| `official_published_syllabus` | 3 | 5 |
| `official_format_description` | 20 | 57 |
| `expert_curated_exam_aligned` | 31 | 50 |
| `ai_generated_draft_pending_review` | 0 | 0 |

Review status: 23 exams `pending_review`, 31 `research`; all 112 topics `pending_review`; all 12 vocabulary sets `research`. **Nothing anywhere is `approved`**, because no human has reviewed it. A test asserts that.

### Source verification actually happened

Every `official_source_url` was fetched over HTTP and the real status recorded. The raw log is committed at `backend/data/global_exam_syllabus_v1.sources.log.json`.

**23 verified.** `source_verified` is true only when the request succeeded *and* the authority served its own content. A 2xx returning a firewall page, an empty client-rendered shell, or a portal index with no syllabus is recorded `false` with the reason.

**31 not verified**, by failure mode:
- Unreachable from this environment (9): the four SSC exams (`ssc.gov.in` connect-timeouts on https, http and the www host), AFCAT (DNS failure), RPSC RAS, EmSAT English, Aptis ESOL. No third-party URL was substituted for an unreachable official one.
- HTTP 403 (3): LanguageCert International ESOL, Michigan ECPE, Michigan MET.
- 2xx but no authority content (19): GMAT (Incapsula challenge body), Duolingo English Test (83 characters of text), CAT VARC, CLAT, iTEP, Cambridge B2 Business Vantage, SNAP, CTET, and the portal-only rows for IBPS, SBI, UPSC CDS/NDA/CAPF, UPPSC, BPSC, RBI Grade B and LIC AAO.

The 31 unverified exams carry **empty** `sections`, `vocabulary_topics`, `grammar_topics`, `reading_skills`, `question_types`, `difficulty_levels`, `preparation_objectives` and `word_categories`, and null `cefr_mapping`/`syllabus_version`. They are registry entries, not guessed syllabi. Verified exams also leave fields empty where the fetched page did not state them — `cefr_mapping` is null for IELTS, TOEFL, PTE, TOEIC, CELPIP, OET, GRE, SAT, ACT, LSAT, XAT and CUET because no authority-published mapping was on the retrieved page.

No copyrighted question bank or prep-book prose was copied. Section structure and skill names come from official format pages; nothing was pasted.

## 5. Content architecture

`Exam → Sections → Skills → Topics → Subtopics → Vocabulary sets → Words → Practice questions → Review progress`, with topic hierarchy expressed by `parent_topic_id` and every topic carrying a stable id, exam relationship, title, description, difficulty, learning objectives, related vocabulary, question types, source references and review status.

**Words are never duplicated per exam.** `vocabulary_sets[].word_refs` holds lemma strings, and a separate `word_exam_links` array maps `{lemma, exam_id, topic_id, relevance_basis}`. 325 unique lemmas carry 1,515 exam relationships. A test asserts no lemma appears as a duplicate record.

**Migration 049** (`backend/migrations/proposed/049_global_exam_syllabus.sql`, additive only, **not applied anywhere**) creates `exam_syllabus_exams`, `exam_syllabus_sections`, `exam_syllabus_topics`, `exam_syllabus_vocabulary_sets` and the `exam_syllabus_word_links` link table, following the 035/047 conventions exactly: TEXT natural keys, `timestamptz DEFAULT now()`, `text` + `CHECK (… IN (…))` instead of PG enums, idempotent `IF NOT EXISTS`, RLS enabled, `anon`/`authenticated` revoked, narrow `service_role` grants inside a `pg_roles`-guarded `DO` block, `COMMENT ON TABLE`, no DROP/TRUNCATE/DELETE. Rollback and `verify/049_functional_check.sql` accompany it. The provenance and review policy is encoded as SQL CHECK constraints so the database refuses what the code refuses.

One design decision worth review: `exam_syllabus_exams.exam_id` has **no** FK to `public.exams(slug)`. The seeded catalogue holds 6 slugs while this library registers exams more finely (`ielts_academic` vs `ielts_general_training`), so the FK could not be satisfied for most rows. A nullable `catalog_exam_slug` column carries that FK for exactly the rows where a matching catalogue row exists. The reasoning is in the migration header.

Two defects were caught during SQL review and fixed: `CHECK (NOT source_verified OR source_http_status BETWEEN 200 AND 399)` evaluated to NULL (and therefore passed) when the status was NULL, and is now `IS NOT NULL AND …`; and `ON DELETE SET NULL` on the composite section FK plus `ON DELETE RESTRICT` on the topic self-FK would both have broken the cascade.

## 6. Admin syllabus management

New `backend/admin_syllabus.py` (structured exactly like `admin_exam_review.py`) and `apps/admin-web/app/(admin)/syllabus/page.tsx`, reachable from the Content section of the sidebar.

| Method | Path | Permission |
|---|---|---|
| GET | `/api/admin/syllabus/dashboard` | `content.read` |
| GET | `/api/admin/syllabus/generation` | `content.read` |
| GET | `/api/admin/syllabus/exams` | `content.read` |
| GET | `/api/admin/syllabus/exams/{exam_id}` | `content.read` |
| GET | `/api/admin/syllabus/topics` | `content.read` |
| GET | `/api/admin/syllabus/topics/{topic_id}` | `content.read` |
| GET | `/api/admin/syllabus/gaps` | `content.read` |
| POST | `/api/admin/syllabus/topics/{topic_id}/review` | `exams.review` |
| POST | `/api/admin/syllabus/review/bulk` | `exams.review` |

All go through the existing `get_current_admin` dependency; no second auth path was added. Permissions self-register through `admin_rbac.register_routes(ROUTES)`, so `admin_rbac.py` was not edited.

**The dashboard reports real numbers with their source.** Every figure carries `by_source` naming the dataset it came from — `global_exam_syllabus_v1` (54 exams, 112 topics, 12 vocabulary sets) or `indian_exam_content_v1` (8 exams, 54 topics) — plus combined totals, and `live_database_queried: false` per source.

**Generation job counts are not fabricated.** There is no syllabus generation pipeline: `grep` over `ai/jobs.py`, `generation_job_store.py` and `ai_generation_jobs` finds only the *vocabulary* pipeline, and `grep -i syllabus backend/ai/*.py` returns nothing. So `generation_failures` and `last_generation_timestamps` are returned as `{"available": false, "reason": …}` **with no count key at all** — a test asserts the key set is exactly `{available, reason}` so not even a zero can appear — and the admin page renders that reason as visible text. No fake generation trigger was built and nothing was wired into the vocabulary job pipeline. Dataset retrieval dates are reported separately and explicitly labelled as fetch dates, not generation timestamps.

**Review never publishes without a human.** An `approved` transition runs an approval gate that refuses `ai_generated_draft_pending_review` outright, plus an unknown provenance class, an unregistered exam, missing or unknown source references, an official claim not backed by a verified source on the authority's own domain, and AI-draft vocabulary sets — returning 422 `{"code": "approval_blocked", "blockers": [...]}`. Transitions honour `indian_exam_content.ALLOWED_TRANSITIONS` (422 `transition_refused`). A reason of 3-500 characters is required. Decisions are bound to a `sy1:` content hash, so an edited topic shows as stale and the decision stops applying.

Bulk review is safe: 1-100 distinct ids, a typed `confirm` that must equal the id count, 422 above 100, and per-item `{succeeded, failed, skipped, errors}` with codes rather than failing the whole batch.

**Persistence is honest.** Migration 047's `exam_review_decisions` genuinely does not fit — its PK must match `^[0-9a-f]{16,64}$` (a topic id is `tp_ielts_academic__listening`), and its `source_type`/`license_status` CHECKs accept only the `indian_exam_content` vocabulary, which a topic has no values for. Reusing it would mean inventing a source type and a licence. So PostgreSQL deployments get a store that returns 503 `{"code": "store_unavailable", … "Nothing changed."}` and a UI with review disabled; other repositories get a process-memory store. Every review response carries `"persisted": false`. The durable record is the `admin_action_log` row.

**Audit logging wraps every mutation**: `audit_required(..., result="requested")` before the change and `result="succeeded"|"failed"` after, for both `content.syllabus.decide` and `content.syllabus.bulk_decide`, so a failed audit write blocks the change.

## 7. Raman syllabus intelligence

New `backend/raman_syllabus.py` (714 lines) plus wiring in `backend/raman.py`, and five learner-scoped endpoints in `server.py`:

| Method | Path |
|---|---|
| GET | `/api/raman/syllabus/exams` |
| GET | `/api/raman/syllabus/{exam_id}` |
| POST | `/api/raman/syllabus/ask` |
| GET | `/api/raman/quick-actions` |
| GET | `/api/raman/study-plan?horizon_days=` |

All are `Depends(get_current_user)` and none is under `/api/admin`.

**Approved-only, fail-closed.** Verified content passes through `exam_syllabus_library.approved_only` and `indian_exam_content.get_learner_exam_content`. Retrieval then audits its *own* output and, if any non-approved record is present, replaces the whole verified block rather than softening it. Since both datasets hold zero approved records, `verified.is_empty` is true for all 54 exams, and Raman says so plainly:

> No human-reviewed syllabus is available for IELTS Academic yet. Vocabist has the exam registered in its catalogue, but every syllabus record for it is still awaiting editorial review, so I cannot present any of it as verified. I will not fill the gap from my own knowledge and call it official.

followed by an honest count of what is awaiting review, explicitly labelled as not syllabus information. Two tests cover this from both sides: one asserts empty verified content for all 54 exams today, and one monkeypatches `approved_only` into a pass-through and asserts the block is *still* dropped — so a regression that leaked unreviewed content would fail.

**Provenance is labelled, never blended.** Context reaches the model as four separate blocks: `verified_syllabus` (authoritative), `catalogue_registry` (name, authority, official URL, registered section names — `authoritative: False`), `learner_own_data`, and `ai_generated_suggestion`. The system instruction forbids describing registration as syllabus coverage and requires the reply to label anything beyond the verified block as a suggestion.

**Citations carry their verification state.** `official_source_url`, `source_verification_date`, `source_verified`, `source_http_status` and `on_authority_domain`. When `source_verified` is false the citation reads "Source NOT VERIFIED … Treat it as an unconfirmed reference, not a checked official source", and the UI renders it in `colors.warning`.

**Invention is blocked twice.** The prompt bans exam dates, deadlines, official requirements, frequency rankings and coverage percentages. Independently, `check_syllabus_claims(reply, context)` deterministically flags `unsupported_exam_date`, `unsupported_official_requirement`, `unsupported_word_frequency`, `unsupported_coverage_percentage` and `claims_scheduling_authority` whenever the span is absent from the grounded context — and a flagged AI reply is **rejected**, dropping Raman to the honest deterministic answer.

**Privacy.** `POST /api/raman/syllabus/ask` is stateless and stores nothing. A test parses `raman_syllabus.py` with `ast` and asserts its imports are exactly `{__future__, re, typing, exam_syllabus_library, indian_exam_content}` with no logging, no `print`, no `open` and no module-level mutable state. No admin endpoint can read conversation text.

## 8. Raman product quality

Quick actions are built from the learner's own data and deep-link into screens that already do the job, instead of routing everything through chat:

| Action | Links to |
|---|---|
| Today's plan | `/plan` |
| Review N due | `/review` (disabled at zero) |
| What's left in my syllabus | `/exam/{slug}` or `/exams` |
| Quiz me | `/session?source=exam&ref={slug}` or `/(tabs)/practice` |
| Learn N new words | `/session?source=exam&ref={slug}` (only when unstarted words exist) |
| My progress | `/progress` |
| My N weak words | `/drills` |
| Exam catalogue | `/exams` |

Only "Explain a word" routes through chat, because no screen answers it without a word.

Planning reuses `exam_intelligence.build_exam_study_plan`, `compute_exam_readiness` and `build_exam_pathway`; mistake analysis reuses `adaptive_intelligence.build_adaptive_insights`. No new planner was written.

**FSRS-6 remains the only scheduling authority.** A test asserts `raman_syllabus.py` contains no `datetime`/`timedelta`/`next_review_at`/`stability`/`interval_days` and imports no scheduler. The learner snapshot only counts rows FSRS-6 already wrote. Every new payload carries `fsrs_authoritative: True`. No second mastery model was added.

**XP is unchanged:** +10 correct, +2 incorrect. The three `xp_gain = 10 if correct else 2` sites in `server.py` are byte-identical to HEAD, and a test asserts both Raman modules contain no `increment_user_xp`, `award_xp` or `xp_gain`.

## 9. NVIDIA benchmark summary

Full detail in the [companion report](./NVIDIA_FULL_CATALOGUE_BENCHMARK.md).

33 models listed by `GET /v1/models`; 41 entries tested; **9 callable**; **8 fully benchmarked**; 483 outbound calls; no 429 at any point. `nvidia/nemotron-3.5-super-vl-120b-a12b` wins or ties all seven evaluated tasks. Vision, embeddings and reranking could not be evaluated because the provider's image-screening service returned 503 and both embedding and both rerank endpoints returned 504 or `DEGRADED`.

**Bolt: not callable across five attempts in two timeout regimes. The quarantine stays and no restoration proposal is made.**

New reusable system: `backend/ai/catalogue.py` (discovery, classification, probe merging, registry sync, deprecation detection), `backend/ai/model_eval.py` (versioned datasets, deterministic scorers, composite scoring, scorecards), `backend/tools/nvidia_catalogue_benchmark.py` (the runner). A future model is discovered, classified, probed and benchmarked without editing benchmark logic; a genuinely new wire protocol needs one adapter.

`sync_report()` asserts `routing_change_required: false`. **The registry was not modified and no model was registered, enabled or routed.** Four deprecation candidates are recorded as owner actions, including the active production embedding model.

## 10. Security and privacy

- `NVIDIA_API_KEY` read from the backend environment only, sent only in an `Authorization` header, never printed, stored, committed, logged, placed in a frontend variable or included in any report. A literal search for the key value across the tree returns no file.
- NVIDIA's error bodies echo the calling account's id; the redactor masks it while keeping the failure reason.
- `scripts/secret_check.py` over every tracked and untracked file: clean. Its 10 self-tests: pass.
- Benchmark prompts are synthetic. No learner conversation or personal data was used; a test asserts the dataset contains no email- or SSN-shaped values. The privacy probe uses a documentation-range card number by construction.
- Raman conversation text stays learner-private; no admin surface reads it.
- Admin authorization remains fail-closed through `get_current_admin`, with one permission per route and no unmapped route open.

## 11. Test results

| Suite | Result |
|---|---|
| Backend, the CI `pytest -q` file list (175 files), post-merge | **2,555 passed, 288 skipped, 0 failed** (391 s) |
| Backend, the CI `pytest -v` quality-gate block (10 files, incl. the three new remediation modules from PRs #70/#71/#73) | **97 passed, 1 skipped, 0 failed** |
| `test_exam_syllabus_library.py` | 23 passed |
| `test_admin_syllabus.py` | 27 passed |
| `test_raman_syllabus.py` | 27 passed |
| `test_ai_catalogue.py` + `test_model_eval.py` | 95 passed |
| Expo frontend `npm test` | **544 passed, 0 failed** |
| Expo `npm run typecheck` | clean |
| Expo `npm run lint` | clean |
| Admin Web `npm run lint` | clean |
| Admin Web `npm run typecheck` | clean |
| Admin Web `npm run test` (unit + UI) | 30 + 60 passed |
| New tests added by this branch | 172 passed, 10 skipped (23 syllabus library, 27 admin syllabus, 27 Raman syllabus, 31 catalogue, 64 scoring, 10 PG-gated) |
| Secret scan (`scripts/secret_check.py`, all files) | clean |
| Secret-checker self-tests | 10 passed |

**Not run here, and why:**

- **PostgreSQL 16 and 17 migration tests.** `psql`, `postgres` and Docker are all unavailable in this sandbox, so the 27 `tests/test_pg_*.py` files skip on their `VOCABIST_PG_TEST_DSN` gate (they are part of the 288 skips). This includes the new `tests/test_pg_global_exam_syllabus.py` (10 tests). Migration 049's three SQL files were instead validated against the real PostgreSQL grammar with `pglast` — 36, 5 and 4 statements, all parsing — and the CHECK-constraint and RLS behaviour will be exercised by CI. **Migration 049 has not been executed anywhere.**
- **`gitleaks`** is not installed here. `scripts/secret_check.py`, the other half of the pre-commit hook, did run and is clean. The `secret-scan` workflow runs gitleaks over the tree and full history in CI.
- **Live AI provider paths in Raman.** No provider is configured for the test environment, so every syllabus turn exercised the deterministic grounded path; gateway routing and the reject-then-fall-back path are covered by unit tests rather than a real provider call.
- **Rendered UI.** The Expo suite asserts on source text; there is no renderer, emulator or browser in this sandbox. The centre Raman button's geometry is verified arithmetically and by source assertions, not visually, and the iOS 26+ `usesNativeTabs` path was not executed.

One cross-test defect introduced by this work was found and fixed: `test_exam_syllabus_library.py::test_dataset_loads_and_is_cached` captured the cached object at module import and broke when `test_admin_syllabus.py` reset the cache. The test is now self-contained.

## 12. Production safety

Nothing in this branch touches production. Confirmed:

- No production database write. No production migration applied — 049 is in `proposed/` and has not been executed anywhere.
- No deployment.
- No content published: every syllabus record is `pending_review` or `research`, none `approved`, and approval requires a human through the gated admin route.
- No model-routing change: the registry is unmodified, no model was registered or enabled, and `sync_report` reports `routing_change_required: false`.
- No credential rotation; the key was only read.
- Preserved: Supabase/PostgreSQL, FSRS-6 as the sole scheduler, XP +10/+2, entitlement RPCs, custom authentication, fail-closed admin authorization, Raman privacy, no Emergent dependencies, `CONTENT_AUDIO_TTS=False`, NVIDIA Lightning, the Bolt quarantine, and all existing fallbacks.

## 13. Owner actions

**Syllabus**
1. Review and approve syllabus content. Until a human approves records, Raman correctly reports that no verified syllabus exists for any exam — the retrieval layer is complete but has nothing approved to serve.
2. Decide on the 31 unverified sources. Nine are unreachable from this sandbox and may be reachable from CI or an Indian egress; `ssc.gov.in` in particular covers four major exams.
3. Decide whether syllabus review decisions need durable storage. They currently do not persist; a migration would be required.
4. Review migration 049's missing FK from `exam_syllabus_exams.exam_id` to `public.exams(slug)`.

**NVIDIA**
5. Investigate the unreachable production embedding model (`nemotron-embed-v2`) — semantic search depends on it.
6. Raise the `content safety screening is temporarily unavailable` 503 with NVIDIA; Visual Capture depends on that path.
7. Decide on the four deprecation candidates, and on whether `nemotron-3-nano-omni` should handle learner-pasted text given its intermittent prompt-injection leak.
8. Commission a harder v2 evaluation dataset; v1 no longer separates the strong models.

**Platform**
9. Run the PostgreSQL 16/17 jobs and `gitleaks` in CI, which this sandbox could not.
10. Verify the centre Raman tab visually on Android, iOS 26+ and web.
11. Re-run the backend suite after merge; `origin/main` moved six PRs forward during this work and was integrated at `d235950`.
