"""Resumable, idempotent backfill of passage embeddings for PUBLISHED words.

    python backend/tools/backfill_embeddings.py [--dry-run]

- Target identity: registry.ACTIVE_EMBEDDING_KEY (nvidia/nemotron-3.5-embed-1b / v2).
- Uses the existing gateway (input_type=passage) and repository upsert.
- A word is skipped when its stored content_hash equals the hash of its current
  canonical embedding text, so re-running only does the remaining/changed work.
- Only status=PUBLISHED words are embedded (REVIEW / rejected words are not).
- Other identities (e.g. the 767 v1 rows) are never read for writing or touched.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND / ".env")
sys.path.insert(0, str(BACKEND))

from ai import registry  # noqa: E402
from ai.tasks.semantic_search import (  # noqa: E402
    build_embedding_text, content_hash, generate_embeddings_for_words,
)
from db import get_db  # noqa: E402

MAX_PASSES = 3
BATCH = 20


async def main(dry_run: bool) -> int:
    key, model, version, dims = registry.active_embedding_identity()
    repo = get_db()
    print(f"identity: {key} -> {model} / {version} ({dims}d)", flush=True)
    published = [w for w in await repo.find_published_words() if w.get("status") == "PUBLISHED"]
    print(f"published words: {len(published)}", flush=True)

    totals = {"generated": 0, "failed": 0}
    for p in range(1, MAX_PASSES + 1):
        stored = {d["word_id"]: d.get("content_hash")
                  for d in await repo.get_all_embedding_hashes(model, version)}
        todo = [w for w in published
                if stored.get(w["id"]) != content_hash(build_embedding_text(w))]
        reused = len(published) - len(todo)
        missing = sum(1 for w in todo if w["id"] not in stored)
        print(f"pass {p}: reuse {reused} (hash match), to embed {len(todo)} "
              f"({missing} missing, {len(todo) - missing} stale)", flush=True)
        if p == 1:
            totals["reused_initially"] = reused
        if not todo or dry_run:
            break
        t0 = time.monotonic()
        for i in range(0, len(todo), BATCH):
            res = await generate_embeddings_for_words(
                repo, todo[i:i + BATCH], model=model, version=version,
                admin_id="backfill-v2", batch_size=BATCH, existing_hashes=stored,
            )
            totals["generated"] += res["successful"]
            totals["failed"] += res["failed"]
            done = min(i + BATCH, len(todo))
            if (i // BATCH) % 5 == 0 or done == len(todo):
                print(f"  {done}/{len(todo)} processed (ok {totals['generated']}, "
                      f"failed {totals['failed']})", flush=True)
        print(f"pass {p} took {time.monotonic() - t0:.0f}s", flush=True)
        if totals["failed"]:
            await asyncio.sleep(5)          # transient errors: retry next pass

    final = {d["word_id"]: d.get("content_hash")
             for d in await repo.get_all_embedding_hashes(model, version)}
    remaining = [w["id"] for w in published if final.get(w["id"]) != content_hash(build_embedding_text(w))]
    print(f"RESULT generated={totals['generated']} reused_initially={totals.get('reused_initially')} "
          f"failed_attempts={totals['failed']} remaining={len(remaining)}", flush=True)
    if remaining:
        print("remaining ids:", remaining[:50], flush=True)
    return 0 if not remaining or dry_run else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args().dry_run)))
