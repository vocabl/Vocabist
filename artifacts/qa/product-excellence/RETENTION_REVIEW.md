# Healthy Retention & Honest Progress Audit

## 1. Anti-Manipulation & Honest Copy Verification

Inspected `frontend/src/utils/dailyPlan.ts`, `frontend/src/utils/dailyGoal.ts`, `frontend/app/(tabs)/home.tsx`, `frontend/app/plan.tsx`, `frontend/app/progress.tsx`, and `backend/progress_insights.py`:

| Principle | Actual Implementation Evidence | Verdict |
| --- | --- | --- |
| **Distinguish Encountered / Practised / Learning / Mastered** | `backend/progress_insights.py` separates `encountered` (`times_seen > 0`), `learned` (`LEARNING`, `RECALLING`, `MASTERED`), and `mastered` (`status == MASTERED` only when `mastery >= 85`, `confidence >= 80`, streak `>= 4` via `adaptive_learning.calculate_learning_state`). `frontend/app/progress.tsx` explicitly displays the 4 authoritative FSRS-6 stages (`SEEN`, `LEARNING`, `RECALLING`, `MASTERED`) separately from daily `Words practised today`. | `PASS` |
| **No double counting of new words as reviews** | `home_summary.py` & `frontend/tests/home.test.mjs`: `reviews_today = len(practiced_today) - new_today`. Words started today count under `New words learned today` and never inflate `Reviews completed today`. | `PASS` |
| **Respect skipped/missed days cleanly** | When overdue FSRS-6 reviews accumulate after missed days, `daily_plan.py` caps daily load (`review_backlog`) and `plan.tsx` displays reassuring copy: *"N more reviews will come in the next days, so today stays manageable."* Vocabulary progress is never reset on missed days. | `PASS` |
| **No guilt, fake scarcity, or streak manipulation** | `streakLine` in `dailyPlan.ts` states factually: *"N days in a row. Practise M words today to keep it"* or *"Practise M words today to start a streak."* `Accuracy` percentages are hidden (`MIN_ANSWERS_FOR_RATE = 5`) until statistically meaningful. Memory recall percentages are explicitly labeled *"Memory (estimate)"*. | `PASS` |
| **Real notifications & deferred features** | `ui_e2e.py` confirms `reminders are shown off and disabled`; TTS stays disabled; Games/Offline/Social XP remain gated (`xp` remains `+10` correct / `+2` incorrect strictly server-side). | `PASS` |

## 2. Evidence of Alignment

- `frontend/tests/m1-core-mastery.test.mjs` and `frontend/tests/adaptive-intelligence.test.mjs` were previously unexecuted by `npm test` on `main`. Adding both to `frontend/package.json` ensures FSRS-authoritative stage breakdown and weak-word/skill honesty assertions run on every CI check.
- `frontend/app/progress.tsx` (`Accuracy by week`, `Weakest skills`, `Confusion pairs`, `7-day review forecast`) derives 100% of metrics from server PostgreSQL `answer_events` and FSRS-6 state without fabricated demo cards when empty (`progress-empty` / `insufficient_data` states).
