"""Idempotent backfill tool: migrate existing PostgreSQL tts_cache WAV blobs to Cloudflare R2.

Dry-run by default (--apply to upload & update metadata, --clear-pg-audio to NULL out PG BYTEA
only after verifying R2 object existence + SHA-256). Never prints credentials.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from typing import Any, Dict, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai import r2_storage  # noqa: E402
from ai.audio import is_wav, sha256_hex, transcode_wav_async  # noqa: E402
from db import get_db  # noqa: E402
from db.supabase_repo import _pg_to_bytes  # noqa: E402


async def migrate_row(
    repo: Any,
    row: Dict[str, Any],
    *,
    fmt: str = "mp3",
    voice: str = "Magpie-Multilingual.EN-US.Sofia",
    apply: bool = False,
    clear_pg_audio: bool = False,
) -> Dict[str, Any]:
    key = row["key"]
    raw_audio = _pg_to_bytes(row.get("audio"))
    if not raw_audio:
        return {"key": key, "status": "skipped_no_pg_audio"}
    if row.get("object_key") and not clear_pg_audio:
        return {"key": key, "status": "skipped_already_r2", "object_key": row["object_key"]}

    payload = await transcode_wav_async(raw_audio, fmt=fmt) if is_wav(raw_audio) else raw_audio
    digest = sha256_hex(payload)
    obj_key = row.get("object_key") or r2_storage.object_key_for(key, fmt=fmt, voice=voice)
    if not apply:
        return {
            "key": key,
            "status": "dry_run_would_migrate",
            "object_key": obj_key,
            "wav_bytes": len(raw_audio),
            "compressed_bytes": len(payload),
        }

    ctype = "audio/mpeg" if fmt == "mp3" else "audio/ogg"
    existing = await r2_storage.head_object(obj_key)
    if not existing or existing.get("sha256") != digest:
        await r2_storage.put_object(obj_key, payload, ctype, sha256_hex=digest)
        verified = await r2_storage.head_object(obj_key)
        if not verified or verified.get("sha256") != digest:
            raise RuntimeError(f"R2 checksum verification failed for {key}")

    await repo.update_tts_cache_r2(
        key,
        obj_key,
        fmt,
        voice,
        len(payload),
        digest,
        clear_audio=clear_pg_audio,
    )
    return {
        "key": key,
        "status": "migrated",
        "object_key": obj_key,
        "compressed_bytes": len(payload),
        "cleared_pg": clear_pg_audio,
    }


async def run_migration(*, fmt: str, apply: bool, clear_pg_audio: bool, limit: int) -> Dict[str, Any]:
    if apply and not r2_storage.is_configured():
        raise RuntimeError("R2_ENDPOINT, R2_BUCKET, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY are required")
    repo = get_db()
    sb = await repo._client()
    r = await sb.table("tts_cache").select("key,audio,object_key,format,voice").not_.is_("audio", "null").limit(limit).execute()
    rows = r.data or []
    results = []
    for row in rows:
        results.append(await migrate_row(repo, row, fmt=fmt, apply=apply, clear_pg_audio=clear_pg_audio))
    return {"total": len(rows), "apply": apply, "results": results}


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description="Migrate tts_cache WAV blobs to Cloudflare R2")
    ap.add_argument("--format", choices=("mp3", "opus"), default="mp3")
    ap.add_argument("--apply", action="store_true", help="Actually upload to R2 and update tts_cache")
    ap.add_argument("--clear-pg-audio", action="store_true", help="Set tts_cache.audio=NULL after R2 verify")
    ap.add_argument("--limit", type=int, default=100)
    args = ap.parse_args(argv)
    summary = asyncio.run(run_migration(fmt=args.format, apply=args.apply, clear_pg_audio=args.clear_pg_audio, limit=args.limit))
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
