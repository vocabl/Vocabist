"""Generation prompts (versioned: PROMPT_VERSION is stored with every generated record).

Two stages per item:
  brainstorm  a list of distinct briefs (a title, a headword set, a headword) for one plan cell,
              told which existing items to avoid: cheap, and duplicates are dropped before any
              full record is written;
  write       complete records for a few briefs, in a strict JSON shape, with one real example
              from the reviewed v1 library (content_batches) so the model copies its conventions.
Drills are small, so they are written in one stage.

The prompts forbid what the validators reject (invented origins, source or audio claims, URLs,
filler) so a model wastes fewer calls; the validators remain the actual gate.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

PROMPT_VERSION = "p2-2026-12-v4"

SYSTEM = (
    "You are an experienced writer of English-language teaching materials (CEFR A1-C2). You write natural, "
    "current, correct English that people really use. Rules: (1) Output one JSON object only, no prose, no code "
    "fences. (2) Never invent word origins or etymologies, never cite dictionaries or sources, never mention audio, "
    "recordings, URLs or that anything was verified. (3) British/American/other regional notes only for "
    "well-established, uncontroversial differences; otherwise leave them out. (4) Label register honestly "
    "(formal, neutral, informal). (5) No offensive, discriminatory, sexual, violent or misleading content; "
    "examples must be appropriate for adult and teenage learners worldwide. (6) Match vocabulary and sentence "
    "length to the requested CEFR level. (7) No filler phrases such as \"delve\" or \"in today's fast-paced world\". "
    "(8) Use straight apostrophes (') and curly quotes only inside explanations."
)


def _avoid(avoid: List[str], limit: int = 220) -> str:
    items = list(dict.fromkeys(a for a in avoid if a))[-limit:]
    return "; ".join(items) if items else "(none yet)"


def _msgs(user: str) -> List[Dict[str, str]]:
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


# ------------------------------------------------------------------ examples taken from the v1 library
def _model_q(q: Dict[str, Any]) -> Dict[str, Any]:
    opts = q["options"]
    out = {k: q[k] for k in ("type", "prompt", "sentence") if k in q}
    out.update({"correct": opts[q["answer"]], "wrong": [o for i, o in enumerate(opts) if i != q["answer"]],
                "explanation": q.get("explanation", "")})
    return out


def scenario_example() -> Dict[str, Any]:
    from content_batches import library_records
    r = next(r for _, r in library_records("scenarios") if r["id"] == "lib-chatting-with-a-neighbour")
    return {"title": r["title"], "objective": r["objective"], "context": r["context"], "dialogue": r["dialogue"],
            "questions": [_model_q(q) for q in r["questions"]], "vocabulary": r["vocabulary"],
            "key_expressions": r["key_expressions"], "reply": r["response_tasks"][0], "regional_notes": r["regional_notes"]}


def comparison_example() -> Dict[str, Any]:
    from content_batches import library_records
    r = next(r for _, r in library_records("comparisons") if r["id"] == "lib-hear-vs-listen")
    return {"headwords": r["headwords"], "spelling_confusion": False,
            "items": [{k: i[k] for k in ("headword", "part_of_speech", "meaning", "use", "grammar", "examples")} for i in r["items"]],
            "summary": r["summary"], "typical_errors": r["typical_errors"],
            "questions": [_model_q(q) for q in r["questions"]], "regional_notes": r["regional_notes"]}


def word_example(entry_type: str) -> Dict[str, Any]:
    from content_batches.expressions_p7 import EXPRESSIONS_P7
    if entry_type == "phrasal_verb":
        w = next(x for x in EXPRESSIONS_P7 if x["headword"] == "turn on")
        return {"headword": w["headword"], "meanings": [{"definition": m["definition"], "example": m["example"]} for m in w["meanings"]],
                "transitivity": w["phrasal"]["transitivity"], "separable": w["phrasal"]["separable"], "register": w["register"],
                "collocations": w["collocations"], "grammar_patterns": ["turn something on", "turn on something"],
                "common_mistake": "Say “turn it on”, not “turn on it”: a pronoun goes between the verb and the particle.",
                "related": w["related"], "regional_notes": [],
                "practice": {k: _model_q(v) for k, v in w["practice_items"].items()}}
    w = next(x for x in EXPRESSIONS_P7 if x["headword"] == "get to the point")
    return {"headword": w["headword"], "definition": w["simple_definition"], "example": w["example"],
            "easy_example": w["easy_example"], "register": w["register"], "literal_meaning": None,
            "dialogue": [{"speaker": "Ana", "text": "Sorry, I'm talking too much. Let me get to the point."},
                         {"speaker": "Ben", "text": "Sure. What do you need from us?"}],
            "collocations": [], "common_mistake": "Say “get to the point”, not “go to the point”.", "related": [],
            "regional_notes": [], "practice": {"context": _model_q(w["practice_items"]["context"])}}


LISTENING_EXAMPLE = {
    "title": "Booking a table for Friday",
    "speakers": [{"name": "Host", "role": "restaurant host"}, {"name": "Mia", "role": "customer"}],
    "transcript": [
        {"speaker": "Host", "text": "Good afternoon, Bella Cucina. How can I help?"},
        {"speaker": "Mia", "text": "Hi. I'd like to book a table for Friday evening, please."},
        {"speaker": "Host", "text": "Of course. For how many people?"},
        {"speaker": "Mia", "text": "Four, at about half past seven."},
        {"speaker": "Host", "text": "I'm sorry, we're full at half past seven. We have a table at eight o'clock."},
        {"speaker": "Mia", "text": "Eight is fine. Can we sit outside?"},
        {"speaker": "Host", "text": "Yes, if the weather is good. Can I have your name?"},
        {"speaker": "Mia", "text": "It's Mia Lopez."}],
    "questions": [
        {"type": "gist", "prompt": "Why does Mia call the restaurant?", "correct": "To book a table",
         "wrong": ["To order food for delivery", "To cancel a booking"], "explanation": "She says she would like to book a table.",
         "evidence": "I'd like to book a table for Friday evening"},
        {"type": "detail", "prompt": "How many people are in Mia's group?", "correct": "Four", "wrong": ["Two", "Eight"],
         "explanation": "She answers “Four” when the host asks how many people.", "evidence": "Four, at about half past seven."},
        {"type": "detail", "prompt": "What time is the table booked for?", "correct": "Eight o'clock",
         "wrong": ["Half past seven", "Seven o'clock"], "explanation": "Half past seven is full, so the host offers eight o'clock.",
         "evidence": "We have a table at eight o'clock."},
        {"type": "inference", "prompt": "When will they sit outside?", "correct": "Only if the weather is good",
         "wrong": ["Always on Fridays", "Only after nine"], "explanation": "The host says yes, if the weather is good.",
         "evidence": "Yes, if the weather is good."}],
    "variant": "international",
}

DRILL_FIELDS = {
    "word": 'text: one common word that is hard to say; sound: the difficult sound in IPA; examples: 2 short sentences using the word; tip',
    "minimal_pair": 'pair: two single words that differ in exactly one sound; sound: the two sounds in IPA, e.g. "/ɪ/ vs /iː/"; examples: one short sentence for each word; tip',
    "consonant": 'text: one word with the target consonant (or cluster); sound: the consonant in IPA; examples: 2 short sentences using the word; tip',
    "vowel": 'text: one word with the target vowel; sound: the vowel in IPA; examples: 2 short sentences using the word; tip',
    "word_stress": 'text: one word of 2+ syllables; stress: the same word with the stressed syllable in CAPITALS, e.g. "phoTOgraphy"; tip',
    "sentence_stress": 'text: one natural sentence; stress: the same sentence with the stressed words in CAPITALS; tip (why those words)',
    "intonation": 'text: one sentence or question; pattern: one of rising, falling, rise-fall, fall-rise; tip (what the tune means)',
    "connected_speech": 'text: one natural sentence; tip: which sounds change or disappear, e.g. "next door" -> /neks dɔː/',
    "linking": 'text: one natural sentence with linking between words; tip: where the words join',
    "reduced_form": 'text: one informal spoken sentence written in full; full_form: the full words (e.g. "going to"); reduced_form: how they sound (e.g. "gonna"); tip (when it is used; never in formal writing)',
    "sentence": 'text: one short everyday sentence of 3-12 words; tip',
    "long_sentence": 'text: one natural conversational sentence of 12-35 words; tip (where to pause)',
}
DRILL_EXAMPLE = {"pair": ["ship", "sheep"], "sound": "/ɪ/ vs /iː/",
                 "examples": ["The ship left the harbour at noon.", "The sheep are in the field."],
                 "tip": "Ship has a short, relaxed vowel. For sheep, spread your lips and make the vowel longer.",
                 "variant": "international"}


# ------------------------------------------------------------------ brainstorm
def brainstorm(kind: str, *, category_label: str, sub_label: str, sub_brief: str, level: str, n: int,
               avoid: List[str], entry_type: str = "") -> List[Dict[str, str]]:
    if kind == "scenario":
        ask = (f'{n} distinct, realistic situations a learner could meet, for the area "{sub_label}" ({sub_brief}), '
               f'suitable for CEFR {level}. Each a short title (max 8 words), e.g. "Returning a faulty kettle". '
               'Vary the place, the people and the problem. JSON: {"items": [{"title": "...", "situation": "one sentence"}]}')
    elif kind == "listening":
        ask = (f'{n} distinct listening texts of the type "{sub_label}" ({sub_brief}) for CEFR {level}. Each a short '
               'title. JSON: {"items": [{"title": "...", "situation": "one sentence"}]}')
    elif kind == "comparison":
        ask = (f'{n} distinct sets of 2 (sometimes 3) English words or expressions that learners really confuse, '
               f'in the group "{sub_label}" ({sub_brief}), for CEFR {level}. Only genuine confusions; no artificial '
               'pairs. JSON: {"items": [{"headwords": ["...", "..."], "why": "the confusion in one sentence"}]}')
    elif kind == "word":
        what = {"phrasal_verb": "phrasal verbs: a verb plus one or two particles only (up, out, off, on, in, down, over, "
                                "away, back, through, into, with, for, about ...), with no object or noun, e.g. \"put off\", "
                                "\"come up with\"", "idiom": "idioms",
                "expression": "fixed expressions or set phrases"}[entry_type]
        ask = (f'{n} distinct, widely used English {what} for "{sub_label}" ({sub_brief}), suitable for CEFR {level}. '
               'Current usage only; nothing dated or rare. Each headword is a complete phrase as people say it (for example '
               '"could you give me a hand"), never a frame with "..." or a placeholder. '
               'JSON: {"items": [{"headword": "...", "meaning": "a few words"}]}')
    else:
        raise ValueError(kind)
    return _msgs(f"Category: {category_label}.\nGive {ask}\nDo not repeat or rephrase any of these existing items: {_avoid(avoid)}.")


# ------------------------------------------------------------------ write
def write(kind: str, briefs: List[Dict[str, Any]], *, level: str, sub_label: str, entry_type: str = "",
          focus: str = "", genre: str = "") -> List[Dict[str, str]]:
    lines = json.dumps(briefs, ensure_ascii=False)
    if kind == "scenario":
        spec = ('{"records": [{"title", "objective" (one sentence, what the learner can do), "context" (2-4 sentences, '
                'the setting, second person), "dialogue": [{"speaker", "text"}] (6-12 natural lines; the learner is '
                '"You"), "questions": 4-5 items [{"type": one of natural_expression, complete_conversation, replace_word, '
                'correct_expression, formal_informal, collocation, meaning_in_context (use at least 3 different types), '
                '"prompt", "correct", "wrong": [2-3 plausible wrong options], "explanation"}], "vocabulary": 3-5 '
                '[{"headword": a word or phrase that appears in the context or dialogue, "note": a short learner '
                'definition}], "key_expressions": 3-5 lowercase phrases copied exactly from the dialogue, "reply": '
                '{"turn": "You", "prompt": a task asking the learner to answer one dialogue line, "target": a phrase '
                'from key_expressions, "model_answer": one sentence that uses the target}, "regional_notes": [] or '
                '[{"variant": american|british|australian|canadian|international, "note"}]}]}')
        ex = {"records": [scenario_example()]}
        task = (f'Write one complete situation for each brief below. Area: "{sub_label}". CEFR level: {level}. '
                'Rules for questions: never quote the right option (or its key words) in the prompt; every question has '
                'a one-sentence explanation; exactly one option is right. The reply task\'s model_answer must contain '
                'its target phrase word for word.')
    elif kind == "comparison":
        spec = ('{"records": [{"headwords": [...], "spelling_confusion": true only for spelling/sound confusions, '
                '"items": [{"headword", "part_of_speech", "meaning", "use" (when to choose it), "grammar" (the pattern), '
                '"examples": 2-3 sentences that use the headword}] (one item per headword, same order), "summary" (2-3 '
                'sentences: the real distinction), "typical_errors": 2-3 [{"wrong": a typical learner mistake, "right": the same sentence corrected}], "questions": 3-4 '
                '[{"prompt" with exactly one ____ blank, "correct": the right headword (or its correct form), "wrong": '
                'the other headword(s), "explanation"}], "regional_notes": []}]}')
        ex = {"records": [comparison_example()]}
        task = f'Write one comparison for each word set below. Group: "{sub_label}". CEFR level: {level}.'
    elif kind == "word" and entry_type == "phrasal_verb":
        spec = ('{"records": [{"headword" (verb + particle(s), lowercase), "meanings": 1-4 [{"definition", "example" '
                '(a natural sentence using the phrasal verb in that sense)}] (common senses of the SAME phrasal verb in '
                'one record), "transitivity": transitive|intransitive|both, "separable": true|false (null if '
                'intransitive), "register": formal|neutral|informal, "collocations": 2-4, "grammar_patterns": 1-3, '
                '"common_mistake": one sentence, "related": 0-3 phrasal verbs, "regional_notes": [], "practice": '
                '{"particle": {"sentence" with one ____ for the particle, "correct", "wrong": [3 other particles], '
                '"explanation"}, "order": {"correct": a sentence with a correct word order (pronoun object if '
                'separable), "wrong": [the same sentence with a wrong order], "explanation"}, "context": {"sentence" '
                'with one ____ for the whole phrasal verb, "correct": the phrasal verb in the right form, "wrong": [3 '
                'other phrasal verbs], "explanation"}}}]}')
        ex = {"records": [word_example("phrasal_verb")]}
        task = f'Write one entry for each phrasal verb below. Theme: "{sub_label}". CEFR level: {level}.'
    elif kind == "word":
        spec = ('{"records": [{"headword" (the complete expression exactly as people say it; never a frame with "..."), '
                '"definition" (plain, accurate), "example" (a natural sentence that uses the '
                'exact expression), "easy_example", "register": formal|neutral|informal, "literal_meaning": for idioms '
                'only, the literal picture in a few words, else null, "dialogue": 2-3 [{"speaker", "text"}] using the '
                'expression naturally, "collocations": 0-3 short phrases that CONTAIN the expression, "common_mistake": '
                'one sentence or null, "related": 0-3 plain expressions without quote marks, '
                '"regional_notes": [], "practice": {"context": {"sentence" with one ____ for the whole expression, '
                '"correct": the expression in the right form, "wrong": [3 other expressions], "explanation"}}}]}')
        ex = {"records": [word_example("idiom")]}
        what = "idiom" if entry_type == "idiom" else "expression"
        task = f'Write one entry for each {what} below. Theme: "{sub_label}". CEFR level: {level}.'
    elif kind == "listening":
        spec = ('{"records": [{"title", "speakers": [{"name", "role"}], "transcript": [{"speaker" (a name from '
                'speakers), "text"}] (natural spoken English; dialogue types use 2+ speakers, a "conversation" 3+; '
                'monologues such as announcements, stories, lectures and news use one speaker and several lines), '
                '"questions": 4-6 [{"type": gist|detail|inference|vocabulary|attitude|sequence (2+ different types), '
                '"prompt", "correct", "wrong": [2-3 plausible options], "explanation", "evidence": an exact quote of '
                'the transcript words that prove the answer}], "variant": international|american|british}]}')
        ex = {"records": [LISTENING_EXAMPLE]}
        lengths = {"A1": "60-120", "A2": "80-180", "B1": "120-260", "B2": "160-340", "C1": "200-420", "C2": "220-480"}
        task = (f'Write one listening exercise for each brief below. Type: "{sub_label}" ({genre}). CEFR level: {level}. '
                f'Transcript length: {lengths[level]} words (count them). Every question must be answerable from the '
                'transcript alone; "evidence" is copied word for word from one transcript line. 3 or 4 options, all '
                'different, of similar length and detail: the correct option must not be the longest one more often '
                'than the others. No word origins.')
    else:
        raise ValueError(kind)
    return _msgs(f"{task}\nBriefs: {lines}\nJSON shape: {spec}\nExample (shape and quality only; do not copy its "
                 f"content): {json.dumps(ex, ensure_ascii=False)}")


def drills(focus: str, *, sub_label: str, level: str, n: int, avoid: List[str]) -> List[Dict[str, str]]:
    return _msgs(
        f'Write {n} distinct pronunciation practice items for "{sub_label}" at CEFR {level}. Each item: '
        f'{DRILL_FIELDS[focus]}; variant: international (or british/american only if the item is about that accent). '
        'The tip is one or two sentences of practical advice for a learner (max 220 characters). Text that a learner '
        'repeats must be at most 200 characters; every sentence starts with a capital letter and ends with . ? or !. '
        f'Never repeat an item from this list. Do not repeat these existing items: {_avoid(avoid)}.\n'
        'JSON: {"records": [ ... ]}\n'
        f'Example of one minimal-pair item (shape only): {json.dumps(DRILL_EXAMPLE, ensure_ascii=False)}')
