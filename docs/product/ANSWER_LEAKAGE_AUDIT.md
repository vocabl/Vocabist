# Answer leakage in practice questions: audit and fix

Reported on a physical Android phone: for the word "social",

- **Meaning:** "What does 'social' mean?", where the right option was "Social describes people meeting,
  living, or working together." It was the only option that repeated "social".
- **Find the word:** "Which word means: Social describes people meeting, living, or working
  together?" with the options equal, exclusive, federal, social.

The fix is in the commit that adds this report (pushed with `[skip render]`, not deployed). Production data
was not read or changed.

## Root cause

Every vocabulary question is built on the server by `backend/practice_engine.py` from the stored
word record. That covers new-word sessions, reviews, Smart Review, learning paths, listening, the
daily plan and practice by topic, exam or list. No question comes from AI at question time. Stored
sessions keep a snapshot of the items they started with.

The engine put the stored definition (`simple_definition`, else the first meaning) into questions
as written:

- as the stem of find-the-word, spelling and true/false questions;
- as the right option of meaning, meaning-in-context and type-the-meaning questions;
- as wrong options for other words.

Nothing checked whether a definition named its own word. AI-drafted definitions often start with the
word itself ("A class is…", "To study means…", "Social describes…"). So:

- the stem gave away the answer;
- the right option was the one repeating the asked word;
- a wrong option named its own word, which ruled it out.

Two smaller problems belong to the same class:

- **Instruction wording.** The fixed wording of some questions contains the answer when the target
  is "choose", "listen", "mean" or similar ("Listen, then choose the word you hear." for "choose").
- **"Which sentence uses X correctly?"** Wrong sentences were picked so that they did not contain X,
  so the only sentence with X was always the right one. This mode is not chosen by the adaptive
  engine; it is reachable only when a session asks for it explicitly.

The phone showed what the server sent: the app does not change question text. The app renders the
prompt, the options, and a hint for typed answers. Explanations and per-option notes appear only
after answering, and the server strips them from stored sessions before answering.

## Rules now enforced (`backend/answer_leak.py`)

**Matching.** Token-aware, case-insensitive and punctuation-aware. A match is one of:

- the word itself;
- an inflection (studies, studied, children, went);
- a common derivation (socially, socialize, happiness);
- for derived words, their root (unhappy → happy, carefully → careful, teacher → teach);
- part of a hyphenated word;
- a multiword expression with an inflected first word ("looked after"), or a two-word phrasal verb
  with up to two words in between ("put the meeting off").

Unrelated words are not matched: art/article, can/canal, car/carpet, social/society.

**Definitions used in questions** (`question_definition`):

- the first stored definition that does not name the word: simple definition, then each meaning's
  definition (same part of speech first), then the easy meaning and the detailed definition;
- a definition that names the word only at its start is rewritten safely, and the rewrite is checked
  again:

| Pattern | Becomes |
|---|---|
| "X describes …" | "used to describe …" |
| "X means …" / "X refers to …" | "…" |
| "A/An/The X is a …" | "a …" |
| "To X something is to …" | "to …" |
| "X: …" | "…" |

- if no form is safe, the word gets no definition-based question.

**Every built question** (`check_question`) is rejected when:

- a question whose answer is the word shows the word, or a form of it, in the stem or hint;
- in a meaning question, the right option names the word, especially when it is the only one;
- a true/false statement's definition names the word;
- the right answer is printed in the stem;
- a wrong option is a form of the answer ("socially" for "social").

**The engine also:**

- never uses a wrong option whose definition names the target, and never offers a form of the target
  as a wrong answer;
- picks a fill-the-blank sentence with no other form of the word left in it;
- words the instruction differently when the usual wording contains the target.

**When a question fails:**

- the engine falls back to another question type for the word;
- if none is safe, the word is skipped;
- a diagnostic line is logged: `{"event": "question_leak_rejected", "word_id", "mode", "codes"}`,
  with content ids and rule codes only, no user data.

**After answering:**

- the right answer, the meaning and the example are shown as before;
- explanations still use the stored definition;
- a session started before the fix still scores the old right option as right (server-side only;
  never sent to the app);
