# AI preliminary review of the similarity-floor sample

**Classification: AI-assisted preliminary annotation. These are not human ratings and not human-review evidence.**
The human review in `docs/ai/SIMILARITY_FLOOR_RECALIBRATION.md`, section 9, has not been done. No file here replaces
it, names a reviewer, or reports an agreement statistic (no Cohen's or Fleiss' kappa).

## Status: waiting for the workbook

The AI preliminary review workbook `docs/ai/reviews/Vocabist_AI_Preliminary_Review_200_Items.xlsx` is not in the
repository. On 2026-12-13 it was on no branch, not attached to PR #12, and not in the workspace. Until it is
committed, these files cannot be produced:

* `annotations.json`
* `annotations.csv`
* `original_ai_labels.csv`
* `validation_report.md`

They were not created from guesses.

## What is here

| File | What it is |
|---|---|
| `validator_assessment.json` | An independent AI rubric assessment of all 200 blinded items. Each has a label (2 / 1 / 0 / X), item-specific reasoning, a confidence (112 high, 77 medium, 11 low) and an adjudication flag (16 items). The labels are 147 × 0, 33 × 1, 20 × 2 and no X. It used only `../human_review/items.json`, the rubric, and each candidate word's corpus entry (part of speech, simple definition). It did not use `unblinding.json`, buckets, policies, scores, benchmark judgements or the query fixtures. It was written before the workbook was seen, so it is not anchored on the workbook's labels. |
| `../../../../tools/ai_review_validate.py` | The offline, stdlib-only validator. It reads the workbook's "AI Preliminary Review" sheet and checks it against `items.json`: exactly the 200 ids, no duplicates, and identical query and word for every item. It validates every label against the rubric and records each correction against the assessment (original labels kept). It flags items for human adjudication and writes the four outputs deterministically. |

## Finishing the work once the workbook is committed

```
cd backend
python tools/ai_review_validate.py          # writes annotations.json/.csv, original_ai_labels.csv, validation_report.md
python tools/ai_review_validate.py --check  # must report: committed outputs reproduced exactly
python -m pytest -q tests/test_ai_review_validate.py
```

The validator refuses to write anything when:
* the workbook is missing or has no "AI Preliminary Review" sheet;
* it has no item, query, word and label columns;
* it has missing, extra or duplicate item ids;
* any query or word differs from the sample.

The unblinding file stays closed; the validator refuses any input whose name contains "unblinding".

## Rubric interpretation used by the assessment

* **Cloze queries (`___`).** A word that completes the sentence naturally is rated 2; several completions can be
  natural, and those items are flagged `open_cloze`. A word that fits only awkwardly, through another word form, or in
  an unlikely sense is rated 1. A word that cannot fill the slot is rated 0, even when topically related.
* **Description queries.** 2 means the described word or a true synonym. 1 means a near-synonym, a broader or related
  term, the same word family, or a commonly confused word. 0 means unrelated or only loosely topical.
* **Repeated query words.** A candidate that repeats a query word is judged on whether it answers the query, and is
  flagged `repeats_query_word`.

The rubric itself does not settle these ambiguities; human reviewers should confirm them before reviewing. The
validating assistant also wrote the 64 description queries in PR #11, which is a possible bias.
