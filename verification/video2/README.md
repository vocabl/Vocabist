# Video 2 verification evidence

All evidence was produced locally with in-memory repositories. It uses no database, AI provider or production data.

| File | What it shows |
|---|---|
| `evidence.py` | One script, run against `main` (b22b33f) and against this branch. |
| `evidence_before_main_b22b33f.json` / `evidence_after_branch.json` | Its output on each. |
| `polysemy_before_probe.txt` | The previous `polysemy.py` knew 6 of the 20 requested words; keyword-only matching missed "current plan", "not fair", "very light" and "runs a bakery". |
| `polysemy_test2_first_measurement.txt` | First and only measurement on the held-out `test2` sentences, written after all tuning. |
| `learning_benchmark.md` / `.json` | Per-group results of `backend/tests/test_raman_validation_benchmark.py`. |
| `benchmark_mutation_check.txt` | Eight deliberate bugs. The benchmark reports failures for every one. |
| `screenshots/*.png` | The real web build of the app against the real FastAPI routes (`demo_server.py`, in-memory repository, fixed demo learner), captured with `capture_screenshots.js` (Playwright, Chromium). |

Screenshots:

1. `01`–`03`: spelling "developer" for "develop". The answer is marked wrong, the answer "develop" is shown, and the summary reads 1 answer, 0 correct.
2. `04`–`05`: how the historical "2/2" happens. The third answer is refused by the server with 409 (today's new-word limit was reached meanwhile), so the question is skipped. The summary still says 2/2, because only recorded answers are counted. It now also says "1 question was skipped and is not counted in these results."
3. `06`: the "capital" meaning question includes the business sentence.
4. `07`: "I want to achieve big" is a recommended change, not a grammar error. It comes with a natural version, two alternatives, and the missing full stop as optional polish.
5. `08`: "She has went there." is a grammar correction to "has gone".
6. `09`: "I ain't going there." is accepted as informal English, with a note.
7. `10`: an acceptable sentence gets no invented problem.

Web screenshots stand in for a phone. No physical Android device was available, so no on-device audio latency was measured.