- an old snapshot item that shows its answer is withdrawn in the app ("This question was removed"):
  no answer is recorded, and the session moves on through the normal skip.

## Counts (repository content, exact for this commit)

Generated by `python backend/tools/answer_leak_audit.py`. It builds every scored mode for every
repository word: 523 distinct entries across seed data, `word_bank.json`, the content batches and
the expressions.

- **Before** uses the engine at `b46a3ba`.
- **After** uses the current engine.

| | Before | After |
|---|---|---|
| Questions inspected (built) | 6,944 | 6,422 |
| Questions with target-word leakage | **1,162** | **0** |
| of which "Which sentence uses X correctly?" (not adaptive) | 504 | 0 (mode not built) |
| of which reachable by the adaptive engine | 658 | 0 |
| Wrong options that named their own word | 653 | 0 |
| Rule: right option names the target | 744 | 0 |
| Rule: only the right option names the target | 740 | 0 |
| Rule: target in the stem (answer = the word) | 245 | 0 |
| Rule: answer printed in the stem | 122 | 0 |
| Rule: typed-meaning answer names the target | 120 | 0 |
| Rule: true/false definition names the target | 53 | 0 |
| Wrong options that are forms of the answer | 0 | 0 |

Leaked questions before, by mode:

| Mode | Leaked |
|---|---|
| word_usage | 504 |
| multiple_choice | 120 |
| spelling | 120 |
| definition_recall | 120 |
| context_choice | 120 |
| word_recognition | 120 |
| true_false | 53 |
| listening (choice, sentence, spelling) | 5 |

Of the 522 fewer questions built after the fix, 504 are the removed word_usage questions; the rest
are definition questions for words with no safe definition. Every repository word can still be
practised: at least one mode builds for each of the 523. "a pinch of salt" gets no adaptive question
until its definition is reviewed.

Definitions (523 inspected):

| | Count | Where |
|---|---|---|
| Name their own word | 120 | 117 in `word_bank.json` (210 AI drafts, loaded only with `SEED_WORD_BANK=1`), 2 in the A1-A2 batch, 1 in the expressions batch |
| Rewritten safely | 88 | |
| Another stored definition used | 29 | |
| Need human review | 3 | "teacher" ("a person whose job is to teach"), "uncomfortable" ("not physically comfortable…"), "a pinch of salt" |
| Factually incorrect | not determinable automatically | the rule checks leakage, not truth; the existing content audit and NVIDIA pre-review cover meaning |
| Ambiguous distractors | 0 forms of the answer; 653 self-naming wrong options (fixed at generation) | |

Hand-written items:

- 42 expression practice items: 0 leaks.
- 22 comparison questions: 0 leaks.
- Article comprehension questions ask about the text, not a target word, so this rule does not
  apply to them.

"social" is not in the repository. Its definition is in the production database, so the production
count is not known from here (see owner actions).

## Correction preview

`backend/content_corrections_data/answer_leak_preview.json` lists, for review:

- the 88 proposed definition rewrites (word id, field, current text, proposed text, rule);
- the 3 words that need a new definition.

Nothing is applied. The engine already uses the rewritten form at question time, so fixing the
stored text only improves the word page and lesson card, which show the stored definition after the
word is named.

## Owner actions (production)

1. **Count production.** Run the read-only audit against production. It only reads published
   words, like the API:
   ```
   python backend/tools/answer_leak_audit.py --database --markdown prod.md --preview prod-preview.json
   ```
2. **Fix stored definitions.** Review `prod-preview.json`. Apply accepted rewrites through the
   admin word editor (audited), or prepare them as a Phase 5-style correction file and use the
   dry-run tool. Nothing is applied automatically.
3. **Deploy and rebuild.** Deploy the API (all recent commits are `[skip render]`): until then
   production keeps sending leaked questions. Install the new APK: its safety net withdraws old
   stored items it recognises (the word in the stem, or only one meaning option naming the word).
   The server rule is what fixes new sessions; the app check is only a backstop.
