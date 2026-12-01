"""Read-only integrity checks for the embedding index and protected data.

    python backend/tools/verify_embeddings.py snapshot <out.json>
    python backend/tools/verify_embeddings.py verify   [<baseline.json>]

snapshot : fingerprints the v1 embeddings, vocabulary and user data tables.
verify   : validates the active-identity (v2) index against published words and,
           when a baseline is given, confirms every fingerprint is unchanged.
Never writes to the database. Prints only counts and hash prefixes.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path

import httpx
from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND / ".env")
sys.path.insert(0, str(BACKEND))

from ai import registry  # noqa: E402
from ai.tasks.semantic_search import build_embedding_text, content_hash  # noqa: E402
from db import get_db  # noqa: E402

SB = os.environ["SUPABASE_URL"].rstrip("/")
SK = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
HDR = {"apikey": SK, "Authorization": f"Bearer {SK}"}

# table -> primary-key column used for stable ordering
PROTECTED = {
    "words": "id", "users": "user_id", "profiles": "user_id", "subscriptions": "id",
    "user_word_progress": "id", "saved_words": "id", "study_sessions": "id",
}


def fetch(table, params, page=1000):
    rows = []
    off = 0
    while True:
        r = httpx.get(f"{SB}/rest/v1/{table}", headers=HDR, timeout=180,
                      params={**params, "offset": off, "limit": page})
        r.raise_for_status()
        chunk = r.json()
        rows += chunk
        if len(chunk) < page:
            return rows
        off += page


def v1_fingerprint():
    """Same construction as the earlier pilot/calibration fingerprint (274c3ccc...)."""
    rows = fetch("word_embeddings", {"select": "id,word_id,content_hash,updated_at,embedding",
                                     "embedding_model": "eq.nemotron-embed",
                                     "embedding_version": "eq.v1", "order": "id"}, page=500)
    h = hashlib.sha256()
    for r in rows:
        h.update(f"{r['id']}|{r['word_id']}|{r['content_hash']}|{r['updated_at']}|{r['embedding']}".encode())
    return len(rows), h.hexdigest()[:20]


def table_fingerprint(table, pk):
    rows = fetch(table, {"select": "*", "order": pk})
    h = hashlib.sha256()
    for r in rows:
        h.update(json.dumps(r, sort_keys=True, ensure_ascii=False).encode())
    return len(rows), h.hexdigest()[:20]


def snapshot():
    snap = {"v1_embeddings": v1_fingerprint()}
    for t, pk in PROTECTED.items():
        snap[t] = table_fingerprint(t, pk)
    return snap


async def verify_index():
    key, model, version, dims = registry.active_embedding_identity()
    repo = get_db()
    published = [w for w in await repo.find_published_words() if w.get("status") == "PUBLISHED"]
    pub_ids = {w["id"] for w in published}
    rows = fetch("word_embeddings", {"select": "id,word_id,embedding_model,embedding_version,content_hash,embedding",
                                     "embedding_model": f"eq.{model}", "embedding_version": f"eq.{version}",
                                     "order": "id"}, page=200)
    by_word = Counter(r["word_id"] for r in rows)
    bad_dims = bad_finite = bad_norm = 0
    norms = []
    for r in rows:
        v = json.loads(r["embedding"])
        if len(v) != dims:
            bad_dims += 1
            continue
        if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in v):
            bad_finite += 1
            continue
        n = math.sqrt(sum(x * x for x in v))
        norms.append(n)
        if abs(n - 1.0) > 1e-3:
            bad_norm += 1
    want = {w["id"]: content_hash(build_embedding_text(w)) for w in published}
    have = {r["word_id"]: r["content_hash"] for r in rows}
    hash_mismatch = [i for i in pub_ids if i in have and have[i] != want[i]]
    missing = sorted(pub_ids - set(have))
    extra = sorted(set(have) - pub_ids)
    report = {
        "identity": f"{model}/{version}",
        "published_words": len(published),
        "rows": len(rows),
        "distinct_words": len(by_word),
        "duplicate_word_rows": sum(n - 1 for n in by_word.values() if n > 1),
        "missing_published": len(missing),
        "rows_for_non_published": len(extra),
        "bad_dims": bad_dims, "non_finite": bad_finite, "not_unit_norm": bad_norm,
        "norm_min": round(min(norms), 6) if norms else None,
        "norm_max": round(max(norms), 6) if norms else None,
        "content_hash_mismatch": len(hash_mismatch),
        "identities_in_table": sorted(
            f"{k[0]}/{k[1]}={n}" for k, n in Counter(
                (r["embedding_model"], r["embedding_version"])
                for r in fetch("word_embeddings", {"select": "embedding_model,embedding_version", "order": "id"})
            ).items()),
    }
    ok = (report["rows"] == report["published_words"] == report["distinct_words"]
          and not (report["duplicate_word_rows"] or report["missing_published"]
                   or report["rows_for_non_published"] or bad_dims or bad_finite or bad_norm
                   or report["content_hash_mismatch"]))
    report["index_ok"] = ok
    if missing:
        report["missing_ids"] = missing[:20]
    if extra:
        report["extra_ids"] = extra[:20]
    return report


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "verify"
    if mode == "snapshot":
        out = sys.argv[2]
        snap = snapshot()
        Path(out).write_text(json.dumps(snap, indent=1), encoding="utf-8")
        for k, (n, fp) in snap.items():
            print(f"SNAP {k:20s} rows={n:6d} fp={fp}")
        return 0
    report = asyncio.run(verify_index())
    for k, v in report.items():
        print(f"INDEX {k}: {v}")
    rc = 0 if report["index_ok"] else 1
    if len(sys.argv) > 2:
        base = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        now = snapshot()
        for k in base:
            same = tuple(base[k]) == tuple(now[k])
            print(f"UNCHANGED {k:20s} {same} rows {base[k][0]} -> {now[k][0]} fp {base[k][1]} -> {now[k][1]}")
            rc |= 0 if same else 2
    print("VERIFY_RC", rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
