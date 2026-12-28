# Raman — AI Learning Companion

Branch: `feat/raman-ai-learning-companion` (base: `feat/m1-indian-exam-content-population` at `b8e59e6b454a2c93ee629bebcbd69dc9a7f24e4d`).

## Architecture & Integration
Raman reuses Vocabist's existing infrastructure with **zero duplicate AI gateways, schedulers, or vocabulary engines**:
- **Orchestration & Grounding:** `backend/raman.py`
- **AI Gateway:** Existing `ai_gateway.run_chat` using `Task.AI_COACH` and `Task.AI_COACH_ADVANCED` (provider routing, fallback chains, retries, circuit breaker, token limits).
- **Deterministic Fallback:** When no live AI provider credentials are available or output validation rejects a response, Raman returns an honest, clearly-labeled grounded response (`source: "deterministic_grounded"`, `ai_provider_used: false`) built from canonical Word DNA, classic confusion pairs, exam provenance, and deterministic sentence checks.
- **Word DNA Grounding:** Uses `word_dna.build_word_dna` and canonical `word_id`. Explicitly tracks `missing_attributes` and flags ungrounded IPA or conflicting definitions.
- **FSRS-6 & Adaptive Integrity:** FSRS-6 remains the sole authority for review scheduling and `MASTERED` promotion. Interactive exercises emit validated `raman_exercise_answered` events (`fsrs_mastery_modified: false`).
- **Exam Integration:** Connects to M1.4/M1.5/M1.6 datasets (`indian_exam_content`). Honestly reports `has_english_section: false` for `ssc_je` and `scientific_assistant`, separates technical terminology from general English, and never treats pending-review items as approved or fabricates official PYQs.

## Learning Modes (7)
1. `learning` (`ai_coach`) — First-principles word teaching grounded in Word DNA.
2. `practice` (`ai_coach`) — Interactive exercises with validated explanations.
3. `conversation` (`ai_coach`) — Natural vocabulary & usage discussion.
4. `exam_prep` (`ai_coach_advanced`) — Source-grounded exam tutoring.
5. `sentence_coach` (`ai_coach_advanced`) — Grammar, target-word usage check, and phrasing coaching.
6. `revision` (`ai_coach`) — Revisiting weak/due words while respecting FSRS-6.
7. `challenge` (`ai_coach_advanced`) — Higher-precision nuance & usage challenges.

## API Endpoints
- `GET /api/raman/modes`
- `GET /api/raman/confusion-pairs`
- `POST /api/raman/chat` (rate-limited: 20/min/user, bounded history window: 10 messages)
- `GET /api/raman/conversations`
- `GET /api/raman/conversations/{conv_id}` (owner-only; 404 for other users)
- `DELETE /api/raman/conversations/{conv_id}` (owner-only)
- `POST /api/raman/conversations/{conv_id}/feedback` (owner-only)
- `POST /api/raman/exercise/answer`
- `POST /api/raman/mistake-explain`
- `GET /api/admin/raman/feedback` (admin-only aggregate rating counts; no private conversation contents)

## Proposed Migration 036 — Live PostgreSQL 17.12 Validation
- Files:
  - `backend/migrations/proposed/036_raman_conversations.sql`
  - `backend/migrations/proposed/036_raman_conversations_rollback.sql`
  - `backend/migrations/verify/036_functional_check.sql`
- Validated on a disposable `postgres:17` Docker container (PostgreSQL `17.12`) after `001`–`003` and proposed `035`: clean install, `036_functional_check.sql`, idempotency, CHECK constraints (`mode`, `rating`), transactional `anon`/`authenticated` privilege blocks, `service_role` read, cascade delete, rollback, and reinstall.
- **Remains proposed and unapplied in staging/production.**

## Frontend Integration
- `frontend/app/raman.tsx` — Mobile-first Raman screen using Vocabist tokens (Midnight Navy, Warm Ivory, Muted Gold).
- `frontend/app/word/[id].tsx` — `"Ask Raman about this word"` contextual action.
- `frontend/app/(tabs)/practice.tsx` — `"Ask Raman"` entry row.
- `frontend/app/exam/[slug].tsx` — `"Study with Raman"` contextual action.

## Security & Privacy
- Prompt-injection, system-prompt leak, cross-user fishing, fake-PYQ fabrication, and FSRS-override guards (`detect_prompt_injection`).
- Sensitive-data stripping (`sanitize_learner_context`) before any outbound AI provider call.
- Output validation (`validate_raman_response`) rejecting fabricated official PYQs and `MASTERED` claims.
- Live AI provider calls were not executed in this environment because no production provider API key is configured; deterministic fallback is verified and real gateway routing is preserved.
