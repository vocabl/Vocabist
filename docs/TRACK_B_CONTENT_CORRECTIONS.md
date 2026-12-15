# Track B content: corrections and dispositions

All 2,560 imported records are REVIEW drafts in production.

The corrections below are committed as data in
`backend/content_library/v2/corrections/track-b-2026-12-15.json`: 42 corrections on 16 drills and 18 listening
exercises. They are applied only through the gated **Production content v2** stages:

- **`correct`:** a read-only plan. Each correction is classified as apply, already, conflict, or not REVIEW.
- **`correct-apply`:** writes the corrections.
  - It needs a fresh verified backup, the confirm word `correct-<kind>-drafts`, the plan's apply count and the
    owner's environment approval.
  - It runs as one transaction. Each UPDATE changes only a REVIEW, unreviewed row that still holds the exact old
    value. A row an editor has changed or published is refused, and the whole run rolls back.
  - Each change writes one `content_audit_log` row: action `correct`, REVIEW → REVIEW, the old and new value, the
    reason and the file hash.
  - The record stays REVIEW. Publishing is still an editor's decision in the review screens.

Words are not corrected this way: headword and level changes alter identity and are left to editors (Priority 2
below).

**Status (15 Dec 2026, 17:20 UTC):**
- the corrections are committed (`4f78c62`, CI green);
- the read-only plan for drills at the final data is run 49612033592 (the earlier 49598350754 at 4f78c62 was cancelled before it started). It waits behind the AI audit run 49581200291 for the owner's environment approval;
- applying needs backup → `correct-apply drills` (24 corrections) → backup → `correct-apply listening` (18). Each
  run needs the owner's approval.

**Not applied in production yet.** `docs/TRACK_B_RELEASE_VERIFICATION.md` records the runs when they happen.

## Priority 1: factually wrong pronunciation guidance (fix before publishing)

| Record | Problem | Proposed correction |
|---|---|---|
| `lr-successful` | Stress marked `SUCCESSful`, and the tip says "stress the first syllable". The word is stressed on the second syllable. | `sucCESSful`; tip: "Stress the second syllable: suc-CESS-ful." |
| `lr-academic` | `aCADEMic` covers two syllables, and the tip says "second syllable". | `acaDEMic` (a-ca-DEM-ic, third), new tip |
| `lr-agenda` | `AGENda` marks the first syllable, and the tip says so. | `aGENda`, new tip |
| `lr-parallelogram` | `PARAllelogram`, and the tip says "first syllable". | `paralLELogram` (par-a-LEL-o-gram), new tip |
| `lr-entrepreneur-c1` | `entrePRENEUR` covers two syllables, and the tip says "third syllable". | `entrepreNEUR` (fourth), new tip |
| `lr-architecture` | `ARchiTECTURE` marks two stresses. | `ARchitecture` |
| `lr-sophisticated` | `soPHistiCATED` marks two stresses (the tip is right). | `soPHISticated` |
| `lr-beginner` | `beGINNER` covers two syllables. | `beGINner` |
| `lr-i-have-an-important-meeting-today` | The tip credits the "h" of *have* with linking to *an*. It is the final /v/. | "The /v/ at the end of *have* joins the vowel in *an*: have‿an." |
| `lr-would-you-prefer-tea-or-coffee`, `lr-would-you-prefer-tea-coffee-or-juice`, `lr-are-you-coming-on-monday-tuesday-or-wednesday` | The pattern is `rising`, but a closed choice question ends with a fall, as the tips themselves say. | pattern `rise-fall` |
| `lr-architect`, `lr-bore`, `lr-entrepreneur` | The IPA mixes UK vowels with a rhotic final r. `lr-architect` and `lr-honest` also lack a stress mark. | The records are `variant: international`, so both standard forms are given, UK first and each stressed: `/ˈɑːkɪtekt/ or /ˈɑːrkɪtekt/`, `/bɔː/ or /bɔːr/` (and its tip explains the r), `/ˌɒntrəprəˈnɜː/ or /ˌɑːntrəprəˈnɜːr/`, `/ˈɒnɪst/ or /ˈɑːnɪst/`. |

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

- **Listening answer length (dispositioned).**
  - Measured over the 385 exercises:
    - the correct option is the uniquely longest in 1,174 of 1,911 questions (61%; chance 32%);
    - it is a **strong cue** in 523 questions (27%): the answer is at least 30% and 10 characters longer than every
      distractor;
    - 75 exercises have a strong cue in half or more of their questions.
  - The analysis is reproducible: `records.answer_length_cues`, with the figures in `docs/CONTENT_QA_TRACK_B.md`.
  - **Disposition:**
    - every affected exercise now carries the flag `answer_length_cue` in the admin review list and can be filtered
      by it;
    - the reviewer shortens the answer or lengthens a distractor while keeping the answer key and the evidence quote;
    - new generations are told to keep options of similar length, and the validator flags any cue.
  - These questions are not rewritten in bulk. A mechanical rewrite of 523 questions would trade one defect for
    unnatural options. The cue makes a question easier; it does not make it wrong.
- **Gist questions (corrected).**
  - The earlier figure, "99 gist questions ask for a detail", was a keyword screen. All 99 were read:
    - 81 ask for the situation or purpose ("Why does Leo call the airline?", "What are the speakers doing?"), which
      is a valid main-idea question;
    - **18** ask for one stated detail or an inference. They are reclassified, to `detail` (16) or `inference` (2),
      in the corrections file.
  - The answer keys and evidence are unchanged.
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
