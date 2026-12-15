"""Track B content QA (read-only, deterministic, no network, no database).

    python tools/content_v2_qa.py              # summary as JSON
    python tools/content_v2_qa.py --markdown --out ../docs/CONTENT_QA_TRACK_B.md

Audits every Track B record in content_library/v2 (real_world_english, idioms_expressions,
phrasal_verbs, listening, listen_repeat):

  validator      the same validator the generator used (content_pipeline.records), re-run now
  duplicates     exact identity and near-duplicate text inside each collection (content_pipeline.dedup),
                 and word headwords that appear in more than one collection
  answer keys    listening: answer index in range, evidence quoted from the transcript, how often each
                 option position is the answer (a strong position bias is easy to game)
  IPA            drill "sound" values: only IPA characters, slashes or brackets; UK- or US-only markers
                 (the app labels every IPA as an unchecked guide either way)
  repetition     the same opening words or the same tip reused across many records

Nothing is changed. The output only reports; reviewers still check every record before publishing.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)

from content_pipeline import dataset, dedup, records as R  # noqa: E402
from content_pipeline import normalize as nz  # noqa: E402

CATEGORIES = ("real_world_english", "idioms_expressions", "phrasal_verbs", "listening", "listen_repeat")
KIND = {"real_world_english": "word", "idioms_expressions": "word", "phrasal_verbs": "word",
        "listening": "listening", "listen_repeat": "drill"}
# IPA for English inside /slashes/ or [brackets]: IPA letters (ASCII ones too, except c, q, x and y,
# which English transcriptions do not use), length and stress marks, spaces, the tie bar, "/ /" lists
IPA_ALLOWED = re.compile(r"^\s*[/\[][/\[\]\s.ˈˌːˑ‿͡()abd-pr-wzæɑɒɐɔəɚɛɜɝɪʊʌθðʃʒŋɹɾʔʤʧɫʍχɡɘɵɤʉ̃ʲˀ\-,|]*[/\]]\s*$")
UK_IPA = re.compile(r"ɒ|əʊ")
US_IPA = re.compile(r"oʊ|ɝ|ɚ|ɾ")
REPEAT_MIN = 6
CORRECTIONS = os.path.join(BACKEND, "content_library", "v2", "corrections", "track-b-2026-12-15.json")         # an opening or tip shared by this many records is listed


def _validate(kind: str, rec: Dict[str, Any], known: set) -> Dict[str, Any]:
    if kind == "word":
        return R.validate_word(rec, known_headwords=known)
    return R.VALIDATORS[kind](rec)


def _opening(text: str, n: int = 3) -> str:
    return " ".join(nz.norm_text(text).split()[:n])


def audit_category(cat: str) -> Dict[str, Any]:
    kind = KIND[cat]
    entries = dataset.load(cat)
    recs = [e["record"] for e in entries]
    known = {nz.headword_key(r.get("headword")) for r in recs if r.get("headword")}
    problems, flags = Counter(), Counter()
    failing: List[Dict[str, Any]] = []
    for r in recs:
        v = _validate(kind, r, known)
        for p in v["problems"]:
            problems[p] += 1
        for f in v["flags"]:
            flags[f] += 1
        if v["problems"]:
            failing.append({"id": r.get("id") or r.get("headword"), "problems": v["problems"]})
    ix = dedup.Index(kind)
    dups = []
    for r in recs:
        hit = ix.check(r)
        if hit:
            dups.append({"id": r.get("id") or r.get("headword"), **hit})
        ix.add(r)
    out: Dict[str, Any] = {
        "category": cat, "kind": kind, "records": len(recs),
        "by_level": dict(sorted(Counter(r.get("level") or r.get("cefr") for r in recs).items())),
        "validator": {"passing": len(recs) - len(failing), "failing": len(failing),
                      "problems": dict(problems.most_common()), "examples": failing[:10]},
        "review_flags": dict(flags.most_common()),
        "duplicates": {"count": len(dups), "items": dups[:20]},
        "precheck": dict(Counter(((e.get("meta") or {}).get("precheck") or {}).get("outcome") or "none" for e in entries).most_common()),
        "models": dict(Counter((e.get("meta") or {}).get("model") or "unknown" for e in entries).most_common()),
    }
    if kind == "listening":
        out["answers"] = _listening_answers(recs)
        out["by_genre"] = dict(Counter(r.get("genre") for r in recs).most_common())
        out["repetition"] = _repeats([" ".join(t.get("text", "") for t in (r.get("transcript") or [])[:1]) for r in recs])
    elif kind == "drill":
        out["ipa"] = _ipa(recs)
        out["by_focus"] = dict(Counter(r.get("focus") for r in recs).most_common())
        out["repetition"] = {"tips": _repeats([r.get("tip") or "" for r in recs], whole=True),
                             "texts": _repeats([r.get("text") or "" for r in recs], whole=True)}
    else:
        out["repetition"] = _repeats([r.get("example") or "" for r in recs])
        out["entry_types"] = dict(Counter(r.get("entry_type") for r in recs).most_common())
    return out


def _listening_answers(recs: List[Dict[str, Any]]) -> Dict[str, Any]:
    position, by_len, bad_index, no_evidence, questions = Counter(), Counter(), [], [], 0
    for r in recs:
        full = nz.norm_text(" ".join(t.get("text", "") for t in r.get("transcript") or []))
        for i, q in enumerate(r.get("questions") or []):
            questions += 1
            opts, a = q.get("options") or [], q.get("answer")
            if not isinstance(a, int) or not (0 <= a < len(opts)):
                bad_index.append(f"{r.get('id')}#{i}")
                continue
            position[a] += 1
            by_len[len(opts)] += 1
            ev = nz.norm_text(q.get("evidence"))
            if not ev or ev not in full:
                no_evidence.append(f"{r.get('id')}#{i}")
    total = sum(position.values()) or 1
    share = {str(k): round(v / total, 3) for k, v in sorted(position.items())}
    return {"questions": questions, "answer_position_share": share, "options_per_question": dict(sorted(by_len.items())),
            "answer_index_out_of_range": bad_index[:20], "evidence_not_in_transcript": no_evidence[:20],
            "position_bias": max(share.values(), default=0) > 0.45}


def _ipa(recs: List[Dict[str, Any]]) -> Dict[str, Any]:
    with_sound = [r for r in recs if r.get("sound")]
    bad = [{"id": r["id"], "sound": r["sound"]} for r in with_sound if not IPA_ALLOWED.match(str(r["sound"]))]
    uk = [r["id"] for r in with_sound if UK_IPA.search(str(r["sound"]))]
    us = [r["id"] for r in with_sound if US_IPA.search(str(r["sound"]))]
    return {"with_ipa": len(with_sound), "non_ipa_characters": bad[:20], "non_ipa_count": len(bad),
            "uk_markers": len(uk), "us_markers": len(us), "verified_by_phonetician": 0,
            "syllables_present": sum(1 for r in recs if r.get("syllables"))}


def _repeats(texts: List[str], whole: bool = False) -> Dict[str, int]:
    c = Counter((nz.norm_text(t) if whole else _opening(t)) for t in texts if t and t.strip())
    return {k: n for k, n in c.most_common(10) if n >= (2 if whole else REPEAT_MIN)}


def cross_collection_headwords() -> List[Dict[str, Any]]:
    seen: Dict[str, List[str]] = defaultdict(list)
    for cat in ("real_world_english", "idioms_expressions", "phrasal_verbs"):
        for r in dataset.records(cat):
            seen[dedup.identity("word", r)].append(cat)
    return [{"identity": k, "collections": v} for k, v in sorted(seen.items()) if len(v) > 1]


# ------------------------------------------------------------------ heuristic warnings (Track B closure review)
PARTICLES = {"up", "down", "off", "on", "out", "in", "over", "back", "away", "through", "around", "about", "along",
             "forward", "into", "after", "across", "by", "apart", "ahead"}
# a confirmed defect: listed by id in docs/TRACK_B_CONTENT_CORRECTIONS.md, still REVIEW in production
CONFIRMED_STRESS_ERRORS = {"lr-academic", "lr-agenda", "lr-parallelogram", "lr-entrepreneur-c1", "lr-architecture",
                           "lr-sophisticated", "lr-successful", "lr-beginner"}


def heuristics() -> Dict[str, Any]:
    """Warnings a reviewer should look at. Deterministic, never blocking: each needs a person's judgement."""
    words = [(c, r) for c in ("real_world_english", "idioms_expressions", "phrasal_verbs") for r in dataset.records(c)]
    w = {
        "phrasal_headword_not_base_form": sorted(r["id"] if r.get("id") else r["headword"] for c, r in words
                                                 if c == "phrasal_verbs" and re.match(r"^\w+ing\b", r["headword"])
                                                 and not re.match(r"^(bring|ring|sing)\b", r["headword"])),
        "headword_ing_form_elsewhere": sorted(r["headword"] for c, r in words if c != "phrasal_verbs"
                                              and re.match(r"^[A-Za-z]+ing\s", r["headword"])
                                              and r["headword"].split()[0].lower() not in ("bearing", "nothing", "something", "being", "thing")),
        "verb_particle_outside_phrasal_collection": sum(1 for c, r in words if c != "phrasal_verbs" and r.get("entry_type") != "phrasal_verb"
                                                        and len(r["headword"].split()) in (2, 3) and r["headword"].split()[1] in PARTICLES),
        "capitalised_headwords": sum(1 for c, r in words if r["headword"][:1].isupper() and not re.match(r"^I(\b|'|’)", r["headword"])),
        "headword_ends_with_punctuation": sum(1 for c, r in words if re.search(r"[?.!]$", r["headword"])),
    }
    qs = [(r, q) for r in dataset.records("listening") for q in r.get("questions") or []]
    longest = sum(1 for r, q in qs if [len(o) for o in q["options"]].count(max(len(o) for o in q["options"])) == 1
                  and len(q["options"][q["answer"]]) == max(len(o) for o in q["options"]))
    chance = sum(1 / len(q["options"]) for r, q in qs) / max(1, len(qs))
    gist_not_main = sum(1 for r, q in qs if q["type"] == "gist" and not any(
        k in q["prompt"].lower() for k in ("main", "mainly", "about", "purpose", "topic", "overall", "why is", "what is the")))
    cues = {r["id"]: R.answer_length_cues(r["questions"]) for r in dataset.records("listening")}
    li = {"questions": len(qs), "correct_option_uniquely_longest": longest, "share": round(longest / max(1, len(qs)), 3),
          "chance": round(chance, 3),
          # strong cue: the answer is at least 30% and 10 characters longer than every distractor (flag answer_length_cue)
          "answer_length_cue_questions": sum(len(v) for v in cues.values()),
          "exercises_with_a_cue_in_half_or_more_questions": sorted(i for i, v in cues.items()
                                                                   if v and len(v) * 2 >= len(next(r for r in dataset.records("listening") if r["id"] == i)["questions"])),
          # keyword screen for "gist" prompts that do not ask for the main idea; each was read in the closure review:
          # 18 test a detail or an inference and are reclassified by the corrections file, the rest ask for the situation
          # or purpose (a valid gist question)
          "gist_prompts_screened": gist_not_main,
          "gist_reclassified_by_corrections": sum(1 for c in json.load(open(CORRECTIONS))["corrections"]
                                                  if c["kind"] == "listening" and c.get("key") == "type" and c["from"] == "gist")}
    drills = dataset.records("listen_repeat")
    into = [r for r in drills if r["focus"] == "intonation"]
    d = {
        # a closed choice question ("tea or coffee?") ends with a fall: rise-fall, not rising
        "intonation_choice_question_marked_rising": sorted(r["id"] for r in into if r.get("pattern") == "rising"
            and re.search(r"\bor\b[^?]*\?$", r["text"]) and re.search(r"\bfall", r["tip"].lower())),
        "ipa_mixes_uk_vowels_with_rhotic_r": sorted(r["id"] for r in drills if r.get("sound")
            and re.search(r"(ɒ|əʊ|ɜː|ɑː|ɔː)", r["sound"]) and re.search(r"(ɜːr|ɑːr|ɔːr|ɚ|ɝ)", r["sound"])),
        "word_stress_span_over_one_syllable": sorted(r["id"] for r in drills if r["focus"] == "word_stress" and r.get("stress")
            and any(len(re.findall(r"[aeiouy]+", u.lower().rstrip("e"))) > 1 for u in re.findall(r"[A-Z]{2,}", r["stress"]))),
        "ipa_without_stress_mark_multisyllable": sorted(r["id"] for r in drills if r.get("sound") and "ˈ" not in r["sound"]
            and " vs " not in r["sound"] and " or " not in r["sound"] and len(re.findall(r"[aeiouæɑɒɐɔəɛɜɪʊʌ]+", r["sound"])) > 1 and len(r["text"].split()) == 1),
        "stress_marking_confirmed_wrong": sorted(CONFIRMED_STRESS_ERRORS & {r["id"] for r in drills}),
        "minimal_pair_example_without_article": sorted(r["id"] for r in drills if r["focus"] == "minimal_pair"
            for e in (r.get("examples") or []) if re.match(r"^(Bat|Pot|Cat|Ship|Sheep|Bed|Bad|Pen|Pan|Hat|Hut)\s", e)),
    }
    return {"words": w, "listening": li, "drills": d}


