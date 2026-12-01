"""Calibrate duplicate / similar thresholds for the v2 embedding identity.

    python backend/tools/calibrate_embeddings.py

What it does
  1. Builds a deterministic, stratified sample of the PUBLISHED bank (ai.calibration).
  2. Ensures v2 passage embeddings exist for the sample, using the existing gateway
     (embed_passages, input_type=passage) and repository (upsert_word_embedding).
     Existing v1 or v2 rows are never overwritten or deleted.
  3. Builds labelled candidate queries (exact, case/punctuation variants, inflections,
     synonyms, derivations, antonyms, leave-one-out "new" words, out-of-bank words,
     the earlier Visual Capture candidates) and description queries.
  4. Embeds queries with input_type=query through the gateway.
  5. Scores every query through the PRODUCTION RPC match_word_embeddings.
  6. Evaluates recall, duplicate precision/recall, false positives, score
     distributions; derives thresholds; writes fixtures + a text report.

Read-only for vocabulary. Writes only word_embeddings rows for the v2 identity,
and only for sampled words that have none yet. No import, no publication, no
schema change. Production routing is not touched.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import httpx
import numpy as np
from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND / ".env")
sys.path.insert(0, str(BACKEND))

from ai import calibration as cal  # noqa: E402
from ai.dedup import classify  # noqa: E402
from ai.errors import AIError  # noqa: E402
from ai.gateway import gateway  # noqa: E402
from ai.tasks.semantic_search import build_embedding_text, content_hash, embed_passages  # noqa: E402
from db import get_db  # noqa: E402
from vocab_schema import normalize_headword  # noqa: E402

KEY = "nemotron-embed-v2"                   # registry key (gateway routing)
MODEL = "nvidia/nemotron-3.5-embed-1b"      # stored embedding_model identity
VERSION = "v2"
# --full-index: same deterministic query dataset, scored against the COMPLETE
# published v2 index (requires the backfill); results go to a separate fixture dir.
FULL = "--full-index" in sys.argv
FIX = BACKEND / "tests" / "fixtures" / ("embedding_calibration_v2_full" if FULL else "embedding_calibration_v2")
REPORT_TXT = os.environ.get("CAL_REPORT_TXT", str(FIX / "report.txt"))
SEARCH_KEEP = 0.99      # search floors keep >= 99% of correct top-5 hits per query mode

SB = os.environ["SUPABASE_URL"].rstrip("/")
SK = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
HDR = {"apikey": SK, "Authorization": f"Bearer {SK}"}

PILOT = ["happy", "lonely", "journey", "budget", "abandon",
         "anxious", "negotiate", "resilient", "ecosystem", "meticulous"]

# Candidates returned by the earlier real Visual Capture extraction (with the
# definitions the model produced then; used only for the definition-aware variant).
VC = {
    "meticulous": "showing great attention to detail; very careful and precise",
    "reveal": "to make known or show something that was previously hidden or secret",
    "unprecedented": "never done or known before",
    "correlation": "a mutual relationship or connection between two or more things",
    "skeptical": "not easily convinced; having doubts or reservations",
    "resilient": "able to withstand or recover quickly from difficult conditions",
    "scrutiny": "critical observation or examination",
    "ubiquitous": "present, appearing, or found everywhere",
    "debate": "formal discussions on a particular topic where opposing arguments are put forward",
    "adaptation": "the process of changing to suit different conditions or environment",
}

# Earlier pilot probes with manual expectations (headword -> (expected, nearest-target)).
PILOT_PROBES = {
    "joyful": ("similar", "happy"), "worried": ("similar", "anxious"),
    "trip": ("similar", "journey"), "careful": ("similar", "meticulous"),
    "tough": ("similar", "resilient"), "desert": ("similar", "abandon"),
    "bargain": ("distinct", "negotiate"), "habitat": ("distinct", "ecosystem"),
}

OOD = ["giraffe", "volcano", "mortgage", "saxophone", "turnip", "galaxy", "tractor", "kettle",
       "glacier", "bicycle", "umbrella", "calendar", "lantern", "pyramid", "harvest", "orchestra",
       "tunnel", "sandwich", "mountain", "dolphin", "keyboard", "passport", "pancake", "lighthouse",
       "thermometer", "sculpture", "carpenter", "hurricane", "vineyard", "telescope", "trombone",
       "marathon", "cathedral", "backpack", "cinnamon", "penguin", "scaffold", "bakery", "avocado",
       "ferry", "helmet", "puzzle", "compass", "tornado", "blanket", "violin", "lettuce",
       "skyscraper", "raincoat", "fountain"]


def log(*a):
    print(*a, flush=True)


# --------------------------------------------------------------------------- #
# Data access (read-only REST for vocabulary)
# --------------------------------------------------------------------------- #
def rest_all(select, extra=""):
    rows = []
    for off in range(0, 5000, 1000):
        r = httpx.get(f"{SB}/rest/v1/words?select={select}{extra}&order=id&offset={off}&limit=1000",
                      headers=HDR, timeout=60)
        r.raise_for_status()
        chunk = r.json()
        rows += chunk
        if len(chunk) < 1000:
            break
    return rows


def lower_list(x):
    out = []
    for e in (x or []):
        h = e if isinstance(e, str) else (e or {}).get("headword", "")
        out.append(str(h).strip().lower())
    return out


def simple_token(s):
    return bool(re.fullmatch(r"[a-z]{3,}", s or ""))


# --------------------------------------------------------------------------- #
# Inflection generation (rule based, conservative)
# --------------------------------------------------------------------------- #
VOW = "aeiou"


def _cvc(w):
    return len(w) >= 3 and w[-1] not in VOW + "wxy" and w[-2] in VOW and w[-3] not in VOW


def _syll(w):
    return max(1, len(re.findall(r"[aeiouy]+", w)))


def inflections(hw, pos):
    out = []
    if not simple_token(hw):
        return out

    def s_form(w):
        if re.search(r"(s|x|z|ch|sh)$", w):
            return w + "es"
        if re.search(r"[^aeiou]y$", w):
            return w[:-1] + "ies"
        return w + "s"

    if pos == "noun":
        out.append(("plural", s_form(hw)))
    if pos == "verb":
        out.append(("3sg", s_form(hw)))
        multi_cvc = _cvc(hw) and _syll(hw) > 1          # stress-dependent doubling: skip
        doubling = _cvc(hw) and _syll(hw) == 1
        if not multi_cvc:
            if hw.endswith("e"):
                ed = hw + "d"
            elif re.search(r"[^aeiou]y$", hw):
                ed = hw[:-1] + "ied"
            elif doubling:
                ed = hw + hw[-1] + "ed"
            else:
                ed = hw + "ed"
            if hw.endswith("ie"):
                ing = hw[:-2] + "ying"
            elif hw.endswith("e") and not hw.endswith("ee"):
                ing = hw[:-1] + "ing"
            elif doubling:
                ing = hw + hw[-1] + "ing"
            else:
                ing = hw + "ing"
            out += [("past", ed), ("gerund", ing)]
    return out


def is_inflection_of(form, hw):
    return any(f == form for _, f in inflections(hw, "noun") + inflections(hw, "verb"))


def relation(a, b):
    """Data-derived relation between candidate word dict a and its nearest word b."""
    ha, hb = a["id"], b["id"]

    def has(w, f, h):
        return h in lower_list(w.get(f))
    if has(a, "synonyms", hb) or has(b, "synonyms", ha):
        return "synonym"
    if any(has(a, f, hb) or has(b, f, ha) for f in ("word_family", "related")):
        return "family"
    if has(a, "confusing_words", hb) or has(b, "confusing_words", ha):
        return "confusing"
    if has(a, "antonyms", hb) or has(b, "antonyms", ha):
        return "antonym"
    return "none"


EXP_BY_REL = {"synonym": "similar", "family": "similar", "confusing": "distinct",
              "antonym": "distinct", "none": "new"}


def mask_example(text, hw):
    if not text:
        return None
    stem = hw[: max(4, len(hw) - 3)] if len(hw) > 4 else hw
    masked, n = re.subn(rf"\b{re.escape(stem)}\w*", "____", text, flags=re.IGNORECASE)
    return masked if n else text


# --------------------------------------------------------------------------- #
# Dataset
# --------------------------------------------------------------------------- #
def build_rows(S, W, bank_all, canon_all):
    """Labelled query rows. exp in duplicate|similar|distinct|new (None = retrieval only)."""
    rows = []
    seed = cal.SEED

    def add(cat, q, exp, src=None, tgt=None, form="A", loo=False, ex=None, cn=None, note=""):
        ex_hit = (q.strip().lower() in bank_all) if ex is None else ex
        cn_hit = (normalize_headword(q) in canon_all) if cn is None else cn
        rows.append(dict(cat=cat, q=q, form=form, exp=exp, src=src, tgt=tgt, loo=loo,
                         ex=bool(ex_hit), cn=bool(cn_hit), note=note))

    for wid in S:
        w = W[wid]
        hw = w["headword"].lower()
        # 1) exact headword (in bank)
        add("exact", hw, "duplicate", wid, wid)
        # 2) leave-one-out: the word treated as a NEW candidate against the rest of the sample
        add("loo", hw, None, wid, None, loo=True, ex=False, cn=False)
        sd = (w.get("simple_definition") or "").strip()
        if sd:
            add("loo_def", f"{hw}: {sd}", None, wid, None, form="B", loo=True, ex=False, cn=False)
        # 3) description queries (retrieval recall)
        em = (w.get("easy_meaning") or "").strip()
        if em:
            add("q_meaning", em, None, wid, wid, ex=False, cn=False)
        me = mask_example((w.get("easy_example") or "").strip(), hw)
        if me:
            add("q_example", me, None, wid, wid, ex=False, cn=False)

    # 4) case / punctuation variants (first 60 words by hash)
    order = sorted(S, key=lambda i: cal.stable_hash(seed + "|canon", i))
    for wid in order[:60]:
        hw = W[wid]["headword"].lower()
        variants = [hw.title(), f"  {hw} ", hw.upper(), f"{hw}.", f"{hw},", f'"{hw}"']
        v = variants[int(cal.stable_hash(seed + "|canonv", wid), 16) % len(variants)]
        add("canonical_variant", v, "duplicate", wid, wid)

    # 5) inflections, synonyms, derivations, antonyms
    for wid in S:
        w = W[wid]
        hw = w["headword"].lower()
        forms = [(k, f) for k, f in inflections(hw, w.get("part_of_speech"))
                 if f not in bank_all and normalize_headword(f) not in canon_all]
        if forms:
            k, f = min(forms, key=lambda kf: cal.stable_hash(seed + "|infl", wid + kf[1]))
            add("inflection", f, "duplicate", wid, wid, note=k)

        def pick(cands, tag):
            c = [x for x in cands if simple_token(x) and x != hw and x not in bank_all
                 and normalize_headword(x) not in canon_all]
            return min(c, key=lambda x: cal.stable_hash(seed + tag, wid + x)) if c else None
        s = pick(lower_list(w.get("synonyms")), "|syn")
        if s:
            add("synonym", s, "similar", wid, wid)
        fam = [x for x in lower_list(w.get("word_family")) if not is_inflection_of(x, hw)]
        d = pick(fam, "|fam")
        if d:
            add("derivation", d, "similar", wid, wid)
        a = pick(lower_list(w.get("antonyms")), "|ant")
        if a:
            add("antonym", a, "distinct", wid, wid)

    # 6) out-of-bank unrelated words
    for o in OOD:
        if o not in bank_all:
            add("ood", o, "new")

    # 7) earlier pilot probes (manual expectations)
    for hw, (exp, tgt) in PILOT_PROBES.items():
        if hw not in bank_all and tgt in W:
            add("pilot_probe", hw, exp, None, tgt)

    # 8) earlier real Visual Capture candidates (form A and definition-aware form B)
    for hw, d in VC.items():
        in_bank = hw in bank_all
        exp = "duplicate" if in_bank else "new"
        add("vc", hw, exp, hw if hw in W else None, hw if hw in W else None)
        add("vc_def", f"{hw}: {d}", exp, hw if hw in W else None, hw if hw in W else None, form="B",
            ex=in_bank, cn=in_bank)
    return rows


# --------------------------------------------------------------------------- #
# Gateway / RPC plumbing
# --------------------------------------------------------------------------- #
async def embed_queries(strings):
    out = {}
    uniq = sorted(set(strings))
    for i in range(0, len(uniq), 32):
        batch = uniq[i:i + 32]
        for attempt in range(4):
            try:
                res = await gateway.run_embedding(batch, input_type="query", prefer_model=KEY,
                                                  user_id="calibration-v2")
                vecs = res.data or []
                if len(vecs) != len(batch):
                    raise AIError("vector count mismatch")
                for s, v in zip(batch, vecs):
                    out[s] = np.asarray(v, dtype=np.float64)
                break
            except AIError:
                if attempt == 3:
                    raise
                await asyncio.sleep(3 * (attempt + 1))
        if (i // 32) % 10 == 0:
            log(f"  embedded {min(i + 32, len(uniq))}/{len(uniq)} queries")
    return out


async def rpc_top(sb, vec, n=6):
    vs = "[" + ",".join(str(float(x)) for x in vec) + "]"
    for attempt in range(3):
        try:
            r = await sb.rpc("match_word_embeddings", {
                "query_embedding": vs, "match_threshold": -1.0, "match_count": n,
                "p_model": MODEL, "p_version": VERSION}).execute()
            return [(d["word_id"], float(d["similarity"])) for d in (r.data or [])]
        except Exception:
            if attempt == 2:
                raise
            await asyncio.sleep(2)


async def score_all(sb, qvecs):
    sem = asyncio.Semaphore(6)
    res = {}

    async def one(s):
        async with sem:
            res[s] = await rpc_top(sb, qvecs[s])
    await asyncio.gather(*(one(s) for s in qvecs))
    return res


def stored_matrix():
    ids, vecs = [], []
    for off in range(0, 2000, 100):
        r = httpx.get(f"{SB}/rest/v1/word_embeddings", headers=HDR, timeout=120, params={
            "select": "word_id,embedding", "embedding_model": f"eq.{MODEL}",
            "embedding_version": f"eq.{VERSION}", "order": "word_id", "offset": off, "limit": 100})
        r.raise_for_status()
        chunk = r.json()
        for d in chunk:
            ids.append(d["word_id"])
            vecs.append(np.asarray(json.loads(d["embedding"]), dtype=np.float64))
        if len(chunk) < 100:
            break
    return ids, np.vstack(vecs)


# --------------------------------------------------------------------------- #
# Metrics helpers
# --------------------------------------------------------------------------- #
def prf(tp, fp, fn, tn):
    p = tp / (tp + fp) if (tp + fp) else None
    r = tp / (tp + fn) if (tp + fn) else None
    f1 = (2 * p * r / (p + r)) if (p and r) else (0.0 if (p is not None and r is not None) else None)
    fpr = fp / (fp + tn) if (fp + tn) else None
    fnr = fn / (tp + fn) if (tp + fn) else None
    rnd = lambda x: None if x is None else round(x, 4)
    return dict(tp=tp, fp=fp, fn=fn, tn=tn, precision=rnd(p), recall=rnd(r), f1=rnd(f1),
                fpr=rnd(fpr), fnr=rnd(fnr))


POS_CATS = {"exact", "canonical_variant", "inflection"}
DUP_EVAL_CATS = POS_CATS | {"synonym", "derivation", "antonym", "loo", "ood", "pilot_probe"}


def evaluate_system(rows, system, dup_t, sim_t):
    tp = fp = fn = tn = 0
    for r in rows:
        if r["cat"] not in DUP_EVAL_CATS or r["form"] != "A":
            continue
        pos = r["cat"] in POS_CATS
        cand = r["q"].strip().lower()
        sem = classify(r["sim1"], duplicate=dup_t, similar=sim_t,
                       top_headword=r["id1"], candidate=cand) == "duplicate"
        pred = {"exact": r["ex"], "canonical": r["ex"] or r["cn"], "semantic": sem,
                "hybrid": r["ex"] or r["cn"] or sem}[system]
        if pos and pred:
            tp += 1
        elif pos:
            fn += 1
        elif pred:
            fp += 1
        else:
            tn += 1
    return prf(tp, fp, fn, tn)


async def main():
    t0 = time.time()
    FIX.mkdir(parents=True, exist_ok=True)
    repo = get_db()
    L = []          # report lines

    def out(s=""):
        L.append(s)
        log(s)

    # ---------------- data ----------------
    all_rows = rest_all("id,headword,status")
    pub = rest_all("*", "&status=eq.PUBLISHED")
    W = {w["id"]: w for w in pub}
    bank_all = {(r["headword"] or "").strip().lower() for r in all_rows}
    canon_all = {normalize_headword(r["headword"]) for r in all_rows}
    log(f"bank: {len(all_rows)} words total, {len(W)} published")

    # ---------------- sample ----------------
    pub_ids = set(W)
    population = []
    for wid in sorted(W):
        w = W[wid]
        partners = set()
        for f in ("synonyms", "antonyms", "confusing_words", "related"):
            for e in lower_list(w.get(f)):
                if e in pub_ids and e != wid:
                    partners.add(e)
        population.append(dict(id=wid, cefr=w.get("cefr"), pos=w.get("part_of_speech"),
                               topic=w.get("topic"), length=len(w["headword"]), partners=sorted(partners)))
    forced = list(PILOT) + [h for h in VC if h in pub_ids]
    S, prov = cal.select_sample(population, forced=forced)
    json.dump(population, open(FIX / "population.json", "w", encoding="utf-8"), separators=(",", ":"))
    json.dump({"seed": cal.SEED, "stratified_n": cal.STRATIFIED_N, "partner_n": cal.PARTNER_N,
               "forced": forced, "ids": S, "provenance": prov},
              open(FIX / "sample.json", "w", encoding="utf-8"), indent=0)
    log(f"sample: {len(S)} words ({Counter(prov.values())})")

    # ---------------- passage embeddings (existing gateway + repository) ----------------
    existing = {d["word_id"]: d["content_hash"] for d in await repo.get_all_embedding_hashes(MODEL, VERSION)}
    if FULL:
        missing_pub = sorted(set(W) - set(existing))
        if missing_pub:
            raise SystemExit(f"--full-index needs every published word embedded; missing {len(missing_pub)}")
        log(f"full index: {len(existing)} v2 rows cover all {len(W)} published words")
    docs = {}
    for i in range(0, len(S), 100):
        for d in await repo.find_words_by_ids(S[i:i + 100]):
            docs[d["id"]] = d
    todo = [i for i in S if i not in existing]
    log(f"v2 rows already present for {len(S) - len(todo)} sampled words; embedding {len(todo)} new")
    stored = failed = 0
    tokens = 0
    for i in range(0, len(todo), 20):
        batch = todo[i:i + 20]
        texts = [build_embedding_text(docs[b]) for b in batch]
        for attempt in range(4):
            try:
                res = await embed_passages(texts, prefer_model=KEY, admin_id="calibration-v2")
                break
            except AIError:
                if attempt == 3:
                    raise
                await asyncio.sleep(3 * (attempt + 1))
        for wid, txt, v in zip(batch, texts, res["vectors"]):
            if v and len(v) == 2048 and all(np.isfinite(v)):
                await repo.upsert_word_embedding(wid, v, MODEL, VERSION, content_hash(txt))
                stored += 1
            else:
                failed += 1
    log(f"passage embeddings stored={stored} failed={failed}")

    # ---------------- dataset + query embeddings + production RPC ----------------
    rows = build_rows(S, W, bank_all, canon_all)
    qvecs = await embed_queries([r["q"] for r in rows])
    sb = await repo._client()
    raw = await score_all(sb, qvecs)
    log(f"scored {len(raw)} unique queries through match_word_embeddings")

    for r in rows:
        lst = [(i, s) for i, s in raw[r["q"]] if not (r["loo"] and i == r["src"])]
        r["id1"], r["sim1"] = (lst[0] if lst else (None, 0.0))
        r["id2"], r["sim2"] = (lst[1] if len(lst) > 1 else (None, 0.0))
        r["rank"] = next((k + 1 for k, (i, _) in enumerate(lst[:5]) if i == r["tgt"]), None) if r["tgt"] else None
        r["sim_tgt"] = next((s for i, s in lst[:5] if i == r["tgt"]), None) if r["tgt"] else None
        r["top5"] = [(i, round(s, 4)) for i, s in lst[:5]]
        if r["loo"]:
            rel = relation(W[r["src"]], W[r["id1"]]) if r["id1"] else "none"
            r["rel"] = rel
            r["exp"] = EXP_BY_REL[rel]
    # pilot probes / vc rows keep manual expectations
    for r in rows:
        if r["cat"] == "pilot_probe":
            r["exp"] = PILOT_PROBES[r["q"]][0]

    # ---------------- RPC vs local cosine + repo.semantic_search equivalence ----------------
    sid, M = stored_matrix()
    norms = np.linalg.norm(M, axis=1)
    maxdiff, agree, n_cmp = 0.0, 0, 0
    for s, v in qvecs.items():
        local = M @ (v / np.linalg.norm(v))
        j = int(np.argmax(local))
        top = raw[s][0]
        n_cmp += 1
        agree += int(sid[j] == top[0])
        maxdiff = max(maxdiff, abs(float(local[j]) - top[1]))
    sample_q = sorted(qvecs)[:: max(1, len(qvecs) // 25)][:25]
    eq_ok = 0
    for s in sample_q:
        via_repo = await repo.semantic_search(qvecs[s], threshold=-1.0, limit=3, model=MODEL, version=VERSION)
        a = [(d["id"], round(d["similarity"], 5)) for d in via_repo]
        b = [(i, round(x, 5)) for i, x in raw[s][:3]]
        eq_ok += int(a == b)

    # ---------------- report ----------------
    out("=" * 78)
    out("EMBEDDING v2 THRESHOLD CALIBRATION")
    out("=" * 78)
    out(f"identity: {MODEL} / {VERSION}   query sample: {len(S)} of {len(W)} published words   "
        f"index: {len(sid)} v2 vectors ({'FULL' if FULL else 'sample'})")
    out(f"sample provenance: {dict(Counter(prov.values()))}")
    for key, fn in (("CEFR", lambda i: W[i]["cefr"]), ("POS", lambda i: cal.pos_group(W[i]["part_of_speech"])),
                    ("topic", lambda i: W[i].get("topic")),
                    ("length", lambda i: "<=5" if len(W[i]["headword"]) <= 5 else "6-8" if len(W[i]["headword"]) <= 8 else "9+")):
        pop_c = Counter(fn(i) for i in W)
        smp_c = Counter(fn(i) for i in S)
        out(f"  {key:6s} " + "  ".join(f"{k}:{smp_c.get(k, 0)}/{pop_c[k]}" for k in sorted(pop_c, key=str)))
    out("")
    out(f"dataset rows: {len(rows)}  unique queries: {len(raw)}")
    cats = Counter((r["cat"], r["form"]) for r in rows)
    for (c, f), n in sorted(cats.items()):
        out(f"  {c:18s} form {f}  n={n}")
    out("")
    out(f"production RPC vs local cosine: top-1 id agreement {agree}/{n_cmp}, max |sim diff| = {maxdiff:.2e}; "
        f"stored vector norms min/max {norms.min():.4f}/{norms.max():.4f}")
    out(f"repo.semantic_search equals direct RPC on {eq_ok}/{len(sample_q)} sampled queries")

    # distributions
    out("")
    out("TOP-1 SIMILARITY DISTRIBUTIONS (production RPC, form A unless noted)")
    dist = {}
    for c in ["exact", "canonical_variant", "inflection", "synonym", "derivation", "antonym",
              "pilot_probe", "ood", "vc"]:
        v = [r["sim1"] for r in rows if r["cat"] == c and r["form"] == "A"]
        dist[c] = cal.summarize(v)
    for rel in ["synonym", "family", "confusing", "antonym", "none"]:
        v = [r["sim1"] for r in rows if r["cat"] == "loo" and r.get("rel") == rel]
        dist[f"loo[{rel}]"] = cal.summarize(v)
    for rel in ["synonym", "family", "confusing", "antonym", "none"]:
        v = [r["sim1"] for r in rows if r["cat"] == "loo_def" and r.get("rel") == rel]
        dist[f"loo_def[{rel}]"] = cal.summarize(v)
    for k, d in dist.items():
        if d.get("n"):
            out(f"  {k:20s} n={d['n']:4d} min={d['min']:.3f} p5={d['p5']:.3f} p25={d['p25']:.3f} "
                f"p50={d['p50']:.3f} p75={d['p75']:.3f} p95={d['p95']:.3f} max={d['max']:.3f}")

    # derive thresholds (form A rows)
    drows = [dict(cat=r["cat"], exp=r["exp"], sim=r["sim1"], key=r["src"] or r["q"])
             for r in rows if r["form"] == "A" and r["cat"] in DUP_EVAL_CATS and r["exp"]]
    # 'exact' rows are trivially separable and carry no threshold information
    drows_t = [r for r in drows if r["cat"] not in ("exact", "canonical_variant")]
    th = cal.derive_thresholds(drows_t)
    out("")
    out(f"DERIVED THRESHOLDS (all data): duplicate>{th['duplicate']}  similar>{th['similar']}  "
        f"(dup FP rate {th['dup_fp_rate']}, new FP rate {th['new_fp_rate_at_similar']}, similar F1 {th['similar_f1']})")
    # 2-fold cross-validation
    fold = lambda r: int(cal.stable_hash(cal.SEED + "|cv", str(r["key"])), 16) % 2
    cv = []
    for k in (0, 1):
        tr = [r for r in drows_t if fold(r) != k]
        te = [r for r in drows_t if fold(r) == k]
        t = cal.derive_thresholds(tr)
        nd = [r["sim"] for r in te if r["exp"] != "duplicate"]
        ip = [r["sim"] for r in te if r["cat"] == "inflection"]
        sp = [r["sim"] for r in te if r["exp"] == "similar"]
        nn = [r["sim"] for r in te if r["exp"] == "new"]
        cv.append(dict(fold=k, duplicate=t["duplicate"], similar=t["similar"],
                       heldout_dup_fp=round(cal.rate_above(nd, t["duplicate"]), 4),
                       heldout_inflection_recall=round(cal.rate_above(ip, t["duplicate"]), 4),
                       heldout_similar_recall=round(cal.rate_above(sp, t["similar"]), 4),
                       heldout_new_fp=round(cal.rate_above(nn, t["similar"]), 4)))
        out(f"  CV fold {k}: derived dup>{t['duplicate']} sim>{t['similar']} | held-out: dup FP "
            f"{cv[-1]['heldout_dup_fp']}, inflection recall {cv[-1]['heldout_inflection_recall']}, "
            f"similar recall {cv[-1]['heldout_similar_recall']}, new FP {cv[-1]['heldout_new_fp']}")

    # sweep table
    out("")
    out("THRESHOLD SWEEP  (share of rows with top-1 sim > t)")
    groups = {
        "inflection(dup+)": [r["sim"] for r in drows_t if r["cat"] == "inflection"],
        "synonym": [r["sim"] for r in drows_t if r["cat"] == "synonym"],
        "derivation": [r["sim"] for r in drows_t if r["cat"] == "derivation"],
        "antonym": [r["sim"] for r in drows_t if r["cat"] == "antonym"],
        "loo similar-rel": [r["sim"] for r in drows_t if r["cat"] == "loo" and r["exp"] == "similar"],
        "loo distinct-rel": [r["sim"] for r in drows_t if r["cat"] == "loo" and r["exp"] == "distinct"],
        "loo new": [r["sim"] for r in drows_t if r["cat"] == "loo" and r["exp"] == "new"],
        "ood new": [r["sim"] for r in drows_t if r["cat"] == "ood"],
    }
    ts = [0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.72, 0.75, 0.80, 0.85, 0.88]
    out("  " + "t".ljust(5) + "".join(g[:16].rjust(17) for g in groups))
    sweep = {}
    for t in ts:
        vals = {g: round(cal.rate_above(v, t), 3) for g, v in groups.items()}
        sweep[str(t)] = vals
        out("  " + f"{t:.2f}".ljust(5) + "".join(f"{vals[g]:17.3f}" for g in groups))

    dup_t, sim_t = th["duplicate"], th["similar"]

    # layers
    out("")
    out("DUPLICATE DETECTION  (positives: exact + case/punctuation variants + inflections;")
    out("  negatives: synonyms, derivations, antonyms, leave-one-out new/related, out-of-bank, pilot probes)")
    layers = {}
    for name in ("exact", "canonical", "semantic", "hybrid"):
        layers[name] = evaluate_system(rows, name, dup_t, sim_t)
    layers["semantic@v1-thresholds(0.88)"] = evaluate_system(rows, "semantic", 0.88, 0.72)
    layers["hybrid@v1-thresholds(0.88)"] = evaluate_system(rows, "hybrid", 0.88, 0.72)
    for k, m in layers.items():
        out(f"  {k:30s} P={m['precision']} R={m['recall']} F1={m['f1']} FPR={m['fpr']} FNR={m['fnr']} "
            f"(tp={m['tp']} fp={m['fp']} fn={m['fn']} tn={m['tn']})")

    # per-category decisions
    out("")
    out(f"PER-CATEGORY VERDICTS at duplicate>{dup_t}, similar>{sim_t} (semantic layer only; % of rows)")
    percat = {}
    for c in ["exact", "canonical_variant", "inflection", "synonym", "derivation", "antonym",
              "pilot_probe", "ood", "loo"]:
        rr = [r for r in rows if r["cat"] == c and r["form"] == "A"]
        cnt = Counter(classify(r["sim1"], duplicate=dup_t, similar=sim_t, top_headword=r["id1"],
                               candidate=r["q"].strip().lower()) for r in rr)
        percat[c] = {k: cnt.get(k, 0) for k in ("duplicate", "similar", "new")} | {"n": len(rr)}
        out(f"  {c:18s} n={len(rr):4d}  duplicate={cnt.get('duplicate', 0) / len(rr):6.1%} "
            f"similar={cnt.get('similar', 0) / len(rr):6.1%} new={cnt.get('new', 0) / len(rr):6.1%}")
    out("  confusion (leave-one-out rows by data-derived expectation):")
    conf = defaultdict(Counter)
    for r in rows:
        if r["cat"] == "loo":
            conf[r["exp"]][classify(r["sim1"], duplicate=dup_t, similar=sim_t, top_headword=r["id1"],
                                    candidate=r["q"].strip().lower())] += 1
    for e in ("similar", "distinct", "new"):
        out(f"    expected {e:9s} -> " + ", ".join(f"{p}={conf[e].get(p, 0)}" for p in ("duplicate", "similar", "new")))

    # retrieval
    out("")
    out(f"SEMANTIC SEARCH RETRIEVAL (index = {len(sid)} v2 vectors; production RPC)")
    retr = {}
    for c, label in (("exact", "headword query"), ("q_meaning", "meaning description"), ("q_example", "masked example sentence")):
        rr = [r for r in rows if r["cat"] == c and r["tgt"]]
        n = len(rr)
        r1 = sum(1 for r in rr if r["rank"] == 1) / n
        r5 = sum(1 for r in rr if r["rank"] and r["rank"] <= 5) / n
        mrr = sum((1 / r["rank"]) for r in rr if r["rank"]) / n
        retr[c] = dict(n=n, recall1=round(r1, 4), recall5=round(r5, 4), mrr=round(mrr, 4),
                       target_sim=cal.summarize([r["sim_tgt"] for r in rr if r["sim_tgt"] is not None]))
        out(f"  {label:26s} n={n:4d} Recall@1={r1:.3f} Recall@5={r5:.3f} MRR={mrr:.3f} "
            f"target-sim p5/p50/p95 = {retr[c]['target_sim']['p5']}/{retr[c]['target_sim']['p50']}/{retr[c]['target_sim']['p95']}")
    out("  hybrid-search floor (search currently uses 0.30): Recall@5 kept / avg results returned (top-5)")
    floors = {}
    for fl in (0.0, 0.1, 0.15, 0.2, 0.25, 0.3):
        cells = []
        for c in ("q_meaning", "q_example"):
            rr = [r for r in rows if r["cat"] == c and r["tgt"]]
            kept = sum(1 for r in rr if r["rank"] and r["sim_tgt"] > fl) / len(rr)
            avg = sum(sum(1 for _, s in r["top5"] if s > fl) for r in rr) / len(rr)
            cells.append((c, round(kept, 3), round(avg, 2)))
        floors[str(fl)] = cells
        out(f"    floor {fl:.2f}: " + "  ".join(f"{c}: kept {k:.3f} avg {a:.2f}" for c, k, a in cells))

    # per-query-mode search floors (separate calibration per mode)
    from ai.dedup import search_mode
    out("")
    out(f"SEARCH FLOORS PER QUERY MODE (rule: highest floor keeping >= {SEARCH_KEEP:.0%} of correct top-5 hits)")
    mode_of = {"exact": "headword", "q_meaning": "description", "q_example": "sentence"}
    search_floors = {}
    for c, mode in mode_of.items():
        rr = [r for r in rows if r["cat"] == c and r["tgt"]]
        hits = [r["sim_tgt"] for r in rr if r["rank"]]
        floor = 0.0
        for t in [round(x * 0.01, 2) for x in range(0, 100)]:
            if hits and sum(1 for s in hits if s > t) / len(rr) >= SEARCH_KEEP * (len(hits) / len(rr)):
                floor = t
            else:
                break
        detected = Counter(search_mode(r["q"]) for r in rr)
        avg_ret = sum(sum(1 for _, s in r["top5"] if s > floor) for r in rr) / len(rr)
        kept = sum(1 for r in rr if r["rank"] and r["sim_tgt"] > floor) / len(rr)
        search_floors[mode] = dict(category=c, n=len(rr), floor=floor, recall5_at_floor=round(kept, 4),
                                   recall5_unfloored=round(len(hits) / len(rr), 4),
                                   avg_results_top5=round(avg_ret, 2),
                                   detected_modes=dict(detected),
                                   mode_detection_accuracy=round(detected.get(mode, 0) / len(rr), 4))
        out(f"  {mode:11s} ({c:9s}) n={len(rr):4d} floor>{floor:.2f}  Recall@5 {len(hits) / len(rr):.3f} -> {kept:.3f} "
            f"| avg results (top-5) {avg_ret:.2f} | token-rule detects as {dict(detected)}")
    # end-to-end: each query gets the floor of the mode the token rule assigns it
    e2e = {}
    for c in mode_of:
        rr = [r for r in rows if r["cat"] == c and r["tgt"]]
        kept = sum(1 for r in rr if r["rank"] and r["sim_tgt"] > search_floors[search_mode(r["q"])]["floor"]) / len(rr)
        e2e[c] = round(kept, 4)
    out(f"  end-to-end Recall@5 with token-rule mode floors: {e2e}")

    # index-size sensitivity (local vectors, leave-one-out form A)
    out("")
    out("INDEX-SIZE SENSITIVITY (passage-to-passage nearest neighbour as the index grows; local cosine)")
    vec_by = {i: M[k] for k, i in enumerate(sid)}
    order = sorted(S, key=lambda i: cal.stable_hash(cal.SEED + "|size", i))
    if FULL:
        order = order + sorted((i for i in sid if i not in set(S)),
                               key=lambda i: cal.stable_hash(cal.SEED + "|size", i))
    sens = {}
    for n in sorted({75, 150, 225, len(S), len(order)}):
        sub = order[:n]
        A = np.vstack([vec_by[i] / np.linalg.norm(vec_by[i]) for i in sub])
        G = A @ A.T
        np.fill_diagonal(G, -1)
        top = G.max(axis=1)
        sens[n] = dict(summary=cal.summarize(top.tolist()),
                       above_sim=round(float((top > sim_t).mean()), 3),
                       above_dup=round(float((top > dup_t).mean()), 3))
        s = sens[n]["summary"]
        out(f"  N={n:4d} top-1 p50={s['p50']:.3f} p95={s['p95']:.3f} max={s['max']:.3f} | "
            f"> similar({sim_t}): {sens[n]['above_sim']:.1%}  > duplicate({dup_t}): {sens[n]['above_dup']:.1%}")

    # visual capture candidates
    out("")
    out("VISUAL CAPTURE CANDIDATES FROM THE EARLIER REAL EXTRACTION")
    vc_out = []
    for hw in VC:
        in_bank = hw in bank_all
        a = next(r for r in rows if r["cat"] == "vc" and r["q"] == hw)
        b = next(r for r in rows if r["cat"] == "vc_def" and r["q"].startswith(hw + ":"))
        va = classify(a["sim1"], duplicate=dup_t, similar=sim_t, top_headword=a["id1"], candidate=hw)
        vb = classify(b["sim1"], duplicate=dup_t, similar=sim_t, top_headword=b["id1"], candidate=hw)
        v1 = classify(a["sim1"], duplicate=0.88, similar=0.72, top_headword=a["id1"], candidate=hw)
        out(f"  {hw:14s} in_bank={str(in_bank):5s} A: {a['id1']} {a['sim1']:.3f} -> {va:9s} | "
            f"B(+def): {b['id1']} {b['sim1']:.3f} -> {vb:9s} | v1-thresholds -> {v1}")
        vc_out.append(dict(word=hw, in_bank=in_bank, a=[a["id1"], round(a["sim1"], 4), va],
                           b=[b["id1"], round(b["sim1"], 4), vb], v1=v1))
    pp = [r for r in rows if r["cat"] == "pilot_probe"]
    out("  pilot probes (manual expectation -> verdict):")
    for r in pp:
        v = classify(r["sim1"], duplicate=dup_t, similar=sim_t, top_headword=r["id1"], candidate=r["q"])
        out(f"    {r['q']:9s} nearest={r['id1']:10s} sim={r['sim1']:.3f} expected={r['exp']:8s} -> {v}")

    # examples of errors
    out("")
    out(f"ERROR EXAMPLES at duplicate>{dup_t}, similar>{sim_t}")
    def verdict(r):
        return classify(r["sim1"], duplicate=dup_t, similar=sim_t, top_headword=r["id1"],
                        candidate=r["q"].strip().lower())
    fnd = sorted([r for r in rows if r["cat"] == "inflection" and verdict(r) != "duplicate"],
                 key=lambda r: r["sim1"])
    out(f"  false negatives (inflection not caught as duplicate): {len(fnd)}")
    for r in fnd[:8]:
        out(f"    {r['q']!r:16} (of {r['src']}) top1={r['id1']} sim={r['sim1']:.3f} verdict={verdict(r)}")
    fpd = sorted([r for r in rows if r["cat"] in ("synonym", "derivation", "antonym", "loo", "ood", "pilot_probe")
                  and r["exp"] != "duplicate" and verdict(r) == "duplicate"], key=lambda r: -r["sim1"])
    out(f"  false positives (non-duplicate flagged duplicate): {len(fpd)}")
    for r in fpd[:8]:
        out(f"    {r['cat']:11s} {r['q']!r:14} top1={r['id1']} sim={r['sim1']:.3f} exp={r['exp']}")
    fps = sorted([r for r in rows if r["cat"] in ("loo", "ood") and r["exp"] == "new" and verdict(r) == "similar"],
                 key=lambda r: -r["sim1"])
    out(f"  'new' words flagged similar: {len(fps)} of {sum(1 for r in rows if r['cat'] in ('loo', 'ood') and r['exp'] == 'new')}")
    for r in fps[:8]:
        out(f"    {r['cat']:6s} {r['q']!r:14} top1={r['id1']} sim={r['sim1']:.3f}")
    fns = sorted([r for r in rows if r["exp"] == "similar" and r["cat"] in ("synonym", "derivation", "loo")
                  and verdict(r) == "new"], key=lambda r: -r["sim1"])
    out(f"  expected-similar missed (verdict new): {len(fns)} of "
        f"{sum(1 for r in rows if r['exp'] == 'similar' and r['cat'] in ('synonym', 'derivation', 'loo'))}")
    for r in fns[:8]:
        out(f"    {r['cat']:10s} {r['q']!r:14} top1={r['id1']} sim={r['sim1']:.3f} (target {r['tgt'] or r['src']})")
    fn_dup = sorted([r for r in rows if r["cat"] in ("antonym", "loo") and r["exp"] == "distinct"
                     and verdict(r) == "similar"], key=lambda r: -r["sim1"])
    out(f"  related-but-distinct (antonym/confusing) shown as similar: {len(fn_dup)}")
    for r in fn_dup[:6]:
        out(f"    {r['cat']:8s} {r['q']!r:14} top1={r['id1']} sim={r['sim1']:.3f}")

    out("")
    out(f"elapsed {time.time() - t0:.0f}s")

    # ---------------- fixtures ----------------
    fx = [dict(cat=r["cat"], form=r["form"], q=r["q"], exp=r["exp"], src=r["src"], tgt=r["tgt"],
               ex=r["ex"], cn=r["cn"], id1=r["id1"], sim1=round(r["sim1"], 5), id2=r["id2"],
               sim2=round(r["sim2"], 5), rank=r["rank"], rel=r.get("rel")) for r in rows]
    json.dump(dict(model=MODEL, version=VERSION, seed=cal.SEED, rows=fx),
              open(FIX / "scores.json", "w", encoding="utf-8"), separators=(",", ":"), ensure_ascii=False)
    json.dump(dict(index="full" if FULL else "sample", index_rows=len(sid),
                   thresholds=th, cross_validation=cv, layers=layers, distributions=dist, retrieval=retr,
                   search_floors=search_floors, search_floors_end_to_end=e2e,
                   floors=floors, sensitivity={str(k): v for k, v in sens.items()}, sweep=sweep,
                   per_category=percat, visual_capture=vc_out,
                   rpc_check=dict(top1_agreement=f"{agree}/{n_cmp}", max_abs_diff=maxdiff,
                                  repo_equals_rpc=f"{eq_ok}/{len(sample_q)}"),
                   sample=dict(n=len(S), provenance=dict(Counter(prov.values())))),
              open(FIX / "report.json", "w", encoding="utf-8"), indent=1, default=str)
    Path(REPORT_TXT).write_text("\n".join(L), encoding="utf-8")


asyncio.run(main())
