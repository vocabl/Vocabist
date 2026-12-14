"""Phase 7 content batches. Every entry here was drafted with AI assistance for Vocabist and is
stored as provenance AI_GENERATED, so it is imported as REVIEW and needs a person's review
("I reviewed this") plus every other publish check before learners see it. Nothing in this
package is published automatically.

Registry used by the admin import routes: name -> list of entries.
"""
from content_batches.words_a1_a2 import WORDS_A1_A2
from content_batches.words_b1 import WORDS_B1
from content_batches.words_b2_c2 import WORDS_B2, WORDS_C1_C2
from content_batches.expressions_p7 import EXPRESSIONS_P7

WORD_BATCHES = {
    "p7-words-a1-a2": WORDS_A1_A2,
    "p7-words-b1": WORDS_B1,
    "p7-words-b2": WORDS_B2,
    "p7-words-c1-c2": WORDS_C1_C2,
    "p7-expressions": EXPRESSIONS_P7,
}
PROVENANCE = "AI_GENERATED"

# Real-world English and Easily Confused Words library (library.py). Imported as REVIEW,
# provenance AI_GENERATED, through POST /api/admin/library/import; published one by one.
from content_batches.library import LIBRARY_VERSION, comparison_category  # noqa: E402
from content_batches.rwe_everyday import RWE_EVERYDAY  # noqa: E402
from content_batches.rwe_work_study import RWE_WORK_STUDY  # noqa: E402
from content_batches.rwe_communication import RWE_COMMUNICATION  # noqa: E402
from content_batches.rwe_services_social import RWE_SERVICES_SOCIAL  # noqa: E402
from content_batches.confused_verbs import CONFUSED_VERBS  # noqa: E402
from content_batches.confused_nouns import CONFUSED_NOUNS  # noqa: E402
from content_batches.confused_adjectives import CONFUSED_ADJECTIVES  # noqa: E402
from content_batches.confused_adverbs import CONFUSED_ADVERBS  # noqa: E402
from content_batches.confused_prepositions import CONFUSED_PREPOSITIONS  # noqa: E402
from content_batches.confused_spelling import CONFUSED_SPELLING  # noqa: E402
from content_batches.confused_expressions import CONFUSED_EXPRESSIONS  # noqa: E402

SCENARIO_LIBRARY_V1 = {
    "lib-rwe-everyday": RWE_EVERYDAY,
    "lib-rwe-work-study": RWE_WORK_STUDY,
    "lib-rwe-communication": RWE_COMMUNICATION,
    "lib-rwe-services-social": RWE_SERVICES_SOCIAL,
}
COMPARISON_LIBRARY_V1 = {
    "lib-confused-verbs": CONFUSED_VERBS,
    "lib-confused-nouns": CONFUSED_NOUNS,
    "lib-confused-adjectives": CONFUSED_ADJECTIVES,
    "lib-confused-adverbs": CONFUSED_ADVERBS,
    "lib-confused-prepositions": CONFUSED_PREPOSITIONS,
    "lib-confused-spelling": CONFUSED_SPELLING,
    "lib-confused-expressions": CONFUSED_EXPRESSIONS,
}

# Second edition (Phase 2, library-2026-12-v2): accepted, validated and deduplicated records from
# backend/content_library/v2 (content_pipeline). The first edition above was imported to
# production in run 49227503197 and stays byte-identical, so a re-import of v1 is
# "skip_identical"; v2 batches are added after it, one per subcategory.
from content_batches import v2 as _v2  # noqa: E402

SCENARIO_LIBRARY = {**SCENARIO_LIBRARY_V1, **_v2.batches("scenarios")}
COMPARISON_LIBRARY = {**COMPARISON_LIBRARY_V1, **_v2.batches("confused_words")}
LIBRARIES = {"scenarios": SCENARIO_LIBRARY, "comparisons": COMPARISON_LIBRARY}
LIBRARIES_V1 = {"scenarios": SCENARIO_LIBRARY_V1, "comparisons": COMPARISON_LIBRARY_V1}


def library_records(kind: str):
    """(batch name, record) pairs for one library kind ("scenarios" or "comparisons"): v1 then v2."""
    return [(name, r) for name, batch in LIBRARIES[kind].items() for r in batch]


def library_records_v1(kind: str):
    """The first edition only (what production already holds)."""
    return [(name, r) for name, batch in LIBRARIES_V1[kind].items() for r in batch]


def all_entries():
    return [e for batch in WORD_BATCHES.values() for e in batch]
