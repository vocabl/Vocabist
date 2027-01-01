| Group | Cases | Passed | Failed | Scoring criterion |
|---|---:|---:|---:|---|
| polysemous_contextual | 34 | 34 | 0 | validator decision, issue, kind and indices as labelled; held-out sentences: sense as labelled, zero confidently wrong senses, accuracy >= 0.75 per split |
| single_answer_mcq | 9 | 9 | 0 | validator decision, issue and kind as labelled (exactly one defensible option) |
| multiple_answer | 10 | 10 | 0 | validator as labelled; scoring: correct only when every key option and nothing else is picked |
| fill_in_blank_alternatives | 4 | 4 | 0 | interchangeable blank options converted to multi_select with the right indices |
| sentence_correctness | 16 | 16 | 0 | verdict type and corrected sentence as labelled; word page and Sentence Coach agree |
| answer_key_correctness | 15 | 15 | 0 | validator rejects bad keys; server scorer marks each typed answer as labelled |
| cefr_appropriateness | 4 | 4 | 0 | a 2+ level gap between item and learner is flagged; adjacent levels pass |
| explanation_accuracy | 5 | 5 | 0 | a missing explanation, or one that contradicts the key or describes another sense, is flagged |
| inflected_words | 4 | 4 | 0 | inflected / irregular forms recognised when deciding which sentences are valid |
| **total** | **101** | **101** | **0** | |

Held-out disambiguation (polysemy.disambiguate; each split is one gate case in polysemous_contextual):

| Split | Sentences | Correct | Confidently wrong | Uncertain (safe: multi-select / fallback) | Accuracy |
|---|---:|---:|---:|---:|---:|
| dev | 38 | 38 | 0 | 0 | 1.000 |
| test | 70 | 65 | 0 | 5 | 0.929 |
| test2 | 45 | 36 | 0 | 9 | 0.800 |
