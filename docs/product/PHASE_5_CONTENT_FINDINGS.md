# Phase 5 content findings

**Scope:**
- **Inspected:** all 523 vocabulary entries in the repository, as listed in
  `PHASE_5_CONTENT_INVENTORY.md`.
- **Not inspected:** production (Supabase) content, which this environment cannot reach.
- **Baseline:** commit `c660ceb`.
- **Corrections file:** `backend/content_corrections_data/phase5_corrections.json`.
- **Full machine-readable findings:** `docs/product/phase5/content_audit.json`.

## How the audit was done

Two separate passes:

1. **Deterministic checks.** `backend/content_audit_rules.py`, run over every entry by
   `python backend/tools/phase5_audit.py`.
   - **What it checks:**
     - empty and missing fields;
     - invalid CEFR and part-of-speech labels;
     - a first sense whose part of speech differs from the entry's;
     - circular definitions (ignoring the sentence frame, e.g. "To afford something means …");
     - verbs defined like nouns and the reverse;
     - examples that do not use the word or are not sentences;
     - malformed IPA;
     - self, duplicate and contradictory relations (including `word_family`);
     - A1/A2 words tagged as GRE/GMAT/SAT vocabulary;
     - duplicate headwords and examples, and inflected headwords;
     - optionally, level against a frequency list.
   - **Output:** every finding has the same evidence fields (entry, field, excerpt, problem,
     why, evidence, suggestion, confidence, severity, automatable).
   - **Read-only:** it never writes to content or a database.
2. **Editorial review.** The assistant read every entry: definition, example, part of
   speech, level, relations and notes.
   - **This is AI judgement, not dictionary verification.** Findings are labelled with how
     they were checked.
   - **Checked in a published reference:** six points, listed under "Corrections" and
     "Proposals" with their sources.
   - Everything else is marked "editorial review … not checked in a dictionary".

The deterministic pass cannot tell whether a definition is accurate. Most of the content
problems below were found by the editorial pass.

## Totals

| | Entries |
|---|---|
| Inspected | 523 (20 published seed, 503 awaiting review) |
| With every required field (headword, part of speech, level, definition, example) | 523 |
| With a deterministic finding of medium or higher severity, before → after | 72 → 0 |
| Corrected in this phase | 87 entries (104 field corrections) |
| Open editorial proposals | 19 (some cover several entries) |

Deterministic findings (without the frequency list), before → after:

| Code | Severity | Confidence | Before | After | Notes |
|---|---|---|---|---|---|
| `BASIC_WORD_TAGGED_ADVANCED_EXAM` | medium | high | 72 | 0 | A1/A2 words such as "class" and "bread" tagged GRE/GMAT/SAT; corrected |
| `DUPLICATE_RELATION` | low | high | 1 | 0 | "advocacy" listed twice (published word "advocate"); corrected |
| `RELATION_TARGET_NOT_IN_CONTENT` | low | high | 621 | 612 | Not an error: the target is shown as text, without a link |
| `EASY_EXAMPLE_SAME_AS_EXAMPLE` | low | high | 39 | 39 | Phase 7 expressions repeat the example as the easy example; the word page shows it once (`word_lesson.word_examples`) |
| `DEFINITION_TOO_SHORT` | low | low | 8 | 8 | Reviewed: "not difficult" (easy), "extremely tired" (exhausted) and similar are clear at their level; no change |
| **Total** | | | **741** | **659** | |

**Frequency signals (optional run).** The run used the Google 10,000 most frequent English
words list from GitHub, `first20hours/google-10000-english`. Its licence is unstated, so it is
not committed. It flagged 10 A2 words as not among the 10,000 most frequent:
apologize, complain, crowded, neighbour, noisy, polite, umbrella, uncomfortable, borrow, melt.
All 10 were reviewed and are ordinary A2 vocabulary. The list is web-based, uses US spelling
and treats "neighbour" as rare. No level was changed.

**Not found anywhere:** empty definitions or examples, invalid CEFR or part-of-speech values,
malformed IPA, self-relations, a word that is both synonym and antonym, duplicate headwords
across sources, examples that do not use the word, or verbs defined as nouns.