def run() -> Dict[str, Any]:
    cats = {c: audit_category(c) for c in CATEGORIES}
    return {"dataset_version": dataset.DATASET_VERSION,
            "total_records": sum(c["records"] for c in cats.values()),
            "categories": cats, "cross_collection_headwords": cross_collection_headwords(), "heuristics": heuristics()}


def markdown(rep: Dict[str, Any]) -> str:
    L = ["# Track B content QA", "",
         "Generated by `python backend/tools/content_v2_qa.py --markdown --out docs/CONTENT_QA_TRACK_B.md` from `backend/content_library/v2`. "
         "Deterministic and read-only: no network, no database, no AI. Every record still needs a person's review "
         "before it is published.", "",
         f"Records audited: **{rep['total_records']}**.", "",
         "| Collection | Records | Validator passing | Failing | Duplicates | Levels |", "|---|---|---|---|---|---|"]
    for c in rep["categories"].values():
        L.append(f"| {c['category']} | {c['records']} | {c['validator']['passing']} | {c['validator']['failing']} | "
                 f"{c['duplicates']['count']} | {', '.join(f'{k} {v}' for k, v in c['by_level'].items())} |")
    L += ["", f"Headwords in more than one word collection: **{len(rep['cross_collection_headwords'])}**."]
    for x in rep["cross_collection_headwords"][:20]:
        L.append(f"- `{x['identity']}`: {', '.join(x['collections'])}")
    for c in rep["categories"].values():
        L += ["", f"## {c['category']}", ""]
        if c["validator"]["problems"]:
            L.append("Validator problems: " + ", ".join(f"`{k}` {v}" for k, v in c["validator"]["problems"].items()) + ".")
            for ex in c["validator"]["examples"]:
                L.append(f"- `{ex['id']}`: {', '.join(ex['problems'])}")
        else:
            L.append("Validator: every record passes.")
        if c["review_flags"]:
            L.append("")
            L.append("Flags for the reviewer (not blocking): " + ", ".join(f"`{k}` {v}" for k, v in c["review_flags"].items()) + ".")
        L.append("")
        L.append("Pre-check outcomes: " + ", ".join(f"{k} {v}" for k, v in c["precheck"].items()) + ".")
        L.append("Models: " + ", ".join(f"{k} {v}" for k, v in c["models"].items()) + ".")
        if c["duplicates"]["count"]:
            L.append("")
            L.append("Duplicates or near-duplicates:")
            for d in c["duplicates"]["items"]:
                L.append(f"- `{d['id']}` {d['reason']} of `{d['match']}` ({d['score']})")
        if "answers" in c:
            a = c["answers"]
            L += ["", f"Answer keys: {a['questions']} questions; answer position share "
                  + ", ".join(f"option {int(k) + 1}: {v:.0%}" for k, v in a["answer_position_share"].items())
                  + f"; options per question {a['options_per_question']}.",
                  f"Out-of-range answers: {len(a['answer_index_out_of_range'])}. Evidence not found in the transcript: "
                  f"{len(a['evidence_not_in_transcript'])}. Position bias over 45%: {'yes' if a['position_bias'] else 'no'}.",
                  "", "Genres: " + ", ".join(f"{k} {v}" for k, v in c["by_genre"].items()) + "."]
        if "ipa" in c:
            i = c["ipa"]
            L += ["", f"IPA: {i['with_ipa']} drills have an author-written IPA guide; {i['non_ipa_count']} contain characters "
                  f"outside the IPA set; {i['uk_markers']} show UK-only and {i['us_markers']} US-only symbols. None has been "
                  "checked by a phonetician; the app labels each one as an unchecked guide. Syllable counts present: "
                  f"{i['syllables_present']} (never guessed).",
                  "", "Focus: " + ", ".join(f"{k} {v}" for k, v in c["by_focus"].items()) + "."]
            for b in i["non_ipa_characters"]:
                L.append(f"- `{b['id']}`: `{b['sound']}`")
        rep_ = c.get("repetition") or {}
        flat = {**rep_.get("tips", {}), **rep_.get("texts", {})} if "tips" in rep_ else rep_
        if flat:
            L += ["", "Repeated openings or texts (worth varying):"]
            for k, n in list(flat.items())[:10]:
                L.append(f"- “{k}” × {n}")
    h = rep["heuristics"]
    L += ["", "## Heuristic warnings (closure review, not blocking)", "",
          "Deterministic patterns found during the representative semantic review; each needs an editor's judgement. "
          "Specific corrections are proposed in `docs/TRACK_B_CONTENT_CORRECTIONS.md`.", ""]
    for grp, vals in h.items():
        for k, v in vals.items():
            L.append(f"- {grp} `{k}`: " + (f"{len(v)} ({', '.join(v[:8])}{'…' if len(v) > 8 else ''})" if isinstance(v, list) else f"{v}"))
    lr = rep["categories"]["listen_repeat"]
    no_pre = lr["precheck"].get("none", 0)
    L += ["", "## Notes for reviewers", "",
          f"- {no_pre} of {lr['records']} Listen and Repeat drills had no NVIDIA pre-check (the pre-review covered the other "
          "collections). Pronunciation details (tips, stress marks, IPA guides) need a person with phonetics knowledge.",
          "- The same target text appears in more than one drill when the focus differs (for example a word drill and a vowel "
          "drill for the same word); those are listed under repeated texts above and are not duplicates by the importer's rule.",
          "- `regional_usage_claim` marks a statement about British, American or other usage. Reviewers check it; the app never "
          "claims an accent the audio does not have (generated audio is a US English voice).",
          "- No audio exists for any record. Audio is generated on demand from the stored text after the owner switches it on."]
    return "\n".join(L) + "\n"


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--markdown", action="store_true")
    ap.add_argument("--out", help="write to this file instead of printing")
    a = ap.parse_args(argv)
    rep = run()
    text = markdown(rep) if a.markdown else json.dumps(rep, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
