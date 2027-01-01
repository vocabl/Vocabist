"""Historical video 2 follow-up (pure, no database, no AI).

* Polysemous words: Smart Review meaning questions identify the meaning with a sentence, keep a
  single defensible answer, and are checked by raman.validate_exercise (the one validator).
* Sentence feedback: grammar errors, word-usage errors, unnatural wording, optional polish and
  acceptable sentences are told apart; valid sentences are not "corrected".
"""
import os
import sys

os.environ.setdefault("DB_BACKEND", "mongo")
os.environ.setdefault("VOCABIST_ALLOW_LEGACY_DB", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import polysemy  # noqa: E402
import raman  # noqa: E402
import sentence_feedback as sf  # noqa: E402
from practice_engine import build_question, rebuild_question, score_answer  # noqa: E402


# --------------------------------------------------------------------------- polysemy
def _pool(target, extra_defs=()):
    defs = ["a big cat", "to run fast", "a tall tree", "a bright star", "a cold wind", "a small dog",
            "a loud noise", "a calm sea", "a warm fire", "a long road", "a deep hole", *extra_defs]
    return [target] + [{"id": f"w{i}", "headword": f"word{i}", "simple_definition": d, "part_of_speech": "noun",
                        "cefr": "B2", "topic": "everyday", "relations": {}} for i, d in enumerate(defs)]


def _word(wid, definition, examples, pos="noun", meanings=None):
    w = {"id": wid, "headword": wid, "simple_definition": definition, "part_of_speech": pos, "cefr": "B2",
         "topic": "general", "example": examples[0] if examples else None,
         "easy_example": examples[1] if len(examples) > 1 else None, "relations": {}}
    if meanings is not None:
        w["meanings"] = meanings
    return w


CAPITAL = _word("capital", "money or property used to start or grow a business",
                ["Paris is the capital of France.", "The company raised enough capital to open two new stores."])


def test_capital_is_asked_in_a_sentence_that_shows_the_business_meaning():
    """Historical: "What does capital mean?" with no context (city / money / letter all valid)."""
    q = build_question(CAPITAL, "multiple_choice", _pool(CAPITAL, ["a very large city"]))
    assert q is not None
    assert "in this sentence" in q["prompt"]
    assert "The company raised enough capital to open two new stores." in q["prompt"]
    assert "Paris" not in q["prompt"]                        # the city example shows another meaning
    assert q["metadata"]["sentence"] == "The company raised enough capital to open two new stores."
    assert q["metadata"]["sense"] == "money"
    # the explanation matches the sentence and keeps the other meanings visible
    assert q["explanation"].startswith("money or property used to start or grow a business.")
    assert "city" in q["explanation"] and "not in this sentence" in q["explanation"]
    assert score_answer(q, q["answer"])["correct"] is True
    assert rebuild_question(CAPITAL, "multiple_choice", _pool(CAPITAL, ["a very large city"]))["prompt"] == q["prompt"]


def test_a_distractor_that_is_also_this_meaning_is_never_offered():
    pool = _pool(CAPITAL, ["an amount of money that you invest in a business"])
    q = build_question(CAPITAL, "multiple_choice", pool)
    assert q is not None
    assert "an amount of money that you invest in a business" not in q["options"]


def test_a_curated_sentence_replaces_stored_examples_of_another_meaning():
    """Stored examples only show capital = city; the question about capital = money uses the
    hand-checked money sentence from data/word_senses.json, never the city sentences."""
    city_only = _word("capital", "money or property used to start or grow a business",
                      ["Paris is the capital of France.", "Tokyo is the capital of Japan."])
    q = build_question(city_only, "multiple_choice", _pool(city_only))
    assert q is not None and "Paris" not in q["prompt"] and "Tokyo" not in q["prompt"]
    assert q["metadata"]["sentence_source"] == "sense_inventory" and q["metadata"]["context_confidence"] == "high"
    assert q["metadata"]["sentence"] in [s["examples"] for s in polysemy.senses_for("capital") if s["id"] == "money"][0]


def test_without_a_sentence_for_the_meaning_no_meaning_question_is_built():
    """A word outside the inventory whose stored examples all show its other meaning."""
    land = "They bought a plot of land near the lake to build a house."
    plot = _word("plot", "the main events of a story", [land],
                 meanings=[{"definition": "the main events of a story", "examples": []},
                           {"definition": "a small piece of land for building or growing", "examples": [land]}])
    assert len(polysemy.senses_for("plot", plot)) == 2
    # the word's only sentence is stored as the land meaning's example: no "story" question from it
    assert build_question(plot, "multiple_choice", _pool(plot)) is None
    assert build_question(plot, "context_choice", _pool(plot)) is None
    assert build_question(plot, "word_recognition", _pool(plot)) is not None       # still practised


def test_context_choice_uses_the_sentence_of_the_meaning_asked():
    q = build_question(CAPITAL, "context_choice", _pool(CAPITAL))
    assert q is not None and "The company raised" in q["prompt"] and "Paris" not in q["prompt"]


def test_true_false_never_shows_another_real_meaning_as_false():
    pool = [CAPITAL] + [{"id": f"c{i}", "headword": f"city{i}", "simple_definition": "the city where a government is based",
                         "part_of_speech": "noun", "cefr": "B2", "topic": "x", "relations": {}} for i in range(1)] \
        + _pool(CAPITAL)[1:]
    q = build_question(CAPITAL, "true_false", pool)
    if q and q["answer"] == "False":
        assert "city where a government" not in q["prompt"]


def test_stored_meanings_also_make_a_word_polysemous_and_keep_their_own_examples():
    bank_like = _word("plot", "the main events of a story",
                      ["The plot of the film was hard to follow."],
                      meanings=[{"definition": "the main events of a story", "examples": ["The plot of the film was hard to follow."]},
                                {"definition": "a small piece of land for building or growing", "examples": ["They bought a plot near the lake."]}])
    assert polysemy.is_polysemous("plot", bank_like)
    q = build_question(bank_like, "multiple_choice", _pool(bank_like))
    assert q is not None and "The plot of the film" in q["prompt"]
    single = _word("abate", "to become less strong", ["The storm began to abate."])
    assert not polysemy.is_polysemous("abate", single)
    q2 = build_question(single, "multiple_choice", _pool(single))
    assert q2["prompt"] == "What does \u201cabate\u201d mean?"                 # unchanged for one-meaning words


def test_every_listed_polysemous_word_keeps_all_its_meanings():
    for w in ("capital", "current", "novel", "present", "fair"):
        assert len(polysemy.senses_for(w)) >= 2, w
    labels = {s["id"] for s in polysemy.senses_for("capital")}
    assert labels == {"money", "city", "letter"}


def test_validate_exercise_on_polysemous_regressions():
    cases = [
        ("current", "What does 'current' mean in this sentence? “Swimmers were swept away by the strong current near the beach.”",
         ["a steady flow of water in one direction", "happening or existing now", "a kitchen tool", "a type of bird"], 0, True),
        ("current", "What does 'current' mean in this sentence? “The current situation is difficult for many families.”",
         ["happening or existing now", "a steady flow of water in one direction", "a kitchen tool", "a type of bird"], 0, True),
        ("novel", "What does 'novel' mean?", ["a long written story", "a kitchen tool", "a type of bird", "very old"], 0, False),
        ("present", "What does 'present' mean in this sentence? “All the students were present at the meeting.”",
         ["in a particular place; attending", "a gift for a birthday", "a kitchen tool", "very old"], 0, True),
        ("fair", "What does 'fair' mean in this sentence? “We went on three rides at the county fair.”",
         ["an outdoor event with rides and games", "treating people equally", "a kitchen tool", "very old"], 0, True),
        ("fair", "What does 'fair' mean in this sentence? “We went on three rides at the county fair.”",
         ["an outdoor event with rides and games", "treating people equally", "a kitchen tool", "very old"], 1, False),
    ]
    for hw, prompt, options, idx, ok in cases:
        res = raman.validate_exercise({"kind": "mcq", "headword": hw, "prompt": prompt, "options": options,
                                       "answer_index": idx, "explanation": options[idx]})
        assert res["ok"] is ok, (hw, prompt, idx, res["issues"])


def test_raman_meaning_exercise_for_capital_uses_a_sentence_or_is_not_offered():
    grounding = {"found": True, "word_id": "capital", "provenance": "word_dna",
                 "verified_facts": {"headword": "capital", "simple_definition": "money used to start or grow a business",
                                    "example": "Paris is the capital of France.",
                                    "easy_example": "The firm needs more capital to grow."}}
    ex = raman.generate_deterministic_exercise(grounding, mode="learning")
    assert ex is not None and "The firm needs more capital to grow." in ex["prompt"]
    grounding["verified_facts"]["easy_example"] = None
    assert raman.generate_deterministic_exercise(grounding, mode="learning") is None


# --------------------------------------------------------------------------- sentence feedback
WORD = {"headword": "achieve", "example": "She worked hard to achieve her goals."}


def _types(sentence):
    return [f["type"] for f in sf.learner_checks(sentence)]


def test_achieve_big_is_a_recommended_change_with_alternatives_not_a_grammar_correction():
    """Historical: "I want to achieve big" -> "I want to achieve big things." Keep it, label it."""
    s = "I want to achieve big"
    findings = sf.learner_checks(s)
    assert [f["type"] for f in findings] == ["unnatural", "style"]
    assert findings[0]["required"] is False and findings[0]["why"]
    assert sf.apply_suggestions(s, findings) == "I want to achieve big things."
    assert findings[0]["alternatives"] == ["I want to achieve great things.", "I want to achieve a lot."]
    fb = sf.structured_feedback(s, WORD, sf.verified_categories(s, WORD, True), None)
    assert fb["improvement_type"] == "unnatural"
    assert fb["natural_version"] == {"text": "I want to achieve big things.", "source": "verified"}
    assert len(fb["alternatives"]) == 2
    assert fb["polish"]["text"].startswith("End the sentence")     # punctuation kept apart, optional
    assert fb["verdict"]["type"] == "unnatural" and fb["verdict"]["required"] is False
    assert "Perfect" not in fb["verdict"]["message"]


def test_grammar_and_usage_errors_are_required_corrections():
    assert _types("She are resilient.") == ["grammar_error"]
    assert _types("He go to school every day.") == ["grammar_error"]
    assert _types("I didn't went there.") == ["grammar_error"]
    assert _types("It is more better now.") == ["grammar_error"]
    assert _types("I ate a apple.") == ["grammar_error"]
    assert _types("We discussed about the plan.") == ["word_usage"]
    assert _types("I did a mistake.") == ["word_usage"]
    assert _types("Can you explain me this?") == ["word_usage"]
    assert sf.apply_suggestions("Can you explain me this?", sf.learner_checks("Can you explain me this?")) == \
        "Can you explain this to me?"
    fb = sf.structured_feedback("He go to school every day.", WORD, [], None)
    assert fb["verdict"]["required"] is True and fb["natural_version"]["text"] == "He goes to school every day."


def test_valid_sentences_and_alternatives_are_accepted():
    for s in ["I want to achieve big things.", "I want to achieve great things in my career.", "I want to achieve more.",
              "They always think big.", "Does she want to come?", "Just let it go.", "I suggested that he go home.",
              "If she were here, she would help.", "I waited an hour.", "He is a university student.",
              "She has an MBA.", "Do you want it like that?", "We discussed the plan.", "He explained it to me."]:
        assert sf.learner_checks(s) == [], s
        fb = sf.structured_feedback(s, WORD, sf.verified_categories(s, WORD, True), None)
        assert fb["improvement"] is None and fb["verdict"]["type"] == "acceptable", s


def test_capitals_and_punctuation_are_optional_polish_never_grammar():
    s = "my sister wants to achieve her goals"
    assert _types(s) == ["style"]
    fb = sf.structured_feedback(s, WORD, sf.verified_categories(s, WORD, True), None)
    assert fb["improvement_type"] == "style" and fb["verdict"]["type"] == "style"
    assert fb["verdict"]["required"] is False


def test_ai_style_suggestion_is_not_reported_as_a_grammar_error():
    s = "I want to achieve my goals."
    ai = sf.parse_ai_feedback({"meaning_fits": True, "grammar_ok": True, "did_well": "Clear goal.",
                               "improvement": "You could say 'reach my goals' for variety.",
                               "natural_version": "I want to reach my goals."}, s)
    assert ai["issue_type"] == "style" and ai["grammar_ok"] is True
    ai2 = sf.parse_ai_feedback({"meaning_fits": True, "grammar_ok": False, "issue_type": "style",
                                "did_well": "Nice.", "improvement": "Optional: add 'really'."}, s)
    assert ai2["issue_type"] == "style" and ai2["grammar_ok"] is True       # booleans follow the issue type
    fb = sf.structured_feedback(s, WORD, sf.verified_categories(s, WORD, True), ai)
    assert fb["improvement_type"] == "style" and fb["verdict"]["required"] is False
    ai3 = sf.parse_ai_feedback({"meaning_fits": True, "grammar_ok": True, "issue_type": "none",
                                "did_well": "Correct and natural.", "improvement": "",
                                "alternatives": ["My goal is to achieve a lot.", s]}, s)
    fb3 = sf.structured_feedback(s, WORD, sf.verified_categories(s, WORD, True), ai3)
    assert fb3["verdict"]["type"] == "acceptable" and fb3["improvement"] is None
    assert fb3["alternatives"] == [{"text": "My goal is to achieve a lot.", "source": "ai"}]   # learner's own dropped


def test_a_more_serious_rule_finding_beats_an_ai_style_note():
    s = "He go to work and achieve a lot."
    ai = sf.parse_ai_feedback({"meaning_fits": True, "grammar_ok": True, "issue_type": "style",
                               "did_well": "Good.", "improvement": "Maybe add 'every day'."}, s)
    fb = sf.structured_feedback(s, WORD, sf.verified_categories(s, WORD, True), ai)
    assert fb["improvement"]["source"] == "verified" and fb["improvement_type"] == "grammar_error"


def test_raman_sentence_coach_keeps_the_suggestion_and_labels_it():
    sc = raman.evaluate_sentence_deterministic("I want to achieve big", target_word="achieve")
    assert sc["verdict"] == "unnatural" and sc["required"] is False
    assert sc["corrected"] == "I want to achieve big things."
    reply = raman.build_deterministic_reply(mode="sentence_coach", user_message="I want to achieve big",
                                            grounding={"found": False}, sentence_check=sc)
    assert "I want to achieve big things." in reply
    assert "**Recommended change:**" in reply and "**Optional polish:**" in reply
    assert "Grammar correction" not in reply
    ok = raman.evaluate_sentence_deterministic("I want to achieve great things in my career.", target_word="achieve")
    assert ok["findings"] == [] and ok["verdict"] == "acceptable"