## Editorial findings by category

Counts are entries. Severity and confidence follow the framework in the brief.

| Category | Found | Corrected | Proposed | Main examples |
|---|---|---|---|---|
| Wrong synonyms (graded as correct quiz answers) | 19 entries | 15 entries (23 items) | 4 | fail→"lose", hot→"warm", cold→"cool", clean→"tidy", citizen→"resident", xenophobia→"nationalism", stakeholder→"shareholder", early→"ahead" (adverb), quantify→"numerate" (adjective), fiduciary→"trustee" (noun), egalitarian→"equalist" (not a word), sad→"un cheerful" |
| Wrong antonyms | 19 entries | 9 entries (16 items) | 10 (weak; editor decides) | quantify↔"approximate", replicate↔"alter", extrapolate↔"restrict", define↔"confuse", afford↔"owe", buy↔"give", surprised↔"expectant" |
| Definition / part of speech | 4 | 1 | 3 | "solid" (adjective) defined as a noun; corrected. "angry" defined with "mad"; "surprised" = "shocked"; "welfare" missing its main American sense |
| Misleading teaching notes | 4 | 1 | 2 (+1 unverified) | "novice: It's a noun, not an adjective" contradicts "a novice driver"; corrected. "guarantee" warranty note; "recommend you to visit" (unverified) |
| Word family | 5 | 4 | 1 | "novel" listed for novice, "customary" for customer, "fiducial" for fiduciary, "advocacy" twice; corrected. "criteria" is a plural, not a family member |
| Missing common sense | 2 | 0 | 2 | "welfare" (state payments), "depend" (rely on) |
| Exam claims | 210 | 72 | 1 (systemic) | Every word-bank entry has exam tags with no source; A1/A2 tags for GRE/GMAT/SAT removed |
| Exam reference data | 1 | 1 | 0 | SAT labelled "Scholastic Assessment Test"; the name has not stood for anything since 1997 |
| IPA accent | 54 | 0 (data) | 1 | Unlabelled British-only or American-only IPA. The app now labels it from its own symbols (see "Presentation"); the data needs dictionary-checked labels |
| Regional English | 3 | 0 | 1 | "pass → clear" (Indian English) graded as a synonym. "beat around the bush" and "a pinch of salt" already note the other variety (confirmed in Cambridge; no change) |
| Formatting | 1 | 1 | 0 | "i see what you mean" written with a lower-case "I" (id unchanged) |
| CEFR | 3 | 0 | 1 (low) | anguish, melancholy, euphoria at C2 may be C1; an editorial judgement, not changed |

By severity of the 104 corrections: high 8, medium 92, low 4. All are high confidence.

## Why the synonym and antonym errors matter most

The practice engine builds "Similar meaning" and "Opposite meaning" questions from the
first listed synonym or antonym and grades it as the correct answer. Before this phase it
would have marked these as correct:
- "fail → lose";
- "hot → warm";
- "citizen → resident";
- "xenophobia → nationalism";
- "quantify ↔ approximate".

A probe built every question for all 523 entries. It found no question with two defensible
answers: the distractor rules in `practice_engine.py` already exclude related words. The
problem was the answer itself. The test `test_corrected_pairs_are_never_graded_as_correct_answers`
keeps it fixed.

## Corrections (applied to repository content)

All 104 are listed with before/after values and evidence in `phase5_corrections.json`.

