# Vocabulary expansion plan

The aim is quality over word count. Every new entry is reviewed by a person before it is published. Nothing below
is published automatically.

## Where we are (exact, repository content; `docs/CONTENT_QUALITY_REPORT.md`)

| Source | Entries | Publishable now | Notes |
|---|---|---|---|
| Seed words (published at startup) | 20 | 20 | B1 2, B2 10, C1 8: no A1, A2 or C2 |
| Word bank (AI-written, REVIEW) | 210 | 0 | A1-B2 36 each, C1 33, C2 33; every entry needs a person's review |
| Expressions (curated, REVIEW) | 20 | 20 once imported and reviewed | A2 4, B1 11, B2 5 |
| Comparisons (curated, REVIEW) | 6 | 6 once imported and reviewed | A2 3, B1 2, B2 1 |
| Scenarios (curated, REVIEW) | 12 | 12 once reviewed | A2 2, B1 6, B2 3, C1 1 |

Production holds more published words (imports and earlier reviews). Run `tools/content_inventory.py --database`
for its numbers. This environment cannot reach production.

**Audit findings in the word bank.**
- No blocking content errors: 0 self-references, 0 duplicates, 0 circular definitions, 0 examples without the word.
- 51 entries have IPA showing one accent in an unlabelled field (44 British markers, 7 American).
- 6 example openings are templated.
- All 210 lack collocations, register and grammar patterns, and have a single sense.
- 22 noun antonyms remain to be checked.

## Review order (highest value first)

1. **The word bank's A1-A2 (72 entries).** Smallest editorial effort per entry, and the biggest gap, because there is
   no published A1 or A2 seed vocabulary. For each entry:
   - confirm the sense and the definition;
   - add 2-3 real collocations;
   - set the register;
   - split senses where needed (for example *class*: group or lesson; *pass*: succeed or hand);
   - move IPA into `phonetic_us` / `phonetic_uk` only from a source that labels the accent.
2. **Import and review the 20 expressions and 6 comparisons.** They are already gate-clean, so review is quick.
3. **B1-B2 word bank (72).** The core of most learning paths.
4. **C1-C2 word bank (66).** Check register (many are formal or technical) and trim near-synonym lists.
5. **New curated batches**, written by hand, ~20 per batch, each reviewed before the next:

| Batch | Content | Target |
|---|---|---|
| E1 | phrasal verbs A2-B1: work and daily life (pick up, find out, check in, fill in, take off, turn on/off) | 15 |
| E2 | expressions for conversation (I see what you mean, that makes sense, it depends, by the way) | 15 |
| C1 | confused words (lose/loose, fewer/less, economic/economical, rise/raise, lie/lay, especially/specially) | 6 |
| W1 | A1 everyday nouns and verbs with collocations | 30 |
| W2 | B2-C1 professional and academic vocabulary (allocate, stakeholder, robust evidence, mitigate) | 25 |
| W3 | C2 reading vocabulary with real senses (nuance, ostensibly, tacit) | 15 |

## Rules for every batch

- One sense per meaning. Each example uses that sense, at the entry's CEFR level, in a realistic situation.
- Collocations must be attested and natural. Leave the field empty rather than invent one.
- Antonyms only for true opposites, never forced onto nouns or idioms.
- Word families are derivations only (no inflections, never the word itself).
- Phrasal verbs: transitivity and separability come from a learner's dictionary, with a word-order item for every
  transitive verb.
- Regional notes are labelled by variety, never by country.
- IPA and audio carry an accent label only when the source labels it.
- `AI_GENERATED` content needs "I reviewed this" plus every other gate check. Bulk approval cannot skip the gate.
