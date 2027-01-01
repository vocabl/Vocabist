"""Independent Dec 31 video-driven QA regression tests for Raman learning accuracy.

Covers:
  1. Spelling & word-form validation (exact, normalised, US/UK spelling variants, legitimate
     inflections vs rejected derivational stems like 'develop' != 'developer', typos, mismatches).
  2. Multi-cue contextual meaning disambiguation across all 12 polysemous words:
     capital, bank, light, issue, record, present, subject, object, fine, run, spring, address
     plus explicit uncertain/ambiguous handling when context is insufficient.
  3. Grammar vs style separation (mandatory errors vs awkward-but-valid phrasing / style
     suggestions, preserving the learner's original sentence verbatim).
  4. Sentence Coach prompt & deterministic fallback formatting invariants.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import raman  # noqa: E402


# ---------------------------------------------------------------------------
# 1. Word-form & derivative validation (independently authored dataset)
# ---------------------------------------------------------------------------
WORD_FORM_CASES = [
    # (expected, submitted, pos, allow_inflections, expect_ok, expect_status)
    ("develop", "develop", "verb", True, True, "exact"),
    ("develop", "  Develop. ", "verb", True, True, "normalized_exact"),
    ("develop", "develops", "verb", True, True, "inflection"),
    ("develop", "developed", "verb", True, True, "inflection"),
    ("develop", "developing", "verb", True, True, "inflection"),
    ("develop", "developed", "verb", False, False, "wrong_form"),
    # Critical derivative rejections
    ("develop", "developer", "verb", True, False, "wrong_derivative"),
    ("develop", "development", "verb", True, False, "wrong_derivative"),
    ("achieve", "achievement", "verb", True, False, "wrong_derivative"),
    ("achieve", "achiever", "verb", True, False, "wrong_derivative"),
    ("educate", "education", "verb", True, False, "wrong_derivative"),
    ("educate", "educator", "verb", True, False, "wrong_derivative"),
    ("educate", "educational", "verb", True, False, "wrong_derivative"),
    ("happy", "happiness", "adjective", True, False, "wrong_derivative"),
    ("happy", "happily", "adjective", True, False, "wrong_derivative"),
    ("decide", "decision", "verb", True, False, "wrong_derivative"),
    ("decide", "decisive", "verb", True, False, "wrong_derivative"),
    ("create", "creation", "verb", True, False, "wrong_derivative"),
    ("create", "creative", "verb", True, False, "wrong_derivative"),
    ("create", "creator", "verb", True, False, "wrong_derivative"),
    ("grow", "growth", "verb", True, False, "wrong_derivative"),
    ("quick", "quickly", "adjective", True, False, "wrong_derivative"),
    ("strong", "strength", "adjective", True, False, "wrong_derivative"),
    ("kind", "kindness", "adjective", True, False, "wrong_derivative"),
    ("safe", "safety", "adjective", True, False, "wrong_derivative"),
    ("honest", "honesty", "adjective", True, False, "wrong_derivative"),
    ("different", "difference", "adjective", True, False, "wrong_derivative"),
    ("important", "importance", "adjective", True, False, "wrong_derivative"),
    ("confident", "confidence", "adjective", True, False, "wrong_derivative"),
    # Valid inflections & US/UK spelling variants
    ("grow", "grew", "verb", True, True, "inflection"),
    ("grow", "grown", "verb", True, True, "inflection"),
    ("study", "studies", "verb", True, True, "inflection"),
    ("study", "studied", "verb", True, True, "inflection"),
    ("good", "better", "adjective", True, True, "inflection"),
    ("colour", "color", "noun", True, True, "spelling_variant"),
    ("analyse", "analyze", "verb", True, True, "spelling_variant"),
    ("cancelled", "canceled", "verb", True, True, "spelling_variant"),
    # Typos & unrelated mismatches must NEVER pass
    ("develop", "devleop", "verb", True, False, "typo"),
    ("achieve", "achive", "verb", True, False, "typo"),
    ("develop", "banana", "verb", True, False, "mismatch"),
    ("develop", "", "verb", True, False, "empty"),
]


def test_word_form_validation_dataset():
    for exp, sub, pos, allow_infl, expect_ok, expect_status in WORD_FORM_CASES:
        res = raman.validate_word_form(exp, sub, pos=pos, allow_inflections=allow_infl)
        assert res["ok"] is expect_ok, (exp, sub, pos, allow_infl, res)
        assert res["status"] == expect_status, (exp, sub, pos, allow_infl, res)
        assert res["explanation"]


def test_verb_validator_rejects_derivational_stems():
    assert raman._sentence_uses_verb_validly("She wants to develop a mobile app.", "develop") is True
    assert raman._sentence_uses_verb_validly("She is a developer of mobile apps.", "develop") is False
    assert raman._sentence_uses_verb_validly("Their rapid development surprised everyone.", "develop") is False
    assert raman._sentence_uses_verb_validly("The farmer grows corn every summer.", "grow") is True
    assert raman._sentence_uses_verb_validly("Corn grows faster when it gets enough sunlight.", "grow") is True
    assert raman._sentence_uses_verb_validly("Economic growth slowed last quarter.", "grow") is False


# ---------------------------------------------------------------------------
# 2. Contextual meaning disambiguation across all 12 polysemous words
# ---------------------------------------------------------------------------
CONTEXT_CASES = [
    # capital
    ("capital", "Canberra is the federal capital of Australia.", "city"),
    ("capital", "The startup raised two million dollars in venture capital.", "finance"),
    ("capital", "Always begin a proper noun with a capital letter.", "letter"),
    ("capital", "Lawmakers debated abolishing capital punishment for non-violent offences.", "punishment"),
    # bank
    ("bank", "She walked to the nearest bank branch to deposit her cheque.", "finance"),
    ("bank", "Children sat along the grassy bank of the river after lunch.", "river"),
    ("bank", "You can always bank on Ravi to meet his deadlines.", "rely_verb"),
    # light
    ("light", "Morning light streamed through the tall bedroom window.", "illumination"),
    ("light", "Pack a light jacket because the suitcase is already heavy.", "weight"),
    ("light", "Please light the candle on the dining table.", "ignite_verb"),
    # issue
    ("issue", "Security teams rushed to resolve the urgent privacy issue.", "problem"),
    ("issue", "Have you read the latest monthly issue of that science magazine?", "publication"),
    ("issue", "The airline will issue a full refund tomorrow.", "supply_verb"),
    # record
    ("record", "She broke the national record at the stadium finals.", "achievement"),
    ("record", "Hospitals must keep each medical record confidential.", "documentation"),
    ("record", "We recorded a short podcast interview in the studio.", "capture_verb"),
    # present
    ("present", "At present, our team works remotely three days a week.", "time"),
    ("present", "Meera wrapped a birthday present with bright gold ribbon.", "gift"),
    ("present", "All twelve board members were present at the morning meeting.", "attendance"),
    ("present", "The scientist will present her findings to the conference.", "show_verb"),
    # subject
    ("subject", "Biology was my favourite subject in secondary school.", "school_topic"),
    ("subject", "Please keep the email subject line concise and clear.", "topic"),
    ("subject", "A singular subject requires a singular verb in a sentence.", "grammar"),
    ("subject", "Schedules are subject to change without prior notice.", "exposed_to"),
    # object
    ("object", "Archaeologists found a small metal object buried underground.", "thing"),
    ("object", "Residents strongly object to raising local parking fees.", "protest_verb"),
    ("object", "Identify the direct object of the verb in that sentence.", "grammar"),
    # fine
    ("fine", "He had to pay a heavy parking fine to the city council.", "penalty"),
    ("fine", "She sounded totally fine when we spoke this morning.", "satisfactory"),
    ("fine", "The artist painted tiny leaves with a very fine brush.", "delicate"),
    # run
    ("run", "I usually run five kilometres around the park every morning.", "physical_move"),
    ("run", "Her aunt runs a small family cafe near the station.", "manage"),
    ("run", "The mayor announced plans to run for re-election.", "campaign"),
    # spring
    ("spring", "Cherry trees bloom quickly in the early spring breeze.", "season"),
    ("spring", "Hikers refilled their bottles from a cold mountain spring.", "water_source"),
    ("spring", "A broken metal spring popped out of the old mattress.", "coil"),
    # address
    ("address", "Please update your postal delivery address on the checkout form.", "location"),
    ("address", "Engineers met to address the urgent water shortage.", "solve_verb"),
    ("address", "The chancellor delivered a welcome address to the graduates.", "speech"),
]

UNCERTAIN_CASES = [
    ("bank", "I saw the bank."),
    ("issue", "She talked about the issue."),
    ("fine", "It is fine."),
    ("spring", "He noticed the spring."),
    ("record", "They checked the record."),
    ("light", "Look at the light."),
]


def test_contextual_meaning_12_words_zero_confidently_wrong():
    wrong = []
    for word, sentence, expected_sense in CONTEXT_CASES:
        res = raman.analyze_contextual_meaning(sentence, word)
        if res["status"] != "matched" or res["sense"] != expected_sense:
            wrong.append((word, sentence, expected_sense, res))
    assert not wrong, f"Contextual mismatches: {wrong}"


def test_contextual_meaning_reports_uncertainty_when_context_insufficient():
    for word, sentence in UNCERTAIN_CASES:
        res = raman.analyze_contextual_meaning(sentence, word)
        assert res["status"] in ("uncertain", "ambiguous"), (word, sentence, res)
        assert res["sense"] is None
        assert res["confidence"] < 0.5


# ---------------------------------------------------------------------------
# 3. Grammar vs style separation (never penalise valid awkward wording)
# ---------------------------------------------------------------------------
def test_sentence_coach_separates_mandatory_errors_from_style():
    # Genuine grammar / spelling / usage errors -> invalid
    bad_sentences = [
        ("She go to the library every morning.", "go"),
        ("They goes home after class.", "go"),
        ("He didn't went to the meeting.", "go"),
        ("I have wrote a summary of the chapter.", "write"),
        ("She will goes to Mumbai tomorrow.", "go"),
        ("I ate a apple before work.", "apple"),
        ("The corn are growing quickly.", "grow"),
        ("Students depend of reliable sources.", "depend"),
        ("Please recieve my note today.", "note"),
        ("She is a developer of modern apps.", "develop"),
    ]
    for sent, target in bad_sentences:
        res = raman.evaluate_sentence_deterministic(sent, target)
        assert res["is_grammatically_valid"] is False, (sent, target, res)
        assert len(res["mandatory_issues"]) >= 1, (sent, target, res)
        assert res["original_sentence"] == sent

    # Grammatically valid but wordy / awkward phrasing -> VALID with optional suggestion
    awkward_valid = [
        ("She reads books every evening in order to learn.", "read"),
        ("It was a very very calm morning by the lake.", "calm"),
        ("We paused due to the fact that it started raining.", "pause"),
        ("I am knowing the answer already today.", "know"),
    ]
    for sent, target in awkward_valid:
        res = raman.evaluate_sentence_deterministic(sent, target)
        assert res["is_grammatically_valid"] is True, (sent, target, res)
        assert res["mandatory_issues"] == [], (sent, target, res)
        assert len(res["optional_suggestions"]) >= 1, (sent, target, res)
        assert res["original_sentence"] == sent


def test_sentence_coach_prompt_preserves_intent_and_separates_style():
    prompt = raman.RAMAN_MODES["sentence_coach"]["system_instruction"].lower()
    assert "mandatory" in prompt and "optional" in prompt
    assert "original sentence" in prompt
    assert "developer" in prompt
    assert "never mark a grammatically valid sentence as incorrect" in prompt
