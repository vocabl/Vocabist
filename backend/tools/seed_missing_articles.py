"""Add repository reading articles (seed_data.ARTICLES) that a database does not have.

The API seeds articles only into an empty database, so articles added to the
repository later never reach an existing one. This tool lists them and, only with
--apply, inserts the missing ones. Existing articles are never changed.

    python tools/seed_missing_articles.py            # dry run: what would be added
    python tools/seed_missing_articles.py --apply    # insert the missing articles

Uses the database the API is configured for (DB_BACKEND, SUPABASE_URL, ...). Run it
deliberately, against the intended database; it is not run on deploy.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))


async def main(apply: bool) -> int:
    from db import get_db
    from seed_data import ARTICLES, TOPICS
    repo = get_db()
    topics = {t["slug"] for t in TOPICS}
    missing = [a for a in ARTICLES if not await repo.get_article_by_id(a["id"])]
    for a in missing:
        print(f"missing: {a['id']} ({a['level']}, {a['topic']}): {a['title']}")
    bad = [a["id"] for a in missing if a["topic"] not in topics]
    if bad:
        print(f"refusing: unknown topic for {bad}")
        return 2
    if not missing:
        print("nothing to add")
        return 0
    if not apply:
        print(f"dry run: {len(missing)} article(s) would be added; re-run with --apply")
        return 0
    await repo.seed_articles([dict(a) for a in missing])
    print(f"added {len(missing)} article(s)")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="insert the missing articles")
    sys.exit(asyncio.run(main(ap.parse_args().apply)))
