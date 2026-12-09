"""Answer leakage in practice questions (answer_leak.py, practice_engine.py). Pure: no database,
no network. Includes the exact defective questions from the owner's Android screenshot."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import pytest  # noqa: E402

import answer_leak as al  # noqa: E402
import practice_engine as pe  # noqa: E402

SOCIAL_DEF = "Social describes people meeting, living, or working together."


def W(i, hw, d, pos="noun", cefr="B1", ex=None, **kw):
    return {"id": i, "headword": hw, "canonical_key": hw, "simple_definition": d, "part_of_speech": pos, "cefr": cefr,
            "topic": "society", "status": "PUBLISHED", "example": ex or f"This is about {hw} today.", "relations": {}, **kw}


SOCIAL = W("social", "social", SOCIAL_DEF, pos="adjective", ex="Humans are social animals.")
POOL = [
    SOCIAL,
    W("equal", "equal", "Equal: the same in size, number or value", pos="adjective"),
    W("exclusive", "exclusive", "limited to only one person or group", pos="adjective"),
    W("federal", "federal", "relating to the central government of a country", pos="adjective"),
    W("formal", "formal", "suitable for serious or official occasions", pos="adjective"),
    W("private", "private", "only for one person or group, not for everyone", pos="adjective"),
    W("rural", "rural", "relating to the countryside", pos="adjective"),
    W("urban", "urban", "relating to towns and cities", pos="adjective"),
    W("socially", "socially", "in a way that involves meeting other people", pos="adverb"),
    W("choose", "choose", "to decide which one you want", pos="verb", ex="You can choose a seat."),
    W("study", "study", "To study means to spend time learning about something.", pos="verb", ex="I study every evening."),
    W("look after", "look after", "to take care of someone or something", pos="verb", ex="She looks after her brother.",
      entry_type="phrasal_verb"),
    W("wander", "wander", "to walk slowly without a clear direction", pos="verb"),
    W("borrow", "borrow", "to take something and give it back later", pos="verb"),
]


# --------------------------------------------------------------------------- the owner's screenshot
def test_the_exact_defective_questions_are_rejected():
    find_word = {"mode": "word_recognition", "headword": "social",
                 "prompt": f"Which word means: {SOCIAL_DEF}", "answer": "social",
                 "options": ["equal", "exclusive", "federal", "social"]}
    assert "target_in_stem" in al.check_question(find_word)
    meaning = {"mode": "multiple_choice", "headword": "social", "prompt": "What does \u201csocial\u201d mean?",
               "answer": SOCIAL_DEF, "options": ["limited to only one person or group", SOCIAL_DEF,
                                                 "relating to the central government of a country",
                                                 "the same in size, number or value"]}
    codes = al.check_question(meaning)
    assert "target_in_correct_option" in codes and "only_correct_option_names_target" in codes


@pytest.mark.parametrize("mode", [m for m in pe._BUILDERS if m not in pe.UNSCORED_MODES])
def test_social_never_reveals_itself_in_any_mode(mode):
    q = pe.build_question(SOCIAL, mode, POOL)
    if q is None:
        return                                            # not buildable from this content: skipped, not leaked
    assert al.check_question(q, "social") == []
    assert q["answer"] in q["options"] or not q["options"]          # the right answer is still an option
    if mode in al.HEADWORD_ANSWER_MODES:
        assert not al.mention(q["prompt"], "social")
        assert "socially" not in q["options"]                       # a form of the answer is not a distractor


def test_social_meaning_and_find_the_word_use_the_rewritten_definition():
    mc = pe.build_question(SOCIAL, "multiple_choice", POOL)
    wr = pe.build_question(SOCIAL, "word_recognition", POOL)
    assert mc["answer"] == "used to describe people meeting, living, or working together."
    assert wr["prompt"] == "Which word means: used to describe people meeting, living, or working together."
    assert wr["answer"] == "social" and "social" in wr["options"]
    # no wrong option names its own word either ("Equal: the same in size ...")
    assert not any(al.mention(o, "equal") for o in mc["options"])
    # shuffling is deterministic and keeps the answer among the options
    again = pe.build_question(SOCIAL, "multiple_choice", POOL)
    assert again["options"] == mc["options"] and mc["options"].index(mc["answer"]) >= 0
    assert pe.score_answer(mc, mc["answer"])["correct"] and not pe.score_answer(mc, mc["options"][(mc["options"].index(mc["answer"]) + 1) % 4])["correct"]


# --------------------------------------------------------------------------- matching
@pytest.mark.parametrize("text, hw, kind", [
    (SOCIAL_DEF, "social", "exact"),
    ("SOCIAL", "social", "exact"),
    ("acting in a socially aware way", "social", "variant"),
    ("a socially-minded group", "social", "variant"),
    ("she studies hard", "study", "variant"),
    ("he studied it", "study", "variant"),
    ("the children went home", "child", "variant"),
    ("she went out", "go", "variant"),
    ("a feeling of being happy", "happiness", "root"),
    ("not happy", "unhappy", "root"),
    ("she looks after her brother", "look after", "variant"),
    ("he looked after us", "look after", "variant"),
    ("put the meeting off", "put off", "variant"),
    ("By and large, it works", "by and large", "exact"),
    ("the society's rules", "society", "exact"),
])
def test_mentions_are_found_across_forms_case_and_punctuation(text, hw, kind):
    assert al.mention(text, hw) == kind


@pytest.mark.parametrize("text, hw", [
    ("an article in a newspaper", "art"), ("a canal for boats", "can"), ("a carpet on the floor", "car"),
    ("the people of a society", "social"), ("look at the picture", "look after"),
    ("to take care of someone", "look after"), ("an urban area", "rural"), ("a table and chairs", "able"),
])
def test_unrelated_words_are_not_matched(text, hw):
    assert al.mention(text, hw) is None


def test_forms_of_one_word_are_recognised_as_the_same_answer():
    assert al.same_word("social", "socially") and al.same_word("study", "studies") and al.same_word("Happy", "happily")
    assert not al.same_word("social", "federal") and not al.same_word("art", "article")


# --------------------------------------------------------------------------- definitions
@pytest.mark.parametrize("raw, hw, want", [
    (SOCIAL_DEF, "social", "used to describe people meeting, living, or working together."),
    ("To study means to spend time learning about something.", "study", "to spend time learning about something."),
    ("A class is a group of students who learn together.", "class", "a group of students who learn together."),
    ("Brave means not afraid", "brave", "not afraid"),
    ("Equal: the same in size", "equal", "the same in size"),
    ("To abandon something is to leave it", "abandon", "to leave it"),
    ("relating to society", "social", "relating to society"),            # already safe: unchanged
])
def test_self_referencing_definitions_are_rewritten(raw, hw, want):
    assert al.clean_definition(raw, hw) == want


@pytest.mark.parametrize("raw, hw", [
    ("a person whose job is to teach", "teacher"),
    ("not physically comfortable", "uncomfortable"),
    ("the state of being happy", "happiness"),
    ("when something is social, people meet", "social"),
])
def test_definitions_that_cannot_be_made_safe_are_not_used(raw, hw):
    assert al.clean_definition(raw, hw) is None


def test_another_stored_definition_is_used_when_the_first_names_the_word():
    w = W("answer", "answer", "An answer is what you say when you respond to a question.",
          meanings=[{"part_of_speech": "noun", "definition": "a reply to a question"}])
    assert al.question_definition(w) == "a reply to a question"
    none = W("teacher", "teacher", "a person whose job is to teach")
    assert al.question_definition(none) is None and pe._definition(none) == ""
    assert pe.build_question(none, "word_recognition", POOL) is None   # no leaked question instead


# --------------------------------------------------------------------------- other question types
def test_instructions_never_contain_the_target_word():
    choose = next(w for w in POOL if w["id"] == "choose")
    q = pe.build_question(choose, "listening_choice", POOL)
    assert q and "choose" not in q["prompt"].lower() and al.check_question(q, "choose") == []
    study = next(w for w in POOL if w["id"] == "study")
    s = pe.build_question(study, "spelling", POOL)
    assert s["prompt"] == "Spell the word that means: to spend time learning about something."


def test_fill_blank_never_leaves_another_form_of_the_word():
    w = W("social", "social", "relating to people meeting", pos="adjective",
          ex="She is socially active and very social.", easy_example="Humans are social animals.")
    q = pe.build_question(w, "fill_blank", POOL)
    assert q is None or ("social" not in q["prompt"].lower())
    if q:
        assert "Humans are _____ animals." in q["prompt"]


def test_which_sentence_uses_the_word_is_not_offered():
    # only the right sentence contained the word, so it was always guessable
    q = pe.build_question(SOCIAL, "word_usage", POOL)
    assert q is None


def test_a_word_with_no_safe_question_is_skipped_not_leaked():
    leaky = W("teacher", "teacher", "a person whose job is to teach", ex="The teacher is kind.")
    q = pe.generate_question(leaky, POOL + [leaky], None)
    assert q is None or al.check_question(q, "teacher") == []


def test_sessions_started_before_the_fix_score_the_old_right_option_as_right():
    q = pe.rebuild_question(SOCIAL, "multiple_choice", POOL)
    assert q["accepted_answers"] == [SOCIAL_DEF]
    assert pe.score_answer(q, SOCIAL_DEF)["correct"] is True               # the option the old screen showed
    assert pe.score_answer(q, "limited to only one person or group")["correct"] is False
    # what the app receives never carries it
    assert "accepted_answers" not in pe.build_question(SOCIAL, "multiple_choice", POOL)


def test_repository_content_has_no_leaked_question():
    import answer_leak_audit as audit
    words = audit.repository_words()
    risky = [w for w in words if al.mention(pe._stored_definition(w), w.get("headword") or "")]
    sample = risky + words[::12]
    assert len(risky) >= 100
    for w in sample:
        for mode in audit.SCORED_MODES:
            q = pe.build_question(w, mode, words)
            if q:
                assert al.check_question(q, w["headword"]) == [], (w["headword"], mode, q["prompt"])
