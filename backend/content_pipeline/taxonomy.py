"""The seven Phase 2 categories, where each one is stored, and the planned volume.

Storage reuses the existing content model wherever it fits:

    scenarios            -> public.scenarios          (kind "scenario")
    confused_words       -> public.word_comparisons   (kind "comparison")
    phrasal_verbs        -> public.words, entry_type phrasal_verb    (kind "word")
    idioms_expressions   -> public.words, entry_type idiom / expression (kind "word")
    real_world_english   -> public.words, entry_type expression      (kind "word")
    listen_repeat        -> no table yet (kind "drill"; text-only, see docs/CONTENT_EXPANSION_PHASE2.md)
    listening            -> no table yet (kind "listening"; text-only)

Targets are ceilings, not quotas: a plan stops a subcategory when the model keeps repeating
itself (saturation) rather than padding it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

import scenarios as sc

from content_batches.library import LIBRARY_VERSION as DATASET_VERSION  # "library-2026-12-v2"
LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
# share of each level in a category whose content spans all levels
LEVEL_MIX = {"A1": 0.10, "A2": 0.20, "B1": 0.30, "B2": 0.25, "C1": 0.12, "C2": 0.03}


@dataclass(frozen=True)
class Sub:
    """One subcategory: what to brainstorm, which stored category / entry type it becomes."""
    slug: str
    label: str
    target: int
    store: str                       # scenario category, comparison focus, or words entry_type
    levels: Tuple[str, ...] = LEVELS
    brief: str = ""                  # guidance for the brainstorm prompt


@dataclass(frozen=True)
class Category:
    slug: str
    label: str
    kind: str                        # scenario | comparison | word | drill | listening
    target: int
    subs: Tuple[Sub, ...] = field(default_factory=tuple)
    importable: bool = True          # False: no production table exists yet

    def sub(self, slug: str) -> Sub:
        for s in self.subs:
            if s.slug == slug:
                return s
        raise KeyError(slug)


def _subs(rows) -> Tuple[Sub, ...]:
    return tuple(Sub(*r) for r in rows)


# A. Real-world scenarios: the user's 20 situation areas mapped onto the 25 stored categories
#    (migration 026 is live in production: run 49227503197 inserted all 100 v1 situations).
SCENARIO_SUBS = _subs([
    ("shopping-retail", "Shopping and retail", 55, "shopping", LEVELS, "buying, returns, sizes, payment, sales"),
    ("restaurants-cafes", "Restaurants and cafes", 55, "dining", LEVELS, "ordering, booking, dietary needs, paying the bill"),
    ("hotels-accommodation", "Hotels and accommodation", 50, "hotels", LEVELS, "check-in, room problems, short lets, hostels"),
    ("airports-transport", "Airports and transportation", 50, "transport", LEVELS, "flights, trains, buses, taxis, delays, tickets"),
    ("job-interviews", "Job interviews", 50, "job_interviews", ("A2", "B1", "B2", "C1", "C2"), "questions, strengths, salary, follow-up"),
    ("workplace", "Workplace communication", 50, "workplace", ("A2", "B1", "B2", "C1", "C2"), "colleagues, managers, tasks, feedback"),
    ("meetings", "Meetings", 45, "meetings", ("B1", "B2", "C1", "C2"), "agendas, contributing, interrupting, summarising"),
    ("presentations", "Presentations", 35, "presentations", ("B1", "B2", "C1", "C2"), "opening, signposting, questions"),
    ("customer-service", "Customer service", 50, "services", LEVELS, "helping customers, enquiries, service desks"),
    ("healthcare", "Healthcare interactions", 50, "health", LEVELS, "doctor, pharmacy, dentist, appointments, symptoms"),
    ("banking-finance", "Banking and financial services", 45, "services", ("A2", "B1", "B2", "C1"), "accounts, cards, transfers, loans"),
    ("education-university", "Education and university", 50, "education", LEVELS, "classes, tutors, enrolment, deadlines"),
    ("social-introductions", "Social introductions", 45, "meeting_people", ("A1", "A2", "B1", "B2"), "meeting new people, introductions"),
    ("friends-family", "Friends and family", 50, "social", LEVELS, "plans, invitations, news, celebrations"),
    ("telephone", "Telephone conversations", 50, "telephone", LEVELS, "calls, messages, bad lines, transfers"),
    ("online-meetings", "Online meetings", 45, "online", ("A2", "B1", "B2", "C1"), "video calls, audio problems, screen sharing"),
    ("travel-problems", "Travel problems", 50, "travel", LEVELS, "lost luggage, missed connections, cancellations"),
    ("emergencies", "Emergencies", 40, "emergencies", ("A2", "B1", "B2", "C1"), "accidents, theft, calling for help"),
    ("directions", "Asking for directions", 40, "directions", ("A1", "A2", "B1", "B2"), "finding places, maps, public transport"),
    ("complaints", "Making complaints", 50, "problem_solving", ("A2", "B1", "B2", "C1", "C2"), "faulty products, poor service, refunds"),
    ("negotiation", "Negotiation and problem solving", 45, "disagreements", ("B1", "B2", "C1", "C2"), "compromise, prices, terms, conflict"),
])

# B. Confused words: the focus is kept in the dataset metadata; the stored category is computed
#    from the items' parts of speech (content_batches.library.comparison_category).
COMPARISON_SUBS = _subs([
    ("everyday", "Commonly confused everyday words", 220, "everyday", LEVELS, "high-frequency pairs learners mix up"),
    ("grammar", "Grammar-related distinctions", 140, "grammar", LEVELS, "e.g. few/a few, since/for, used to/be used to"),
    ("spelling-sound", "Similar spelling and pronunciation", 160, "spelling", LEVELS, "homophones and near-homophones"),
    ("british-american", "British and American usage", 60, "regional", ("A2", "B1", "B2", "C1"), "only well-established differences"),
    ("formal-informal", "Formal and informal usage", 90, "register", ("B1", "B2", "C1", "C2"), "register-sensitive choices"),
    ("academic-exam", "Academic and exam vocabulary", 160, "academic", ("B2", "C1", "C2"), "IELTS / Cambridge / GRE-style confusions"),
    ("context", "Context-dependent meanings", 90, "context", ("B1", "B2", "C1", "C2"), "words whose choice depends on context"),
    ("phrasal-expressions", "Confusing phrasal verbs and expressions", 80, "phrasal", ("A2", "B1", "B2", "C1"), "e.g. look after/look for"),
])

PHRASAL_SUBS = _subs([
    ("everyday", "Everyday phrasal verbs", 380, "phrasal_verb", ("A1", "A2", "B1", "B2"), "home, routine, people, objects"),
    ("work-business", "Workplace and business", 220, "phrasal_verb", ("B1", "B2", "C1"), "projects, meetings, money"),
    ("travel-social", "Travel and social situations", 200, "phrasal_verb", ("A2", "B1", "B2"), "trips, plans, friends"),
    ("academic-advanced", "Academic and advanced", 200, "phrasal_verb", ("B2", "C1", "C2"), "study, argument, research"),
])

IDIOM_SUBS = _subs([
    ("everyday-idioms", "Everyday idioms", 300, "idiom", ("A2", "B1", "B2", "C1"), "widely used, not dated"),
    ("conversational", "Conversational expressions", 200, "expression", ("A2", "B1", "B2"), "fixed phrases used in speech"),
    ("workplace-business", "Workplace and business idioms", 180, "idiom", ("B1", "B2", "C1"), "office and business talk"),
    ("academic-advanced", "Academic and advanced expressions", 120, "expression", ("B2", "C1", "C2"), "writing and debate"),
    ("informal", "Informal expressions", 120, "expression", ("B1", "B2", "C1"), "casual speech, clearly labelled informal"),
    ("figurative", "Figurative language", 80, "idiom", ("B2", "C1", "C2"), "common metaphors and images"),
])

RWE_SUBS = _subs([
    ("small-talk", "Small talk", 110, "expression", ("A1", "A2", "B1", "B2"), "weather, weekends, news"),
    ("starting-ending", "Starting and ending conversations", 110, "expression", ("A1", "A2", "B1", "B2"), "openers and closers"),
    ("polite-requests", "Polite requests", 120, "expression", ("A1", "A2", "B1", "B2", "C1"), "asking for things and favours"),
    ("agreeing-disagreeing", "Agreeing and disagreeing", 120, "expression", ("A2", "B1", "B2", "C1"), "soft and strong forms"),
    ("opinions", "Giving opinions", 110, "expression", ("A2", "B1", "B2", "C1"), "stating and asking views"),
    ("uncertainty", "Expressing uncertainty", 90, "expression", ("A2", "B1", "B2", "C1"), "hedging, guessing"),
    ("apologising", "Apologising", 90, "expression", ("A1", "A2", "B1", "B2"), "apologies and replies"),
    ("responding", "Responding naturally", 130, "expression", ("A1", "A2", "B1", "B2"), "reactions, back-channelling"),
    ("workplace", "Workplace expressions", 140, "expression", ("A2", "B1", "B2", "C1"), "tasks, deadlines, help"),
    ("professional", "Professional communication", 130, "expression", ("B1", "B2", "C1", "C2"), "emails, formal calls"),
    ("informal", "Informal conversation", 110, "expression", ("A2", "B1", "B2", "C1"), "friends, casual chat"),
    ("messaging", "Texting and messaging", 90, "expression", ("A2", "B1", "B2"), "short written messages"),
    ("telephone", "Telephone English", 90, "expression", ("A2", "B1", "B2"), "calls and voicemail"),
    ("native-speaker", "Common native-speaker expressions", 60, "expression", ("B1", "B2", "C1"), "frequent idiomatic replies"),
])

DRILL_SUBS = _subs([
    ("words", "Individual words", 260, "word", ("A1", "A2", "B1", "B2", "C1"), "hard-to-say common words"),
    ("minimal-pairs", "Minimal pairs", 260, "minimal_pair", ("A1", "A2", "B1", "B2"), "one sound changes the meaning"),
    ("consonants", "Difficult consonant sounds", 180, "consonant", ("A1", "A2", "B1", "B2"), "th, r/l, v/w, clusters"),
    ("vowels", "Vowel contrasts", 180, "vowel", ("A1", "A2", "B1", "B2"), "ship/sheep, full/fool"),
    ("word-stress", "Word stress", 200, "word_stress", ("A2", "B1", "B2", "C1"), "stress shifts and patterns"),
    ("sentence-stress", "Sentence stress", 140, "sentence_stress", ("A2", "B1", "B2", "C1"), "content words, contrast"),
    ("intonation", "Intonation", 140, "intonation", ("A2", "B1", "B2", "C1"), "questions, lists, surprise"),
    ("connected-speech", "Connected speech", 120, "connected_speech", ("B1", "B2", "C1"), "assimilation, elision"),
    ("linking", "Linking", 120, "linking", ("A2", "B1", "B2", "C1"), "consonant to vowel, intrusive sounds"),
    ("reduced-forms", "Reduced forms", 120, "reduced_form", ("A2", "B1", "B2", "C1"), "gonna, wanna, weak forms"),
    ("everyday-sentences", "Short everyday sentences", 140, "sentence", ("A1", "A2", "B1"), "useful short sentences"),
    ("conversational-sentences", "Longer conversational sentences", 140, "long_sentence", ("B1", "B2", "C1"), "natural longer turns"),
])

LISTENING_SUBS = _subs([
    ("everyday-dialogues", "Short everyday dialogues", 150, "dialogue", ("A1", "A2", "B1"), "two speakers, daily life"),
    ("multi-speaker", "Conversations between several speakers", 110, "conversation", ("B1", "B2", "C1"), "three or more speakers"),
    ("announcements", "Announcements", 100, "announcement", ("A2", "B1", "B2"), "stations, airports, shops, schools"),
    ("short-stories", "Short stories", 100, "story", ("A2", "B1", "B2", "C1"), "simple narratives"),
    ("interviews", "Interviews", 100, "interview", ("B1", "B2", "C1"), "radio-style or job interviews"),
    ("workplace", "Workplace discussions", 110, "workplace", ("B1", "B2", "C1"), "team updates, problems"),
    ("educational", "Educational content", 110, "lecture", ("B1", "B2", "C1", "C2"), "short talks and explanations"),
    ("travel", "Travel conversations", 110, "travel", ("A2", "B1", "B2"), "bookings, problems, tours"),
    ("news-style", "News-style informational passages", 110, "news", ("B1", "B2", "C1", "C2"), "neutral factual reports"),
])

CATEGORIES: Dict[str, Category] = {c.slug: c for c in (
    Category("scenarios", "Real-world scenarios", "scenario", 1000, SCENARIO_SUBS),
    Category("confused_words", "Confused words", "comparison", 1000, COMPARISON_SUBS),
    Category("listen_repeat", "Listen and Repeat", "drill", 2000, DRILL_SUBS, importable=False),
    Category("listening", "Listening exercises", "listening", 1000, LISTENING_SUBS, importable=False),
    Category("real_world_english", "Real-world English", "word", 1500, RWE_SUBS),
    Category("phrasal_verbs", "Phrasal verbs", "word", 1000, PHRASAL_SUBS),
    Category("idioms_expressions", "Idioms and expressions", "word", 1000, IDIOM_SUBS),
)}

for _c in CATEGORIES.values():
    assert sum(s.target for s in _c.subs) == _c.target, _c.slug
for _s in SCENARIO_SUBS:
    assert _s.store in sc.CATEGORIES, _s.store


def level_targets(sub: Sub) -> Dict[str, int]:
    """Split a subcategory's target across its levels in proportion to LEVEL_MIX (largest
    remainder, so the parts add up exactly)."""
    weights = {lv: LEVEL_MIX[lv] for lv in sub.levels}
    total = sum(weights.values())
    raw = {lv: sub.target * w / total for lv, w in weights.items()}
    out = {lv: int(v) for lv, v in raw.items()}
    rest = sub.target - sum(out.values())
    for lv in sorted(raw, key=lambda k: raw[k] - out[k], reverse=True)[:rest]:
        out[lv] += 1
    return out


def plan_rows() -> List[Dict[str, object]]:
    """Every (category, subcategory, level, target) cell of the plan."""
    rows = []
    for c in CATEGORIES.values():
        for s in c.subs:
            for lv, n in level_targets(s).items():
                if n:
                    rows.append({"category": c.slug, "sub": s.slug, "level": lv, "target": n})
    return rows
