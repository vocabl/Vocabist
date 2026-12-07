# Personal learning paths

Pure logic: `backend/learning_paths.py`. Storage: table `learning_paths` (migration 022).
Screens: `app/paths/index.tsx`, `app/paths/[id].tsx`.

## Goals

The path goals are the existing preference goals (`preferences.LEARNING_GOALS`): `everyday`, `speaking`,
`professional`, `career`, `study_abroad`, `academic`, `reading`, `writing`, `proficiency_test`.
- Learners select, edit and remove goals in Preferences, as before.
- Goals are independent of country, interface language and English variant.
- The paths screen lists the learner's own goals first.

## Building a path (`build_path`)

Inputs: the goal, the profile (level, exam), published words, the learner's progress and saved words, published
articles and scenarios, and finished articles and scenarios.

- **Words.** Published words in the goal's topics, or the exam list for `proficiency_test`.
  - Mastered words are left out.
  - Order: words the learner started but has not mastered come first, then saved words, then new words. New words at
    or one level above the learner come before others.
  - At most 12 words; at least 3 are required, otherwise 409.
  - If the goal's topics have fewer than 3 unmastered words, other topics are included and the path says so.
- **Stages.**
  - learn: up to two sets of 6 words.
  - partners: needs 2 or more words with a usable collocation; uses the `collocation` question.
  - scenario: a published scenario in the goal's categories.
  - read: a published article on the goal's topics, unread and closest in level first.
  - use: only for production goals; write sentences with 3 words.
  - review: all path words.
- **Personalisation notes** are stored with the path and shown under "Why this path fits you". For example:
  "Includes 2 words you started but have not mastered", "Leaves out 5 words you have already mastered".

## AI Gateway

- When `use_ai` is true (the default), the existing gateway (`Task.AI_COACH`) may rewrite only the title, the
  description and each stage's "why" line.
- `validate_ai_texts` accepts exactly those keys and needs a line for every stage. Control characters and `<>` are
  removed and lengths are capped.
- Any extra keys, such as word lists, are ignored. Word ids always come from the rules above.
- On any AI error, invalid output or timeout, the rule-based copy is kept (`generator: "rules"`).
- AI never selects, invents or publishes vocabulary. No new provider was added.

## Progress and completion (server-authoritative)

`evaluate` derives every stage's state on each request from existing data:

| Stage | Done when |
|---|---|
| learn, custom | each word answered correctly at least once (`times_correct > 0`) |
| partners | each word has context evidence (`skills.context > 0`) or is MASTERED |
| scenario | a `scenario_completed` event for it |
| read | an `article_completed` event for it |
| use | a `sentence_written` event with `uses_word` for each word |
| review | each word RECALLING or MASTERED |

- The client never reports completion; `POST /paths/{id}/status` accepts only active, paused and abandoned.
- When every available stage is done, the server sets `completed` once and logs `learning_path_completed`.
- Paths award no XP and never write progress. Practice inside a path uses the normal answer endpoint (atomic
  answer, XP and FSRS-6).
- Words or content that are no longer published leave the view; a stage with nothing left is `unavailable`.

## API

| Endpoint | Purpose |
|---|---|
| `GET /api/paths` | the learner's paths, the active id, the goals; `available: false` without migration 022 |
| `POST /api/paths` `{goal, request_id, use_ai}` | create and make active; the same `request_id` returns the same path |
| `GET /api/paths/{id}` | full view: stages, words with states, next activity, review due, time left |
| `POST /api/paths/{id}/status` `{status}` | pause, resume (pauses the other active path) or abandon |
| `POST /api/paths/{id}/words` `{word_id}` | add a published word to "Words you added" (optimistic `revision` check) |
| `POST /api/practice/start?source=path&ref=<id>[:<stage>]` | practise a stage, unfinished words first, in the stage's mode |

## Integrity

- **Retries.** `create_learning_path` is idempotent on `(user_id, request_id)` (unique index). The app keeps the
  same request id until the request succeeds.
- **Several devices.** A per-learner advisory lock plus a partial unique index allow only one active path.
  The PostgreSQL test runs 8 concurrent creates.
- **Ownership.** Every query filters by `user_id`; another learner's path returns 404.
- **Final states.** Completed and abandoned paths cannot change.
- **Rate limit.** 10 new paths per learner per day.
- **Daily allowance.** New words from a path count against today's new-word allowance (`cap_new_words`).
- **Abandoning or switching** a path keeps all word progress (tested).

## Tests

- `tests/test_learning_paths.py` (pure).
- `tests/test_paths_api.py` (API: idempotency, one active path, status changes, derived completion logged once,
  ownership, published-only, path practice, AI validation, Home).
- `tests/test_pg_learning_paths.py` (PostgreSQL: constraints, RLS, grants, retries, concurrency, final states,
  cascade on user deletion).
- `frontend/tests/phase5.test.mjs`.
