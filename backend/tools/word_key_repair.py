"""Audit and (only on explicit request) repair words damaged by the pre-Unicode key.

Until the Unicode fix, vocab_schema.normalize_headword dropped every non-ASCII letter and
content_ingest stored that key as the headword:
    'résumé' -> headword 'rsum'      'café' (curated) -> canonical_key 'caf'
This tool finds such rows and proposes repairs. It never changes a word id, status,
provenance or content field: only `headword` and `canonical_key`.

    python tools/word_key_repair.py audit    --plan plan.json            (read-only)
    python tools/word_key_repair.py apply    --plan plan.json --confirm repair-word-keys
    python tools/word_key_repair.py rollback --batch wkr_... --confirm revert-word-keys

Connection: VOCABIST_WORDS_DB_URL (PostgreSQL DSN). Only localhost / *_test databases are
accepted unless --production is given together with --backup-verified; production use
needs owner approval and proposed migration 028 (backup table). Nothing runs automatically.

Repairs proposed by `audit`:
  restore_accents  the headword equals the legacy key of exactly one accented word that
                   the row's own definition/examples use ('rsum' + example "Send your
                   résumé." -> 'résumé'). Evidence-based; rows without such evidence are
                   only listed as `suspect` and never changed.
  rekey            canonical_key differs from normalize_headword(headword) (e.g. 'café'
                   stored with key 'caf').
A repair whose new key already belongs to another row is listed under `conflicts` and is
not applied (two rows would claim one word; a person decides).

`apply` runs in ONE transaction: lock words against writes, check every planned row still
has exactly the audited values (else nothing changes), copy old and new values to
public.word_key_repairs (batch id), update, check uniqueness, commit. `rollback` restores a
batch's old values on rows that still hold the repaired values.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from vocab_schema import legacy_normalize_headword, normalize_headword  # noqa: E402

APPLY_CONFIRM = "repair-word-keys"
ROLLBACK_CONFIRM = "revert-word-keys"
TEXT_FIELDS = ("simple_definition", "easy_meaning", "example", "easy_example", "detailed_definition", "usage_notes")
_TOKEN = re.compile(r"[^\W\d_]+(?:['\-][^\W\d_]+)*", re.UNICODE)


def _accented_tokens(texts: Iterable[Optional[str]]) -> List[str]:
    out = []
    for t in texts:
        for tok in _TOKEN.findall(unicodedata.normalize("NFC", t or "")):
            if not tok.isascii():
                out.append(tok)
    return out


def plan_repairs(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Pure: rows of {id, headword, canonical_key, <text fields>} -> repair plan."""
    repairs: List[Dict[str, Any]] = []
    suspects: List[Dict[str, Any]] = []
    for r in rows:
        hw = r.get("headword") or ""
        key = r.get("canonical_key") or ""
        new_hw, reason = hw, None
        if hw.isascii() and hw:
            # candidates: accented words in this row's own text whose legacy key is the headword
            cands = {normalize_headword(t) for t in _accented_tokens(r.get(f) for f in TEXT_FIELDS)
                     if legacy_normalize_headword(t) == hw.lower()}
            cands.discard(hw.lower())
            if len(cands) == 1:
                new_hw, reason = cands.pop(), "restore_accents"
            elif len(cands) > 1:
                suspects.append({"id": r["id"], "headword": hw, "candidates": sorted(cands)})
        new_key = normalize_headword(new_hw)
        if reason is None and key != new_key and new_key:
            reason = "rekey"
        if reason:
            repairs.append({"id": r["id"], "reason": reason, "old_headword": hw, "old_canonical_key": key,
                            "new_headword": new_hw, "new_canonical_key": new_key})
    # conflicts: a new key that another row (unchanged or repaired) also holds
    final_key = {r["id"]: r.get("canonical_key") or "" for r in rows}
    for p in repairs:
        final_key[p["id"]] = p["new_canonical_key"]
    owners: Dict[str, List[str]] = {}
    for wid, k in final_key.items():
        owners.setdefault(k, []).append(wid)
    ok, conflicts = [], []
    for p in repairs:
        others = [w for w in owners.get(p["new_canonical_key"], []) if w != p["id"]]
        (conflicts if others else ok).append({**p, "conflicts_with": others} if others else p)
    return {"repairs": ok, "conflicts": conflicts, "suspects": suspects, "scanned": len(rows),
            "summary": {"scanned": len(rows), "repairs": len(ok), "conflicts": len(conflicts),
                        "suspects": len(suspects),
                        "restore_accents": sum(1 for p in ok if p["reason"] == "restore_accents"),
                        "rekey": sum(1 for p in ok if p["reason"] == "rekey")}}


# --------------------------------------------------------------------------- DB
def _check_target(dsn: str, production: bool, backup_verified: bool) -> None:
    u = urlparse(dsn)
    local = u.hostname in ("localhost", "127.0.0.1", "postgres") and (u.path or "").lstrip("/").endswith("_test")
    if local:
        return
    if not (production and backup_verified):
        raise SystemExit("refusing a non-local database without --production --backup-verified")


