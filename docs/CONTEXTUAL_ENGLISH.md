# Contextual English (real-world scenarios)

Code: `backend/scenarios.py` (content model, publish gate, learner view, scoring), `backend/scenario_content.py`
(curated content). Table: `scenarios` (migration 022). Screens: `app/scenarios/index.tsx` and
`app/scenarios/[id].tsx`; the editor screen is `app/admin/scenarios.tsx`.

## Content model

Each scenario has:
- `category`: everyday, workplace, meetings, presentations, travel, shopping, social, education,
  reading_writing, correspondence, problem_solving or technology.
- `level`: A1 to C2.
- `objective`, `context` and a short `dialogue`.
- `questions`.
- `vocabulary` notes, which link to published dictionary words when they exist.
- `key_expressions`.
- `regional_notes`, labelled american / british / canadian / australian / international.
- An optional `writing_task`.

Question types are tied to the situation: most natural expression, complete the conversation, replace the awkward
word, fix the inappropriate expression, formal or informal, right word partner, meaning in context.

## Curated scenarios (9)

| id | level | category |
|---|---|---|
| returning-an-item | A2 | shopping |
| a-delayed-train | B1 | travel |
| rescheduling-a-meeting | B1 | meetings |
| asking-for-an-extension | B1 | education |
| small-talk-at-an-event | B1 | social |
| fixing-a-login-problem | B1 | technology |
| following-up-by-email | B2 | correspondence |
| giving-feedback-to-a-colleague | B2 | workplace |
| presenting-results | C1 | presentations |

- Written by hand for Vocabist; none is AI-generated. International settings, with no country assumptions.
- Regional differences are labelled (zip/zipper, "Cheers", sign in/log in).
- The correct option position varies (rotated deterministically). The test checks that no position holds 50 %
  or more of the answers.
- Writing tasks that use a published word (candid, concise, eloquent, prudent) link to that word's sentence
  feedback.

## Publish gate (`readiness`)

Blocking problems:
- invalid id, category or level;
- missing title, objective or context;
- malformed dialogue or questions (2–4 different options, a valid answer index, an explanation);
- fewer than 4 questions or fewer than 3 question types;
- vocabulary or key expressions that do not appear in the text;
- malformed regional notes or writing task;
- non-English characters;
- `AI_GENERATED` without "I reviewed this".

Warnings: no vocabulary notes, no writing task.

## Editorial workflow

1. Admin: `POST /api/admin/scenarios/import-curated` inserts missing curated scenarios as **REVIEW**. It never
   overwrites and never publishes.
2. An editor reads each scenario, with its answers and explanations, in Admin, then Scenarios.
3. `POST /api/admin/scenarios/{id}/publish` runs the gate again. `set_scenario_status` changes the status and
   writes an audit row (`content_audit_log`, `scenario:<id>`) in one transaction and records the reviewer.
4. `POST /api/admin/scenarios/{id}/archive` removes it from learners.

## Learners

| Endpoint | Behaviour |
|---|---|
| `GET /api/scenarios` | published only, ordered: not done, the learner's goal categories, closest level |
| `GET /api/scenarios/{id}` | no answers, no explanations, no editorial fields |
| `POST /api/scenarios/{id}/check` `{answers}` | scored on the server; logs `scenario_completed`; no XP, no word progress |

- AI-generated scenarios are not produced by the app today. Any future AI scenario must be stored as
  `AI_GENERATED` and pass the same gate with a human review.

## Tests

`tests/test_scenarios.py` (curated content passes, varied answers, the gate blocks bad content, the learner view hides
answers, scoring), `tests/test_paths_api.py::test_scenarios_need_review_before_learners_see_them`,
`tests/test_pg_learning_paths.py::test_scenario_status_and_audit`.