- **Published seed words (`seed_data.py`):**
  - "advocate": duplicate "advocacy" in `word_family`.
  - "novice": "novel" removed from `word_family`. The mistake note now reads "It is a noun,
    often used before another noun: a novice driver, a novice cook." Source:
    [Cambridge Learner's Dictionary](https://dictionary.cambridge.org/dictionary/learner-english/novice).
  - Exam "SAT": full name "SAT (College Board admission test)". Source:
    [College Board](https://blog.collegeboard.org/difference-between-sat-and-psat), which states
    the letters no longer stand for anything.
- **Word bank (`word_bank.json`, REVIEW):**
  - "solid": definition changed to "Firm and keeping its own shape; not a liquid or a gas."
  - 23 synonyms, 16 antonyms and 3 word-family items removed.
  - GRE/GMAT/SAT tags removed from 72 A1/A2 entries (104 tags).
  - Nothing was added or rewritten beyond the one definition.
- **Phase 7 expressions:** headword "I see what you mean". The id stays `i-see-what-you-mean`.

These changes do not reach production on deploy, because seeding never overwrites rows. To
apply them to a database the owner runs:

    cd backend
    python tools/apply_content_corrections.py            # dry run: lists apply / done / conflict / missing
    python tools/apply_content_corrections.py --apply    # writes only fields that still match "before"

The SAT exam row is printed for a manual change. The tool was not run against any database.

## Proposals (not applied)

The 19 proposals are in `phase5_corrections.json` → `proposals`. The most useful are:

- **Angry:** reword the definition without "mad".
- **Hypothesis:** remove "theory" as its graded synonym.
- **Welfare and depend:** add their missing main senses (welfare confirmed in
  [Cambridge](https://dictionary.cambridge.org/us/dictionary/english/welfare)).
- **IPA:** label each transcription US or UK from a dictionary, or hide it. Never generate IPA.
- **Exam tags:** have an editor justify every tag or remove it. Never present a tag as
  "frequently tested". (The app already says only "Appears in exam word lists".)
- **Weak antonyms:** decide on the remaining ten, such as study↔ignore and commute↔stay.
- **Recommend:** check the mistake note "not 'I recommend you to visit'". It is unverified:
  [Cambridge](https://dictionary.cambridge.org/grammar/british-grammar/recommend) only rules out
  "recommend to do".

## Learning effectiveness (WP4)

| Area | Finding | Action |
|---|---|---|
| Activity variety | 21 modes exist (meaning, recall, spelling, fill-in, context, collocation, word family, synonyms, listening, sentence writing …). The engine chooses them by the learner's state (`practice_engine.need`) | No change |
| Active recall | `definition_recall` and `spelling` ask for the answer without options | No change |
| Distractors | The full-content probe found no ambiguous questions | Kept as a test |
| Feedback | Shows right/wrong, the right answer, the explanation, the example sentence and why the chosen option is wrong (`AnswerFeedback`, `option_notes`) | No change |
| Review | FSRS-6 scheduling, review history and missed-word handling are unchanged | No change |
| Session ending | Answers, accuracy, words to practise again, "Practise N missed words" and Smart Review were already there. The link to today's goal was missing, and "N words practised" could be read as the daily goal | **Changed:** "N words in this session". A "Today so far" block shows the approved daily goal with words practised, new words learned and reviews completed. It reads `/home/summary` after the answers are saved and stores it under Home's cache key, so the numbers match Home exactly. Definitions from `97f6c62` are unchanged |
| Personalisation | Level, goals and daily minutes drive the plan; reading is ranked by level and known words | No change |

## Presentation (WP5)

- **Empty sections:** the word page already hides empty sections, so no change was needed.
- **IPA labels (changed):** an unlabelled IPA string is shown with "UK" or "US" when its own
  symbols belong to one accent. Examples: /kəʊˈhɪərənt/ is shown as "UK /kəʊˈhɪərənt/", and
  /ɡroʊ/ as "US /ɡroʊ/". Neutral strings are shown as stored.
  - Before, the same string was shown as "the" pronunciation to every learner.
  - This applies on the word page, the reader lookup and lesson cards (`src/utils/pronunciation.ts` `ipaLine`).
  - Repository effect: 47 entries now show "UK" and 7 show "US".
  - No transcription is created or converted.

## Limitations and next actions

- **Production content (owner):** run `content_inventory.py --database`, then the correction
  tool, in dry run first.
- **Human review (owner or editor):** 503 entries are still unreviewed AI drafts. Nothing in
  this phase publishes them.
- **IPA labels and recordings (owner):** a dictionary licence or a human editor is needed for
  verified US/UK labels and recordings.
- **Fluency checks (engineering, later):** examples were read for naturalness, but no automated
  check can confirm fluency. A native-speaker review of the B1–C2 word-bank examples (some are
  formal and academic, e.g. "denser" in an A1 example for "cold") is worthwhile.
