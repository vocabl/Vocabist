"""Deterministic 25-item manual QA sample of the Track B drafts (10 words, 8 listening, 7 drills). OFFLINE.

    python tools/track_b_qa_sample.py --out ../docs/TRACK_B_QA_SAMPLE.md [--json sample.json] [--seed track-b-qa-1]

Reads only the committed dataset (backend/content_library/v2, the content imported into production as REVIEW,
stored as written per each import's verification) and the committed editorial corrections. It connects to
nothing and changes nothing: the sample is for a person to review in Admin, where every decision is made.

Selection (reproducible: the same seed and dataset give the same 25 ids):
  * every record gets the rank sha256(seed + ":" + id);
  * strata are filled round-robin so the sample spreads over the content types:
      words      by collection (real_world_english 4, idioms_expressions 3, phrasal_verbs 3), then CEFR level
      listening  by genre, then level
      drills     by focus, then level
    within a stratum the lowest rank wins; levels already taken are skipped while another level is available.
Each item lists the checks the reviewer must make for its kind, the automated warnings (generation flags,
review-time checks, the QA heuristics of tools/content_v2_qa.py, pending editorial corrections) and empty
decision / notes fields. Nothing here approves, rejects or publishes.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import re
import sys
from typing import Any, Dict, List, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)
sys.path.insert(0, HERE)

DEFAULT_SEED = "track-b-qa-1"
QUOTA = {"words": {"real_world_english": 4, "idioms_expressions": 3, "phrasal_verbs": 3}, "listening": 8, "drills": 7}

CHECKS = {
    "word": [
        "Headword is the base form, spelled and capitalised correctly",
        "Part of speech / entry type is right (word, expression, idiom, phrasal verb)",
        "Definition is accurate, simple and not circular",
        "Example sentence is natural English and uses the headword in this sense",
        "Synonyms and antonyms are real (idioms and expressions have no opposites)",
        "Phrasal verb: verb, particle, separable and transitive details are right",
        "IPA / pronunciation is correct where present (US and UK)",
        "CEFR level matches the difficulty",
        "Collection and topic fit",
        "Related words: every reference resolves or is acceptable as not yet in the library",
        "Not a duplicate or near-duplicate of a word already in the library",
        "Admin shows no 'Same id: an earlier word is stored' flag (if it does, review the STORED word)",
    ],
    "listening": [
        "Audio: none is stored; generated on demand only when switched on (CONTENT_AUDIO_TTS is off): review the text",
        "Transcript reads as natural spoken English for the genre",
        "Each question has exactly one correct answer, supported by the quoted evidence",
        "Distractors are plausible and the answer is not given away by length",
        "Question type (gist / detail / inference / attitude) matches the question",
        "CEFR level fits the vocabulary, speed and length",
        "Transcript, questions and explanations agree with each other",
    ],
    "drill": [
        "Target phrase is accurate, natural and useful for learners",
        "Tip (pronunciation guidance) is correct",
        "IPA and stress marking are correct for one accent (expert check)",
        "Pattern / focus is right (minimal pair, word stress, intonation, linking, reduced forms)",
        "Examples are correct English",
        "Audio: none is stored; generated on demand only when switched on: review the text",
        "Difficulty (CEFR) fits",
    ],
}


# Word entries named in docs/TRACK_B_CONTENT_CORRECTIONS.md, "Priority 2: wrong or misleading word entries"
# (the corrections file covers listening and drills only, so words are flagged here for the reviewer)
DOC_PRIORITY2_WORDS = {
    "homing in on": "not the base form: proposed 'home in on'",
    "pouring down": "an -ing fragment: proposed \"it's pouring (down)\"",
    "metaphorical language": "a technical term, not an idiom: proposed reject or re-type",
    "break out": "CEFR A1 looks wrong: proposed B1",
    "speak up": "CEFR C2 and a single 'boldly' sense: proposed B1 plus 'speak more loudly'",
    "fair enough": "CEFR looks one or two bands too high",
    "please confirm receipt of this email": "CEFR looks one or two bands too high",
    "cut in": "CEFR looks one or two bands too high",
    "refer to": "CEFR looks one or two bands too high",
    "go along with": "CEFR looks one or two bands too high",
}


def rank(seed: str, rid: str) -> str:
    return hashlib.sha256(f"{seed}:{rid}".encode()).hexdigest()


@functools.lru_cache(maxsize=1)
def _records():
    from content_pipeline import dataset
    from vocab_schema import canonical_id
    out = {"words": [], "listening": [], "drills": []}
    for cat in QUOTA["words"]:
        for e in dataset.load(cat):
            r = e["record"]
            out["words"].append({"id": canonical_id(r.get("headword")), "collection": cat, "rec": r, "meta": e.get("meta") or {},
                                 "level": r.get("cefr"), "group": r.get("entry_type") or "word"})
    for e in dataset.load("listening"):
        r = e["record"]
        out["listening"].append({"id": r["id"], "collection": "listening", "rec": r, "meta": e.get("meta") or {},
                                 "level": r.get("level"), "group": r.get("genre")})
    for e in dataset.load("listen_repeat"):
        r = e["record"]
        out["drills"].append({"id": r["id"], "collection": "listen_repeat", "rec": r, "meta": e.get("meta") or {},
                              "level": r.get("level"), "group": r.get("focus")})
    return out


def _pick(items: List[Dict[str, Any]], n: int, seed: str, key: str) -> List[Dict[str, Any]]:
    """Round-robin over strata (key), lowest rank first, preferring levels not yet taken."""
    strata: Dict[str, List[Dict[str, Any]]] = {}
    for x in sorted(items, key=lambda x: rank(seed, x["id"])):
        strata.setdefault(str(x.get(key)), []).append(x)
    order = sorted(strata, key=lambda s: rank(seed, s))
    out: List[Dict[str, Any]] = []
    levels: set = set()
    while len(out) < n and any(strata.values()):
        for s in order:
            if len(out) >= n or not strata[s]:
                continue
            pool = strata[s]
            choice = next((x for x in pool if x["level"] not in levels), pool[0])
            pool.remove(choice)
            out.append(choice)
            levels.add(choice["level"])
    return out


def select(seed: str = DEFAULT_SEED) -> List[Dict[str, Any]]:
    recs = _records()
    sample: List[Dict[str, Any]] = []
    for cat, n in QUOTA["words"].items():
        sample += _pick([w for w in recs["words"] if w["collection"] == cat], n, seed, "level")
    sample += _pick(recs["listening"], QUOTA["listening"], seed, "group")
    sample += _pick(recs["drills"], QUOTA["drills"], seed, "group")
    return sample


def _corrections() -> Dict[str, List[str]]:
    p = os.path.join(BACKEND, "content_library", "v2", "corrections", "track-b-2026-12-15.json")
    out: Dict[str, List[str]] = {}
    if os.path.isfile(p):
        for c in json.load(open(p, encoding="utf-8")).get("corrections") or []:
            field = c.get("field") + (f"[{c['index']}].{c['key']}" if "index" in c else "")
            out.setdefault(c["id"], []).append(f"editorial correction committed for `{field}`: check the stored value")
    return out


def warnings_for(x: Dict[str, Any], heur: Dict[str, Any], corr: Dict[str, List[str]]) -> List[str]:
    from content_pipeline import records as R
    rec, kind = x["rec"], x["collection"]
    out = [f"flag: {f}" for f in (x["meta"].get("validation") or {}).get("flags") or []]
    pre = (x["meta"].get("precheck") or {}).get("outcome")
    if pre:
        out.append(f"NVIDIA pre-check: {pre}")
    elif kind != "listen_repeat":
        out.append("no NVIDIA pre-check recorded")
    if kind == "listening":
        cues = R.answer_length_cues(rec.get("questions"))
        if cues:
            out.append(f"answer_length_cue in question(s) {', '.join(str(i + 1) for i in cues)}")
        if x["id"] in heur["listening"].get("exercises_with_a_cue_in_half_or_more_questions", []):
            out.append("answer is the longest option in half or more of the questions")
    if kind == "listen_repeat":
        for k, ids in heur["drills"].items():
            if isinstance(ids, list) and x["id"] in ids:
                out.append(f"QA heuristic: {k.replace('_', ' ')}")
    if kind in QUOTA["words"]:
        hw = rec.get("headword") or ""
        if hw in heur["words"].get("phrasal_headword_not_base_form", []) or x["id"] in heur["words"].get("phrasal_headword_not_base_form", []):
            out.append("QA heuristic: phrasal headword is not the base form")
        if hw[:1].isupper() and not re.match(r"^I(\b|'|’)", hw):
            out.append("headword is capitalised")
        if re.search(r"[?.!]$", hw):
            out.append("headword ends with punctuation")
        if hw.strip().lower() in DOC_PRIORITY2_WORDS:
            out.append("TRACK_B_CONTENT_CORRECTIONS.md priority 2: " + DOC_PRIORITY2_WORDS[hw.strip().lower()])
        if not rec.get("synonyms") and not rec.get("antonyms") and x["group"] == "word":
            out.append("no synonyms or antonyms")
    out += corr.get(x["id"], [])
    return out


@functools.lru_cache(maxsize=1)
def _heuristics() -> Dict[str, Any]:
    import content_v2_qa as Q
    return Q.heuristics()


def checklist(seed: str = DEFAULT_SEED) -> Dict[str, Any]:
    heur, corr = _heuristics(), _corrections()
    items = []
    for n, x in enumerate(select(seed), 1):
        kind = "word" if x["collection"] in QUOTA["words"] else "listening" if x["collection"] == "listening" else "drill"
        rec = x["rec"]
        title = rec.get("headword") or rec.get("title") or rec.get("text")
        items.append({"n": n, "id": x["id"], "collection": x["collection"], "content_type": f"{kind}: {x['group']}",
                      "level": x["level"], "title": title, "checks": CHECKS[kind],
                      "warnings": warnings_for(x, heur, corr), "decision": "", "notes": ""})
    from content_pipeline import dataset
    return {"seed": seed, "dataset_manifest_sha256": hashlib.sha256(open(dataset.MANIFEST, "rb").read()).hexdigest(),
            "counts": {"words": sum(1 for i in items if i["content_type"].startswith("word")),
                       "listening": sum(1 for i in items if i["collection"] == "listening"),
                       "drills": sum(1 for i in items if i["collection"] == "listen_repeat")},
            "items": items}


def markdown(s: Dict[str, Any]) -> str:
    L = ["# Track B manual QA sample (25 items)", "",
         "Generated by `backend/tools/track_b_qa_sample.py` (offline; reads the committed dataset only). Regenerate with",
         f"`python tools/track_b_qa_sample.py --seed {s['seed']} --out ../docs/TRACK_B_QA_SAMPLE.md`; the same seed and",
         f"dataset (manifest sha256 `{s['dataset_manifest_sha256'][:16]}`) give the same items.", "",
         "**This sample is for a person.** Nothing here approves, rejects or publishes. Open each item in the admin app",
         "(words: Review Queue, search the id; listening and drills: Admin → Listening, drills and collections, search the",
         "id), review the STORED record, then record the decision here and act in Admin. Automated checks passing does",
         "not mean the content is correct.", "",
         f"Counts: {s['counts']['words']} words, {s['counts']['listening']} listening exercises, {s['counts']['drills']} drills.", "",
         "Decision values: `approve` (publish after ticking \"I reviewed this\"), `reject` (reason required),",
         "`edit then approve`, `needs expert` (phonetics or subject check), `skip`.", "",
         "| # | Record ID | Collection | Type | Level | Warnings | Decision | Notes |", "|---|---|---|---|---|---|---|---|"]
    for i in s["items"]:
        L.append(f"| {i['n']} | `{i['id']}` | {i['collection']} | {i['content_type']} | {i['level'] or '–'} | "
                 f"{len(i['warnings'])} | | |")
    L += ["", "## Item checklists", ""]
    for i in s["items"]:
        L += [f"### {i['n']}. `{i['id']}` ({i['collection']}, {i['content_type']}, {i['level'] or 'no level'})", "",
              f"Title: {i['title']}", "", "Required checks:", ""]
        L += [f"- [ ] {c}" for c in i["checks"]]
        L += ["", "Automated warnings (need a person's judgement):", ""]
        L += [f"- {w}" for w in i["warnings"]] or ["- none"]
        L += ["", "Reviewer decision: ____________________", "", "Reviewer notes: ____________________", ""]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed", default=DEFAULT_SEED)
    ap.add_argument("--out", required=True, help="markdown checklist")
    ap.add_argument("--json", help="the same sample as JSON")
    a = ap.parse_args(argv)
    s = checklist(a.seed)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(markdown(s))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=1, ensure_ascii=False)
    print(json.dumps(s["counts"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
