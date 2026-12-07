# Conversation practice

Built on the Phase 5 scenarios (`docs/CONTEXTUAL_ENGLISH.md`): a controlled, structured experience, not a chatbot.

## What is new

- **Reply tasks** (`response_tasks`, migration 023). Each task has the other person's turn, a prompt, a target
  expression and a model answer. The learner writes their own reply.
  - The publish gate requires the model answer to use the target.
- **`POST /api/scenarios/{id}/respond` `{task, text}`:**
  - **Checked by the server:** the target expression is used (any form, including separated phrasal verbs), it is a
    full sentence, the model answer was not copied, and capitals and punctuation are correct.
  - **AI opinion**, through the existing gateway (`AI_COACH`): whether the reply fits the situation and sounds
    natural. It gives at most one improvement and a natural version.
  - Feedback uses the Phase 4 six-part structure, with each part labelled "Checked by Vocabist" or "AI suggestion".
  - The AI is not called when the server already knows the reply misses the target.
  - The limit is 30 AI-checked replies per hour (120 on Pro).
  - The reply text is not stored. A `scenario_response` event records only whether the target was used.
  - When the target is a published word, a `sentence_written` event is logged, so the path's "write your own
    sentences" stage counts it.
  - It never awards XP or changes progress.
- **Speaking:** after a written reply that uses the target, "Say your reply aloud" opens Speaking practice with the
  learner's own text as the reference. The microphone is optional.
- **New scenarios (12 in total):**
  - Meeting a new colleague (A2, the new **Meeting people** category);
  - A problem with a delivery (B1, problem solving, uses "figure out");
  - Writing a short review (B2, reading and writing, uses "come across").
- **Reply tasks added** to Rescheduling a meeting ("put off"), Small talk at an event ("break the ice") and Giving
  feedback ("candid").
- **Admin:** `PATCH /api/admin/scenarios/{id}` edits content fields. It is audited, and a published scenario must
  keep passing the gate.

## Exercise coverage

| Requested exercise | How |
|---|---|
| Most natural response | `natural_expression` question |
| Complete a dialogue | `complete_conversation` |
| Respond to a situation, construct a reply | reply task |
| Appropriate vocabulary | `collocation`, `replace_word` |
| Correct an unnatural expression | `correct_expression` |
| Formal or informal | `formal_informal` |
| Continue a conversation with a target word | reply task with a target |
| Phrasal verb in context | reply tasks (put off, figure out, come across); `expression_context` practice |
| Distinguish similar expressions | comparisons (`docs/PHRASAL_VERBS_AND_EXPRESSIONS.md`) |
