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
REPEAT_MIN = 6         # an opening or tip shared by this many records is listed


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


def run() -> Dict[str, Any]:
    cats = {c: audit_category(c) for c in CATEGORIES}
    return {"dataset_version": dataset.DATASET_VERSION,
            "total_records": sum(c["records"] for c in cats.values()),
            "categories": cats, "cross_collection_headwords": cross_collection_headwords()}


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