def connect(dsn: str):
    import psycopg2
    conn = psycopg2.connect(dsn)
    conn.autocommit = False
    return conn


def read_words(conn) -> List[Dict[str, Any]]:
    cols = ["id", "headword", "canonical_key"] + list(TEXT_FIELDS)
    with conn.cursor() as c:
        c.execute("SET TRANSACTION READ ONLY")
        c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                  "AND table_name = 'words'")
        present = {r[0] for r in c.fetchall()}
        use = [x for x in cols if x in present]
        c.execute(f"SELECT {', '.join(use)} FROM public.words ORDER BY id")
        rows = [dict(zip(use, r)) for r in c.fetchall()]
    conn.rollback()
    return rows


def apply_plan(conn, plan: Dict[str, Any], actor: str) -> Dict[str, Any]:
    repairs = plan.get("repairs") or []
    if not repairs:
        return {"batch_id": None, "applied": 0}
    batch = "wkr_" + secrets.token_hex(6)
    try:
        with conn.cursor() as c:
            c.execute("LOCK TABLE public.words IN SHARE ROW EXCLUSIVE MODE")
            ids = [p["id"] for p in repairs]
            c.execute("SELECT id, headword, canonical_key FROM public.words WHERE id = ANY(%s)", (ids,))
            now = {r[0]: (r[1], r[2]) for r in c.fetchall()}
            for p in repairs:
                if now.get(p["id"]) != (p["old_headword"], p["old_canonical_key"]):
                    raise RuntimeError("VOCABIST_REPAIR_STATE_CHANGED")
            for p in repairs:
                c.execute("INSERT INTO public.word_key_repairs (batch_id, word_id, reason, old_headword, "
                          "old_canonical_key, new_headword, new_canonical_key, applied_by) "
                          "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                          (batch, p["id"], p["reason"], p["old_headword"], p["old_canonical_key"],
                           p["new_headword"], p["new_canonical_key"], actor))
                c.execute("UPDATE public.words SET headword = %s, canonical_key = %s WHERE id = %s "
                          "AND headword = %s AND canonical_key = %s",
                          (p["new_headword"], p["new_canonical_key"], p["id"], p["old_headword"],
                           p["old_canonical_key"]))
                if c.rowcount != 1:
                    raise RuntimeError("VOCABIST_REPAIR_STATE_CHANGED")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"batch_id": batch, "applied": len(repairs)}


def rollback_batch(conn, batch: str) -> Dict[str, Any]:
    if not re.match(r"^wkr_[0-9a-f]{12}$", batch or ""):
        raise SystemExit("invalid batch id")
    restored = skipped = 0
    try:
        with conn.cursor() as c:
            c.execute("LOCK TABLE public.words IN SHARE ROW EXCLUSIVE MODE")
            c.execute("SELECT id, word_id, old_headword, old_canonical_key, new_headword, new_canonical_key "
                      "FROM public.word_key_repairs WHERE batch_id = %s AND reverted_at IS NULL", (batch,))
            for rid, wid, oh, ok, nh, nk in c.fetchall():
                c.execute("UPDATE public.words SET headword = %s, canonical_key = %s WHERE id = %s "
                          "AND headword = %s AND canonical_key = %s", (oh, ok, wid, nh, nk))
                if c.rowcount == 1:
                    restored += 1
                    c.execute("UPDATE public.word_key_repairs SET reverted_at = now() WHERE id = %s", (rid,))
                else:
                    skipped += 1            # edited since the repair: left alone, still listed
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"batch_id": batch, "restored": restored, "skipped_changed_since": skipped}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["audit", "apply", "rollback"])
    ap.add_argument("--plan", type=Path)
    ap.add_argument("--batch", default="")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--actor", default="tool:word_key_repair")
    ap.add_argument("--production", action="store_true")
    ap.add_argument("--backup-verified", action="store_true")
    a = ap.parse_args(argv)
    dsn = os.environ.get("VOCABIST_WORDS_DB_URL", "")
    if not dsn:
        raise SystemExit("VOCABIST_WORDS_DB_URL is not set")
    _check_target(dsn, a.production, a.backup_verified)
    conn = connect(dsn)
    try:
        if a.stage == "audit":
            plan = plan_repairs(read_words(conn))
            if a.plan:
                a.plan.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
            print(json.dumps(plan["summary"]))
        elif a.stage == "apply":
            if a.confirm != APPLY_CONFIRM or not a.plan:
                raise SystemExit(f"apply needs --plan and --confirm {APPLY_CONFIRM}")
            print(json.dumps(apply_plan(conn, json.loads(a.plan.read_text(encoding="utf-8")), a.actor)))
        else:
            if a.confirm != ROLLBACK_CONFIRM:
                raise SystemExit(f"rollback needs --confirm {ROLLBACK_CONFIRM}")
            print(json.dumps(rollback_batch(conn, a.batch)))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
