# Track B content: correction proposal (not applied)

All 2,560 imported records are REVIEW drafts in production and stay exactly as imported. This file
proposes corrections for editors to make through the normal review screens:
- words in the Review Queue;
- listening and drills in Admin → Listening & drills.

An editor fixes a record while reviewing it, or rejects it with a reason. Nothing here is applied
automatically, and no record is rewritten or deleted.

The findings come from two passes:
- **Deterministic checks.** `backend/tools/content_v2_qa.py` runs them over all 2,569 dataset records. The
  production rows are stored exactly as in the dataset, as each import's verification confirmed.
  The report is `docs/CONTENT_QA_TRACK_B.md`, section "Heuristic warnings".
- **A seeded semantic sample.** 36 words, 4 listening exercises with all 21 of their questions, and
  24 drills (2 per focus), each read in full.

## Priority 1: factually wrong pronunciation guidance (fix before publishing)

| Record | Problem | Proposed correction |
|---|---|---|
| `lr-successful` | Stress marked `SUCCESSful`, and the tip says "stress the first syllable". The word is stressed on the second syllable. | `sucCESSful`; tip: "Stress the second syllable: suc-CESS-ful." |
| `lr-academic` | `aCADEMic`: the capitals cover two syllables. | `acaDEMic` (a-ca-DEM-ic) |
| `lr-agenda` | `AGENda` marks the first syllable. | `aGENda` |
| `lr-parallelogram` | `PARAllelogram` | `paraLELlogram` (pa-ra-LEL-lo-gram) |
| `lr-entrepreneur-c1` | `entrePRENEUR` covers two syllables. | `entrepreNEUR` |
| `lr-architecture` | `ARchiTECTURE` marks two stresses. | `ARchitecture` |
| `lr-sophisticated` | `soPHistiCATED` marks two stresses. | `soPHIsticated` |
| `lr-beginner` | `beGINNER` covers two syllables. | `beGINner` |
| `lr-i-have-an-important-meeting-today` | The tip credits the "h" of *have* with linking to *an*. It is the final /v/. | "The /v/ at the end of *have* joins the vowel in *an*: have‿an." |
| `lr-would-you-prefer-tea-or-coffee`, `lr-would-you-prefer-tea-coffee-or-juice`, `lr-are-you-coming-on-monday-tuesday-or-wednesday` | The pattern is `rising`, but a closed choice question ends with a fall, as the tips themselves say. | pattern `rise-fall` |
| `lr-architect`, `lr-bore`, `lr-entrepreneur` | The IPA mixes UK vowels with a rhotic final r. `lr-architect` and `lr-honest` also lack a stress mark. | Pick one accent per record: `/ˈɑːkɪtekt/`, `/bɔː/`, `/ˌɒntrəprəˈnɜː/`, `/ˈɒnɪst/` (UK). |

## Priority 2: wrong or misleading word entries

| Record | Problem | Proposed correction |
|---|---|---|
| phrasal verb "homing in on" | Not the base form. The headword is a progressive form. | "home in on" (the example can stay) |
| Real-world English "Pouring down" | An -ing fragment, capitalised. | "it's pouring (down)", lower case |
| idiom "metaphorical language" | A technical term, not an idiom. | Reject, or re-type it as a word in an academic collection. |
| phrasal verb "break out" | Marked A1. | B1 |
| phrasal verb "speak up" | Marked C2, and defined only as "boldly". | B1; add the "speak more loudly" sense. |
| "fair enough", "please confirm receipt of this email", "cut in", "refer to", "go along with" | CEFR looks one or two bands too high (C1/C2). | B1–B2 after an editor's check |

## Priority 3: systematic issues (reviewers' checklist, not record by record)

- **Listening answer length.** In 61% of the 1,911 questions, the correct option is the uniquely
  longest; chance would be 32%. The share rises with level, to 70% at C1. A learner can guess by
  length. When reviewing, shorten the answer or lengthen the distractors so lengths vary.
- **Gist questions.** 99 of the 376 "gist" questions ask for a detail rather than the main idea.
  Example: "What happens when a massive star runs out of nuclear fuel?" in
  `ls-the-science-of-black-holes`. Re-label them as `detail` or rewrite them.
- **Attitude questions.** Some are weakly supported. For example, "Fascinated and explanatory" is
  supported by an evidence line that only says "Good morning". Check that the evidence actually
  shows the attitude.
- **Phrasal verbs typed as expressions.** 45 verb + particle entries sit outside the Phrasal verbs
  collection as expressions (for example "work out", "catch up", "look into", "step up"). They
  don't appear under the app's Phrasal verbs filter. Re-type them when reviewing, or accept them
  as functional expressions.
- **Headword capitalisation.** 121 headwords are capitalised ("Sorry", "Take care"). Keys are
  case-insensitive, so lookup works, but display is inconsistent. Prefer lower case except for
  "I".
- **Minimal-pair examples.** "Pot is on the fire." and "Bat flies at night." lack an article.
- **Pronunciation detail.** All 1,032 drills carry `pronunciation_detail_needs_expert_check`, and
  none had the NVIDIA pre-check. A phonetics-aware reviewer should publish drills in batches by
  focus.

## What passed

All 2,569 dataset records pass the validators. There are no duplicates and no headword in two
collections.

Listening:
- every answer key is in range, and every evidence quote is found in its transcript;
- no position bias: the answer is option 1, 2 or 3 at 31–32% each;
- the dialogue, news, lecture and story samples read naturally and match their levels.

Drill IPA uses IPA characters only. The sampled words have accurate definitions and natural
examples, apart from the entries listed above.
