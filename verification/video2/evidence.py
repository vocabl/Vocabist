"""Before/after evidence for the Video 2 scenarios.

Uses only functions that exist on main (b22b33f) and on this branch, so the same script runs
against both: python verification/video2/evidence.py <path-to-backend>
No database, no AI, no network.
"""
import json
import os
import sys

backend = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "backend")
sys.path.insert(0, backend)
os.environ.setdefault("DB_BACKEND", "mongo")
os.environ.setdefault("VOCABIST_ALLOW_LEGACY_DB", "1")

import practice_engine as pe  # noqa: E402
import raman  # noqa: E402
import sentence_feedback as sf  # noqa: E402

out = {}

# 1. Spelling
develop = {"id": "develop", "headword": "develop", "simple_definition": "to grow, change, or become better over time",
           "part_of_speech": "verb", "cefr": "B1", "topic": "work", "relations": {}}
q = pe.build_question(develop, "spelling", [develop])
out["1_spelling"] = {"prompt": q["prompt"], "hint": q["hint"],
                     "scores": {a: pe.score_answer(q, a)["correct"] for a in
                                ["develop", " Develop ", "DEVELOP.", "developer", "developing", "develo"]}}

# 2. Polysemy: "capital" meaning question
capital = {"id": "capital", "headword": "capital", "simple_definition": "money or property used to start or grow a business",
           "part_of_speech": "noun", "cefr": "B2", "topic": "business",
           "example": "Paris is the capital of France.",
           "easy_example": "The company raised enough capital to open two new stores.", "relations": {}}
pool = [capital] + [{"id": f"w{i}", "headword": f"word{i}", "simple_definition": d, "part_of_speech": "noun",
                     "cefr": "B2", "topic": "x", "relations": {}}
                    for i, d in enumerate(["the city where a country's government is based", "a big cat", "a tall tree",
                                           "a bright star", "a cold wind", "a small dog", "a loud noise", "a calm sea"])]
poly = {}
for mode in ("multiple_choice", "context_choice"):
    qq = pe.build_question(capital, mode, pool)
    poly[mode] = None if qq is None else {"prompt": qq["prompt"], "options": qq["options"], "answer": qq["answer"],
                                          "explanation": qq["explanation"]}
out["2_polysemy_capital_question"] = poly
checks = {
    "no_context": raman.validate_exercise({"kind": "mcq", "headword": "capital", "prompt": "What does 'capital' mean?",
                                          "options": ["money used to start or grow a business", "a fast river",
                                                      "a loud noise", "a small dog"], "answer_index": 0,
                                          "explanation": "Capital is money."}),
    "light_no_context_two_meanings": raman.validate_exercise({
        "kind": "mcq", "headword": "light", "prompt": "What does 'light' mean?",
        "options": ["not heavy; easy to lift or carry", "the brightness from the sun or a lamp", "a wild animal",
                    "a kind of soup"], "answer_index": 0, "explanation": "Light can mean not heavy."}),
    "run_key_contradicts_context": raman.validate_exercise({
        "kind": "mcq", "headword": "run", "prompt": "What does 'run' mean in this sentence? “She runs a small bakery.”",
        "options": ["to move fast on your legs", "to be in charge of a business", "to sleep", "to cook"],
        "answer_index": 0, "explanation": "Run means to move fast."}),
}
out["2_polysemy_validator"] = {k: {"ok": v["ok"], "issues": v["issues"], "kind": v["recommended_kind"]}
                               for k, v in checks.items()}

# 3. Sentence feedback (word page without AI, Raman Sentence Coach deterministic check)
sent = {}
for s, hw in [("I want to achieve big", "achieve"), ("I want to achieve big things.", "achieve"),
              ("Does she want to come?", "want"), ("If I were you, I would wait.", "wait"), ("I waited an hour.", "wait"),
              ("I ain't going there.", "go"), ("The data are correct.", "correct"), ("She has went there.", "go"),
              ("i waited an hour", "wait")]:
    w = {"headword": hw}
    fb = sf.structured_feedback(s, w, sf.verified_categories(s, w, True), None)
    coach = raman.evaluate_sentence_deterministic(s, target_word=hw)
    sent[s] = {"word_page": {"verdict": (fb.get("verdict") or {}).get("type"),
                             "improvement": (fb.get("improvement") or {}).get("text"),
                             "natural_version": (fb.get("natural_version") or {}).get("text"),
                             "note": (fb.get("note") or {}).get("text")},
               "raman_coach": {"verdict": coach.get("verdict"), "uses_target_word": coach["uses_target_word"],
                               "points": coach["grammar_checks"], "corrected": coach.get("corrected")}}
out["3_sentences"] = sent
uses = {}
for s, hw in [("She went home early.", "go"), ("She studied all night.", "study"), ("I gave up smoking.", "give up")]:
    uses[f"{hw}: {s}"] = {"raman_coach": raman.evaluate_sentence_deterministic(s, target_word=hw)["uses_target_word"]}
try:
    import server
    for s, hw in [("She went home early.", "go"), ("She studied all night.", "study"), ("I gave up smoking.", "give up")]:
        uses[f"{hw}: {s}"]["word_page"] = server.sentence_uses_word(s, hw)
except Exception as e:  # pragma: no cover
    uses["server_import_error"] = type(e).__name__
out["3_target_word_detection"] = uses
print(json.dumps(out, indent=1, ensure_ascii=False))
