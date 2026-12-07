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


def all_entries():
    return [e for batch in WORD_BATCHES.values() for e in batch]
