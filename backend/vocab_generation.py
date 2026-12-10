"""Target-driven AI vocabulary generation (admin bulk-generation jobs).

The requested count is the number of NEW, VALID, UNIQUE words persisted by the job.
Duplicates (of the bank or of this job) and rejected entries never count. The engine
keeps asking the model for more words, sized by the observed yield, until one of
these happens:

    target reached ............................ COMPLETED
    admin cancelled the job ................... CANCELLED
    candidate budget / batch limit / time limit PARTIAL (or FAILED when nothing was saved)
    N consecutive batches with no new word .... PARTIAL / FAILED  ("saturated")
    N consecutive provider failures ........... PARTIAL / FAILED  ("provider_unavailable")
    provider configuration error .............. PARTIAL / FAILED  (no retry)
    database error ............................ PARTIAL / FAILED  (never COMPLETED)

Every PARTIAL / FAILED job stores `stop_reason` (a code) and `stop_detail` (a sentence).

This module is pure: the job store, repository, model call, sleep and clock are
injected, so the whole lifecycle is testable without a provider, a database or
FastAPI. ai/jobs.py wires it to the file-based job store and the AI gateway.

Words are written through content_ingest.ingest_word with provenance AI_GENERATED,
which always assigns REVIEW. Nothing here publishes.
"""
from __future__ import annotations

import asyncio
import math
import os
import random
import time
import uuid
import weakref
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Set, Tuple

from vocab_schema import canonical_id, normalize_headword

# --------------------------------------------------------------------------- #
# Statuses and stop reasons (string values match ai.schemas.JobStatus)
# --------------------------------------------------------------------------- #
QUEUED, RUNNING, COMPLETED, PARTIAL, FAILED, CANCELLED = (
    "QUEUED", "RUNNING", "COMPLETED", "PARTIAL", "FAILED", "CANCELLED")
ACTIVE_STATUSES = (QUEUED, RUNNING)
TERMINAL_STATUSES = (COMPLETED, PARTIAL, FAILED, CANCELLED)
RESUMABLE_STATUSES = (PARTIAL, FAILED)

R_TARGET = "target_reached"
R_CANCELLED = "cancelled"
R_BUDGET = "candidate_budget_exhausted"
R_BATCH_LIMIT = "batch_limit"
R_TIME_LIMIT = "time_limit"
R_SATURATED = "saturated"
R_PROVIDER = "provider_unavailable"
R_PROVIDER_CONFIG = "provider_configuration"
R_DATABASE = "database_error"
R_INTERRUPTED = "interrupted"
R_INTERNAL = "internal_error"

PROVENANCE = "AI_GENERATED"


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass
class GenerationConfig:
    """Limits for one run of a job. Every loop exit is bounded by one of these."""
    max_batch_size: int = 20            # words asked per model call (bounds tokens/timeouts)
    min_batch_size: int = 5
    prior_yield: float = 0.6            # assumed share of new words before any batch
    prior_weight: float = 10.0          # how many candidates the prior is worth
    min_yield: float = 0.2              # floor for sizing: never ask > 5x the remaining
    candidate_factor: float = 5.0       # candidate budget = remaining x factor (= 1 / min_yield) ...
    min_candidate_budget: int = 60      # ... but at least this many
    max_batches_per_run: int = 150
    max_runtime_s: float = 3600.0
    max_consecutive_failures: int = 4   # each failure = the whole model chain failed
    max_zero_yield_batches: int = 4
    retry_backoff_s: float = 2.0
    retry_backoff_max_s: float = 30.0
    rate_limit_backoff_s: float = 10.0
    rate_limit_backoff_max_s: float = 60.0
    exclusion_cap: int = 200            # headwords sent as "do not repeat"
    exclusion_job_share: float = 0.5    # up to this share comes from this job's own words
    exclusion_char_budget: int = 3000
    seen_keys_cap: int = 5000           # in-job dedupe memory persisted with the job
    stale_after_s: float = 900.0        # RUNNING without heartbeat for this long = interrupted
    max_resumes: int = 5
    log_cap: int = 50

    @classmethod
    def from_env(cls) -> "GenerationConfig":
        c = cls()
        c.max_batch_size = max(1, _env_int("VOCAB_GEN_MAX_BATCH", c.max_batch_size))
        c.min_batch_size = max(1, min(c.max_batch_size, _env_int("VOCAB_GEN_MIN_BATCH", c.min_batch_size)))
        c.candidate_factor = max(1.0, _env_float("VOCAB_GEN_CANDIDATE_FACTOR", c.candidate_factor))
        c.max_batches_per_run = max(1, _env_int("VOCAB_GEN_MAX_BATCHES", c.max_batches_per_run))
        c.max_runtime_s = max(60.0, _env_float("VOCAB_GEN_MAX_RUNTIME_S", c.max_runtime_s))
        c.max_consecutive_failures = max(1, _env_int("VOCAB_GEN_MAX_FAILURES", c.max_consecutive_failures))
        c.max_zero_yield_batches = max(1, _env_int("VOCAB_GEN_MAX_ZERO_YIELD", c.max_zero_yield_batches))
        c.exclusion_cap = max(0, _env_int("VOCAB_GEN_EXCLUSION_CAP", c.exclusion_cap))
        return c


# --------------------------------------------------------------------------- #
# Provider error classification (duck-typed on ai.errors' `code` attribute so this
# module does not import the ai package)
# --------------------------------------------------------------------------- #
_TRANSIENT_CODES = {"timeout", "provider_server_error", "connection_error",
                    "malformed_output", "model_unavailable"}
_FATAL_CODES = {"configuration_error", "auth_error", "bad_request"}


def classify_error(e: BaseException) -> Tuple[str, str]:
    """-> (kind, code); kind is 'rate_limited', 'transient' or 'fatal'."""
    code = getattr(e, "code", None)
    if code is None:
        return "fatal", R_INTERNAL               # a bug: retrying would repeat it
    if code == "rate_limited":
        return "rate_limited", code
    if code in _TRANSIENT_CODES:
        return "transient", code
    if code in _FATAL_CODES:
        return "fatal", code
    if code == "no_model_available":
        reasons = [a.get("reason") for a in (getattr(e, "attempts", None) or []) if isinstance(a, dict)]
        if not reasons:
            return "fatal", "no_model_available"   # empty chain: every model disabled
        if all(r in ("configuration_error", "auth_error") for r in reasons):
            return "fatal", reasons[-1]
        if reasons[-1] == "bad_request":
            return "fatal", "bad_request"
        if "rate_limited" in reasons:
            return "rate_limited", "all_models_failed"
        return "transient", "all_models_failed"
    return "transient", str(code)


def error_text(e: BaseException) -> str:
    msg = getattr(e, "message", None) or str(e) or type(e).__name__
    code = getattr(e, "code", None)
    reasons = [f"{a.get('model')}:{a.get('reason')}" for a in (getattr(e, "attempts", None) or [])
               if isinstance(a, dict)]
    out = f"{code}: {msg}" if code else f"{type(e).__name__}: {msg}"
    if reasons:
        out += " [" + ", ".join(reasons) + "]"
    return out[:400]


# --------------------------------------------------------------------------- #
# Duplicate detection
# --------------------------------------------------------------------------- #
# Plural-looking words that are their own lemma; never treated as an inflection.
_LEXICAL_PLURALS = {
    "glasses", "clothes", "news", "goods", "means", "savings", "belongings", "arms",
    "manners", "scissors", "trousers", "jeans", "pants", "shorts", "stairs", "series",
    "species", "thanks", "outskirts", "premises", "headquarters", "physics",
    "mathematics", "economics", "politics", "athletics", "ethics", "linguistics",
    "statistics", "electronics", "customs", "earnings", "surroundings", "remains",
    "lodgings", "riches", "odds", "proceeds", "regards", "spirits", "works",
}


def norm_pos(pos: Any) -> str:
    p = str(pos or "").strip().lower().rstrip(".")
    return {"n": "noun", "v": "verb", "adj": "adjective", "adv": "adverb"}.get(p, p)


def inflection_bases(key: str, pos: Any) -> List[str]:
    """Regular base forms `key` could be an inflection of, for its part of speech.

    Deliberately conservative: only single words of 4+ letters, only noun plurals and
    regular verb forms. A match only counts when the base exists with the SAME part of
    speech (see find_inflection_duplicate), so 'building' (noun) never matches
    'build' (verb) and 'interested' (adjective) never matches 'interest'.
    """
    p = norm_pos(pos)
    if not key or " " in key or "-" in key or "'" in key or len(key) < 4 or key in _LEXICAL_PLURALS:
        return []
    out: List[str] = []
    if p in ("noun", "verb"):
        if key.endswith("ies"):
            out.append(key[:-3] + "y")
        if key.endswith("es"):
            out.append(key[:-2])
        if key.endswith("s") and not key.endswith("ss"):
            out.append(key[:-1])
    if p == "verb":
        if key.endswith("ied"):
            out.append(key[:-3] + "y")
        if key.endswith("ed"):
            out += [key[:-2], key[:-1]]
            if len(key) > 5 and key[-3] == key[-4]:
                out.append(key[:-3])            # stopped -> stop
        if key.endswith("ing"):
            out += [key[:-3], key[:-3] + "e"]
            if len(key) > 6 and key[-4] == key[-5]:
                out.append(key[:-4])            # running -> run
    seen: List[str] = []
    for b in out:
        if len(b) >= 3 and b != key and b not in seen:
            seen.append(b)
    return seen


def find_inflection_duplicate(key: str, pos: Any, lookup: Callable[[str], Optional[Dict[str, Any]]]) -> Optional[str]:
    p = norm_pos(pos)
    if not p:
        return None
    for base in inflection_bases(key, p):
        rec = lookup(base)
        if rec and norm_pos(rec.get("pos")) == p:
            return base
    return None


class WordIndex:
    """Headword keys of the bank (+ this job's new words), with part of speech and level.

    Loaded once per run; kept current as words are created. Also groups keys by
    (level, part of speech) so the exclusion list can be relevant without a query.
    """

    def __init__(self, rows: Iterable[Dict[str, Any]]):
        self.rows: List[Dict[str, Any]] = []
        self.by_key: Dict[str, Dict[str, Any]] = {}
        self.ids: Set[str] = set()
        self._groups: Dict[Tuple[str, str], List[str]] = {}
        for r in rows:
            self.add(r.get("headword", ""), r.get("id"), r.get("part_of_speech"), r.get("cefr"), row=r)

    def add(self, headword: str, wid: Optional[str], pos: Any = None, cefr: Any = None,
            row: Optional[Dict[str, Any]] = None) -> None:
        key = normalize_headword(headword)
        if wid:
            self.ids.add(wid)
        if not key or key in self.by_key:
            return
        rec = {"id": wid, "pos": norm_pos(pos), "cefr": str(cefr or "").upper()}
        self.by_key[key] = rec
        self.rows.append(row if row is not None else {"id": wid, "headword": key})
        for g in ((rec["cefr"], rec["pos"]), (rec["cefr"], ""), ("", rec["pos"]), ("", "")):
            self._groups.setdefault(g, []).append(key)

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        return self.by_key.get(key)

    def group(self, cefr: Optional[str], pos: Optional[str]) -> List[str]:
        return self._groups.get((str(cefr or "").upper(), norm_pos(pos)), [])

    @classmethod
    async def load(cls, repo) -> "WordIndex":
        loader = getattr(repo, "load_words_lexical_index", None)
        rows = await (loader() if loader else repo.load_all_words_minimal())
        return cls(rows or [])


def _pos_filter(params: Dict[str, Any]) -> str:
    p = norm_pos(params.get("part_of_speech"))
    return "" if p in ("", "mixed", "any") else p


# Initial-letter groups of roughly similar share of English headwords. When the bank
# already holds more relevant words than the exclusion list can carry, each batch asks
# for words starting with one group, and only that slice of the bank is excluded, so
# the bounded list covers (nearly) every relevant existing word for that batch.
LETTER_GROUPS: List[str] = ["s", "c", "p", "dm", "br", "ae", "ft", "ghl", "iou", "nw", "jkqvxyz"]


def relevant_keys(index: WordIndex, params: Dict[str, Any]) -> List[str]:
    cefr = str(params.get("cefr") or "").upper()
    pos = _pos_filter(params)
    if cefr and pos:
        return index.group(cefr, pos)
    if cefr:
        return index.group(cefr, "")
    if pos:
        return index.group("", pos)
    return index.group("", "")


def needs_letter_focus(index: WordIndex, params: Dict[str, Any], cfg: GenerationConfig) -> bool:
    return len(relevant_keys(index, params)) > cfg.exclusion_cap // 2


def build_exclusions(job_keys_newest_first: List[str], index: WordIndex, params: Dict[str, Any],
                     cfg: GenerationConfig, rng: random.Random, letters: Optional[str] = None) -> List[str]:
    """Bounded "do not repeat" list: this job's own proposals first (the model repeats
    itself most), then a rotating sample of bank words at the same level and part of
    speech, then the same level. Never the whole bank. With `letters`, only words that
    start with one of those letters are considered (the batch is asked for those)."""
    cap = cfg.exclusion_cap
    out: List[str] = []
    seen: Set[str] = set()
    chars = 0
    if letters:
        # this job's words in the focus letters first, then its other recent words: the
        # model's favourite words leak through a letter constraint and must stay excluded
        inside = [k for k in job_keys_newest_first if k[:1] in letters]
        job_keys_newest_first = inside + [k for k in job_keys_newest_first if k[:1] not in letters]

    def take(k: str) -> bool:
        nonlocal chars
        if k in seen or not k:
            return True
        if len(out) >= cap or chars + len(k) + 2 > cfg.exclusion_char_budget:
            return False
        out.append(k)
        seen.add(k)
        chars += len(k) + 2
        return True

    job_cap = int(cap * cfg.exclusion_job_share)
    for k in job_keys_newest_first[:job_cap]:
        if not take(k):
            break
    cefr = str(params.get("cefr") or "").upper()
    pos = _pos_filter(params)
    tiers = []
    if cefr and pos:
        tiers.append(index.group(cefr, pos))
    if cefr:
        tiers.append(index.group(cefr, ""))
    elif pos:
        tiers.append(index.group("", pos))
    if not tiers:
        tiers.append(index.group("", ""))
    for tier in tiers:
        room = cap - len(out)
        if room <= 0:
            break
        pool = [k for k in tier if k not in seen and (not letters or k[:1] in letters)]
        pick = pool if len(pool) <= room else rng.sample(pool, room)
        for k in pick:
            if not take(k):
                return out
    return out


# --------------------------------------------------------------------------- #
# Persistence of one batch
# --------------------------------------------------------------------------- #
class PersistenceError(Exception):
    """The database failed while saving a batch. `partial` holds what was saved."""

    def __init__(self, message: str, partial: "BatchOutcome"):
        super().__init__(message)
        self.partial = partial


@dataclass
class BatchOutcome:
    created: List[Dict[str, str]] = field(default_factory=list)   # [{id, headword}]
    dup_existing: int = 0
    dup_job: int = 0
    dup_inflection: int = 0
    rejected: int = 0
    surplus: int = 0          # valid-looking, not saved: the target was already met
    reject_codes: Dict[str, int] = field(default_factory=dict)

    @property
    def duplicates(self) -> int:
        return self.dup_existing + self.dup_job + self.dup_inflection


_persist_locks: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def _persist_lock() -> asyncio.Lock:
    """One lock per event loop: batches of concurrent jobs are saved one at a time, so
    two jobs never both create (and both count) the same headword."""
    loop = asyncio.get_running_loop()
    lock = _persist_locks.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _persist_locks[loop] = lock
    return lock


class BatchPersister:
    def __init__(self, repo, index: WordIndex, context: Dict[str, Any],
                 ingest_fn: Optional[Callable[..., Awaitable[Dict[str, Any]]]] = None):
        self.repo = repo
        self.index = index
        self.context = context
        if ingest_fn is None:
            from content_ingest import ingest_word as ingest_fn
        self.ingest_fn = ingest_fn

    async def persist(self, entries: List[Dict[str, Any]], remaining: int, seen: "SeenKeys",
                      on_pending: Optional[Callable[[List[str]], Awaitable[None]]] = None) -> BatchOutcome:
        res = BatchOutcome()
        candidates: List[Tuple[Dict[str, Any], str, str]] = []
        for e in entries:
            key = normalize_headword((e or {}).get("headword"))
            if not key:
                res.rejected += 1
                res.reject_codes["MISSING_HEADWORD"] = res.reject_codes.get("MISSING_HEADWORD", 0) + 1
                continue
            if key in seen:
                res.dup_job += 1
                continue
            seen.add(key)
            if self.index.get(key):
                res.dup_existing += 1
                continue
            if find_inflection_duplicate(key, e.get("part_of_speech"), self.index.get):
                res.dup_inflection += 1
                continue
            cid = canonical_id(key)
            if not cid or cid in self.index.ids:
                res.dup_existing += 1              # e.g. "well being" vs stored "well-being"
                continue
            candidates.append((e, key, cid))
        if not candidates:
            return res

        async with _persist_lock():
            # One fresh read per batch: words created since the index was loaded (another
            # admin, another job, an import) are duplicates and must not be overwritten.
            try:
                fresh = await self.repo.find_words_by_ids([c for _, _, c in candidates])
            except Exception as ex:  # noqa: BLE001
                raise PersistenceError(f"duplicate check failed: {type(ex).__name__}: {ex}", res)
            for row in fresh or []:
                self.index.add(row.get("headword") or row.get("id", ""), row.get("id"),
                               row.get("part_of_speech"), row.get("cefr"))
            todo = [c for c in candidates if c[2] not in self.index.ids]
            res.dup_existing += len(candidates) - len(todo)
            if on_pending is not None and todo:
                await on_pending([c for _, _, c in todo])
            attempted = 0
            for e, key, cid in todo:
                if len(res.created) >= remaining:
                    break        # target met: never save more than requested (no overshoot)
                attempted += 1
                try:
                    # insert-only: a word committed elsewhere since the check above is never
                    # overwritten; it comes back as "exists" (a duplicate)
                    out = await self.ingest_fn(self.repo, e, provenance=PROVENANCE, context=self.context,
                                               insert_only=True)
                except Exception as ex:  # noqa: BLE001
                    raise PersistenceError(f"saving '{key}' failed: {type(ex).__name__}: {ex}", res)
                action = out.get("action")
                if action == "created":
                    res.created.append({"id": out.get("id") or cid, "headword": key})
                    self.index.add(key, out.get("id") or cid, e.get("part_of_speech"), e.get("cefr"))
                elif action == "exists":
                    res.dup_existing += 1
                else:
                    res.rejected += 1
                    for err in ((out.get("validation") or {}).get("errors") or []):
                        c = err.get("code", "INVALID")
                        res.reject_codes[c] = res.reject_codes.get(c, 0) + 1
            res.surplus = len(todo) - attempted
        return res


class SeenKeys:
    """Insertion-ordered set of every headword key proposed in this job."""

    def __init__(self, keys: Iterable[str] = ()):
        self._d: Dict[str, None] = dict.fromkeys(k for k in keys if k)

    def __contains__(self, k: str) -> bool:
        return k in self._d

    def add(self, k: str) -> None:
        self._d.pop(k, None)
        self._d[k] = None

    def newest_first(self, n: Optional[int] = None) -> List[str]:
        keys = list(self._d.keys())
        keys.reverse()
        return keys if n is None else keys[:n]

    def __len__(self) -> int:
        return len(self._d)


# --------------------------------------------------------------------------- #
# Pure job-record helpers
# --------------------------------------------------------------------------- #
def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _parse_ts(v: Any) -> Optional[float]:
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, datetime):
        return v.timestamp() if v.tzinfo else v.replace(tzinfo=timezone.utc).timestamp()
    if isinstance(v, str) and v:
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
            return d.timestamp() if d.tzinfo else d.replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            return None
    return None


def new_job_record(job_id: str, params: Dict[str, Any], admin_id: str, now: float) -> Dict[str, Any]:
    requested = int(params.get("count", 10))
    return {
        "id": job_id,
        "task": "vocabulary_generation",
        "status": QUEUED,
        "params": params,
        "requested_count": requested,
        "generated_count": 0,         # candidates returned by the model
        "valid_count": 0,             # NEW, VALID, UNIQUE words saved (the target counter)
        "invalid_count": 0,           # rejected by validation or malformed
        "duplicate_count": 0,
        "duplicate_breakdown": {"existing": 0, "in_job": 0, "inflection": 0},
        "surplus_count": 0,
        "remaining": requested,
        "batches": 0,
        "failed_batches": 0,
        "model": None,
        "provider": None,
        "models_used": {},
        "fallback_used": False,
        "fallback_batches": 0,
        "tokens": {"prompt": 0, "completion": 0, "total": 0},
        "word_ids": [],
        "seen_keys": [],
        "pending_ids": [],
        "pending_since": None,
        "error": None,
        "last_error": None,
        "stop_reason": None,
        "stop_detail": None,
        "worker_id": None,
        "heartbeat_ts": None,
        "resume_count": 0,
        "admin_id": admin_id,
        "created_at": iso(now),
        "started_at": None,
        "updated_at": iso(now),
        "completed_at": None,
        "log": [],
    }


def heartbeat_of(job: Dict[str, Any]) -> float:
    for k in ("heartbeat_ts", "updated_at", "started_at", "created_at"):
        t = _parse_ts(job.get(k))
        if t is not None:
            return t
    return 0.0


def try_claim(job: Optional[Dict[str, Any]], worker_id: str, now: float,
              stale_after_s: float) -> Optional[Dict[str, Any]]:
    """Atomic claim (run inside the store's read-modify-write). Only a QUEUED job, or a
    RUNNING job whose worker stopped heart-beating, can be claimed; a live claim by
    another worker is never taken over."""
    if not job:
        return None
    st = job.get("status")
    if st == QUEUED or (st == RUNNING and job.get("worker_id") != worker_id
                        and now - heartbeat_of(job) > stale_after_s):
        if st == RUNNING:
            _log(job, "previous worker stopped responding; run taken over", 50)
        job["status"] = RUNNING
        job["worker_id"] = worker_id
        job["heartbeat_ts"] = now
        job["started_at"] = job.get("started_at") or iso(now)
        job["updated_at"] = iso(now)
        return job
    return None


def final_status(job: Dict[str, Any]) -> str:
    valid = int(job.get("valid_count") or 0)
    if valid >= int(job.get("requested_count") or 0):
        return COMPLETED
    return PARTIAL if valid > 0 else FAILED


def stale_recovery_patch(job: Dict[str, Any], now: float, stale_after_s: float,
                         active_ids: Set[str]) -> bool:
    """Mark an orphaned QUEUED/RUNNING job (its process died) as interrupted, in place.
    Returns True when the job changed. A COMPLETED job is never touched."""
    if job.get("status") not in ACTIVE_STATUSES or job.get("id") in active_ids:
        return False
    if now - heartbeat_of(job) <= stale_after_s:
        return False
    job["status"] = final_status(job)
    if job["status"] == COMPLETED:          # every word was saved before the crash
        job["stop_reason"], job["stop_detail"] = R_TARGET, "All requested words were saved."
    else:
        job["stop_reason"] = R_INTERRUPTED
        job["stop_detail"] = ("The server stopped while this job was running. Words saved "
                              "so far are kept in REVIEW; resume to generate the rest.")
    job["worker_id"] = None
    job["completed_at"] = iso(now)
    job["updated_at"] = iso(now)
    _log(job, "marked interrupted (no heartbeat)", 50)
    return True


def prepare_resume(job: Dict[str, Any], now: float, max_resumes: int) -> Optional[str]:
    """Reset a PARTIAL/FAILED job to QUEUED in place. Returns an error string if not allowed."""
    if job.get("status") not in RESUMABLE_STATUSES:
        return f"only PARTIAL or FAILED jobs can be resumed (status is {job.get('status')})"
    if int(job.get("valid_count") or 0) >= int(job.get("requested_count") or 0):
        return "the job already has every requested word"
    if int(job.get("resume_count") or 0) >= max_resumes:
        return f"this job was already resumed {max_resumes} times; start a new job"
    job.setdefault("seen_keys", [])
    job.setdefault("pending_ids", [])
    job["status"] = QUEUED
    job["resume_count"] = int(job.get("resume_count") or 0) + 1
    job["stop_reason"] = job["stop_detail"] = None
    job["completed_at"] = None
    job["worker_id"] = None
    job["heartbeat_ts"] = now
    job["updated_at"] = iso(now)
    _log(job, f"resumed (#{job['resume_count']}) for the remaining "
              f"{int(job['requested_count']) - int(job.get('valid_count') or 0)} words", 50)
    return None


def _log(job: Dict[str, Any], line: str, cap: int) -> None:
    log = list(job.get("log") or [])
    log.append(line)
    job["log"] = log[-cap:]


def job_view(job: Dict[str, Any]) -> Dict[str, Any]:
    """API shape: the stored record plus derived progress; drops internal bookkeeping."""
    out = {k: v for k, v in job.items() if k not in ("seen_keys", "worker_id", "heartbeat_ts")}
    requested = int(job.get("requested_count") or 0)
    done = min(int(job.get("valid_count") or 0), requested)
    pct = int(100 * done / requested) if requested else 0
    if job.get("status") != COMPLETED:
        pct = min(pct, 99)              # never show 100% for a job that did not complete
    out["remaining"] = max(0, requested - done)
    out["progress"] = {"done": done, "total": requested, "percent": pct,
                       "label": f"{done} / {requested} unique words generated"}
    out["seen_count"] = len(job.get("seen_keys") or [])
    out["resumable"] = (job.get("status") in RESUMABLE_STATUSES and done < requested)
    out.setdefault("stop_reason", None)
    out.setdefault("last_error", job.get("error"))
    return out


def next_batch_size(remaining: int, valid: int, generated: int, cfg: GenerationConfig) -> int:
    """Ask for enough candidates to cover `remaining` at the observed new-word yield
    (smoothed with a prior), within [min_batch_size, max_batch_size]."""
    y = (valid + cfg.prior_yield * cfg.prior_weight) / (generated + cfg.prior_weight)
    y = max(cfg.min_yield, min(1.0, y))
    n = math.ceil(remaining / y)
    return max(cfg.min_batch_size, min(cfg.max_batch_size, n))


def backoff_s(kind: str, n: int, cfg: GenerationConfig) -> float:
    if kind == "rate_limited":
        return min(cfg.rate_limit_backoff_max_s, cfg.rate_limit_backoff_s * (2 ** (n - 1)))
    return min(cfg.retry_backoff_max_s, cfg.retry_backoff_s * (2 ** (n - 1)))


# --------------------------------------------------------------------------- #
# Engine
# --------------------------------------------------------------------------- #
GenerateFn = Callable[[int, List[str], Dict[str, Any], Dict[str, Any]], Awaitable[Dict[str, Any]]]


class GenerationEngine:
    """Runs one job to a terminal status. `store` provides:

        async get(job_id) -> job | None
        async mutate(job_id, fn) -> job | None   # atomic read-modify-write; fn edits the
                                                 # job in place and returns it, or None to skip
    """

    def __init__(self, *, store, repo, generate_fn: GenerateFn,
                 config: Optional[GenerationConfig] = None,
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
                 clock: Callable[[], float] = time.time,
                 worker_id: Optional[str] = None,
                 ingest_fn=None):
        self.store = store
        self.repo = repo
        self.generate_fn = generate_fn
        self.cfg = config or GenerationConfig()
        self.sleep = sleep
        self.clock = clock
        self.worker_id = worker_id or ("w_" + uuid.uuid4().hex[:10])
        self.ingest_fn = ingest_fn

    # ---- store helpers -------------------------------------------------- #
    async def _write(self, job_id: str, apply: Callable[[Dict[str, Any]], None]) -> Optional[Dict[str, Any]]:
        """Guarded update: applies only while this worker holds the claim."""
        wid = self.worker_id
        now = self.clock()

        def fn(job):
            if not job or job.get("worker_id") != wid:
                return None
            apply(job)
            job["heartbeat_ts"] = now
            job["updated_at"] = iso(now)
            return job

        return await self.store.mutate(job_id, fn)

    async def _finish(self, job_id: str, reason: str, detail: str,
                      error: Optional[str] = None) -> Optional[Dict[str, Any]]:
        wid = self.worker_id
        now = self.clock()
        cap = self.cfg.log_cap

        def fn(job):
            if not job or job.get("worker_id") != wid:
                return None
            cur = job.get("status")
            if cur == CANCELLED:
                job["stop_reason"] = R_CANCELLED
                job["stop_detail"] = job.get("stop_detail") or "Cancelled by an administrator."
            elif cur == RUNNING:
                st = final_status(job)
                job["status"] = st
                if st == COMPLETED:
                    job["stop_reason"], job["stop_detail"] = R_TARGET, "All requested words were saved."
                else:
                    job["stop_reason"], job["stop_detail"] = reason, detail
            # any other status (e.g. already terminal) is left as it is
            if error:
                job["last_error"] = error
                if job.get("status") == FAILED:
                    job["error"] = error
            job["remaining"] = max(0, int(job["requested_count"]) - int(job.get("valid_count") or 0))
            job["worker_id"] = None
            job["completed_at"] = job.get("completed_at") or iso(now)
            job["updated_at"] = iso(now)
            _log(job, f"finished: {job['status']} ({job.get('stop_reason')})", cap)
            return job

        return await self.store.mutate(job_id, fn)

    # ---- main ------------------------------------------------------------ #
    async def run(self, job_id: str) -> Optional[Dict[str, Any]]:
        now = self.clock()
        stale = self.cfg.stale_after_s
        job = await self.store.mutate(job_id, lambda j: try_claim(j, self.worker_id, now, stale))
        if not job or job.get("worker_id") != self.worker_id:
            return None                      # not claimable: cancelled, finished or owned by a live worker
        try:
            return await self._run_claimed(job_id, job)
        except Exception as e:  # noqa: BLE001 - last resort: never leave a job RUNNING
            return await self._finish(job_id, R_INTERNAL, "Unexpected error in the generation worker.",
                                      error=f"{type(e).__name__}: {e}"[:400])

    async def _adopt_pending(self, job_id: str, job: Dict[str, Any]) -> None:
        """A crash between saving words and recording them leaves `pending_ids`. Words
        that exist now, are AI_GENERATED and were created after the batch began were
        written by this job: count them instead of calling them duplicates."""
        pending = [p for p in (job.get("pending_ids") or []) if p not in set(job.get("word_ids") or [])]
        if not pending:
            if job.get("pending_ids"):
                await self._write(job_id, lambda j: j.update({"pending_ids": []}))
            return
        since = _parse_ts(job.get("pending_since")) or 0.0
        rows = await self.repo.find_words_by_ids(pending)
        adopt = []
        for r in rows or []:
            created = _parse_ts(r.get("created_at"))
            if r.get("provenance") == PROVENANCE and (created is None or created >= since - 60):
                adopt.append(r["id"])

        def apply(j):
            room = max(0, int(j["requested_count"]) - int(j.get("valid_count") or 0))
            got = adopt[:room]
            j["word_ids"] = list(j.get("word_ids") or []) + got
            j["valid_count"] = int(j.get("valid_count") or 0) + len(got)
            j["remaining"] = max(0, int(j["requested_count"]) - j["valid_count"])
            j["pending_ids"] = []
            j["pending_since"] = None
            if got:
                _log(j, f"recovered {len(got)} word(s) saved before the interruption", self.cfg.log_cap)

        await self._write(job_id, apply)

    async def _run_claimed(self, job_id: str, job: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        cfg = self.cfg
        params = dict(job.get("params") or {})
        requested = int(job["requested_count"])

        try:
            await self._adopt_pending(job_id, job)
            index = await WordIndex.load(self.repo)
            from content_ingest import context_from_words
            context = await context_from_words(self.repo, index.rows)
        except Exception as e:  # noqa: BLE001
            return await self._finish(job_id, R_DATABASE, "Could not read the word bank to check for duplicates.",
                                      error=f"{type(e).__name__}: {e}"[:400])
        job = await self.store.get(job_id) or job
        persister = BatchPersister(self.repo, index, context, ingest_fn=self.ingest_fn)
        seen = SeenKeys(job.get("seen_keys") or [])

        started = self.clock()
        remaining0 = max(0, requested - int(job.get("valid_count") or 0))
        budget = max(cfg.min_candidate_budget, math.ceil(remaining0 * cfg.candidate_factor))
        run_candidates = run_batches = consecutive_failures = zero_yield = 0
        last_error: Optional[str] = None
        letter_start = random.Random(job_id).randrange(len(LETTER_GROUPS))
        letter_zero: Dict[str, int] = {}     # consecutive no-new-word batches per letter group
        focus_round = 0

        while True:
            cur = await self.store.get(job_id)
            if not cur or cur.get("worker_id") != self.worker_id:
                return cur                       # claim lost (another worker / recovery): stop quietly
            if cur.get("status") == CANCELLED:
                return await self._finish(job_id, R_CANCELLED, "Cancelled by an administrator.")
            valid = int(cur.get("valid_count") or 0)
            remaining = requested - valid
            if remaining <= 0:
                return await self._finish(job_id, R_TARGET, "All requested words were saved.")
            if self.clock() - started > cfg.max_runtime_s:
                return await self._finish(job_id, R_TIME_LIMIT,
                                          f"Stopped after the {int(cfg.max_runtime_s)} s run time limit "
                                          f"with {remaining} words still to generate. Resume to continue.")
            if run_batches >= cfg.max_batches_per_run:
                return await self._finish(job_id, R_BATCH_LIMIT,
                                          f"Stopped after {run_batches} model calls (limit per run).")
            if run_candidates >= budget:
                return await self._finish(job_id, R_BUDGET,
                                          f"Stopped after {run_candidates} candidate words "
                                          f"({cfg.candidate_factor:g}x the {remaining0} needed) without reaching "
                                          f"the target; most candidates were duplicates or rejected.")

            size = next_batch_size(remaining, valid, int(cur.get("generated_count") or 0), cfg)
            size = max(1, min(size, budget - run_candidates))
            batch_no = int(cur.get("batches") or 0) + int(cur.get("failed_batches") or 0) + 1
            rng = random.Random(f"{job_id}:{batch_no}")
            letters: Optional[str] = None
            focus = needs_letter_focus(index, params, cfg)
            if focus:
                live = [g for g in LETTER_GROUPS if letter_zero.get(g, 0) < 2]
                if not live:
                    return await self._finish(job_id, R_SATURATED,
                                              "Every initial-letter group was tried twice without a new word: "
                                              "the model has no more new words for these settings. Try a broader "
                                              "topic, level or part of speech.")
                letters = live[(letter_start + focus_round) % len(live)]
                focus_round += 1
            call_params = dict(params, initial_letters=letters) if letters else params
            avoid = build_exclusions(seen.newest_first(), index, params, cfg, rng, letters=letters)

            await self._write(job_id, lambda j: None)     # heartbeat before a long model call
            try:
                gen = await self.generate_fn(size, avoid, call_params, cur)
            except Exception as e:  # noqa: BLE001
                kind, code = classify_error(e)
                last_error = error_text(e)
                run_batches += 1
                consecutive_failures += 1
                n_fail = consecutive_failures

                def apply_fail(j, code=code, last_error=last_error):
                    j["failed_batches"] = int(j.get("failed_batches") or 0) + 1
                    j["last_error"] = last_error
                    _log(j, f"batch {batch_no}: generation failed ({code})", cfg.log_cap)

                if await self._write(job_id, apply_fail) is None:
                    return await self.store.get(job_id)
                if kind == "fatal":
                    reason = R_INTERNAL if code == R_INTERNAL else R_PROVIDER_CONFIG
                    detail = ("The AI provider rejected the request or is not configured "
                              f"({code}); retrying would not help." if reason == R_PROVIDER_CONFIG
                              else "Unexpected error while generating words.")
                    return await self._finish(job_id, reason, detail, error=last_error)
                if n_fail >= cfg.max_consecutive_failures:
                    return await self._finish(job_id, R_PROVIDER,
                                              f"{n_fail} consecutive generation attempts failed, each after "
                                              f"trying every model in the route (last error: {code}).",
                                              error=last_error)
                await self.sleep(backoff_s(kind, n_fail, cfg))
                continue

            consecutive_failures = 0
            run_batches += 1
            entries = list(gen.get("entries") or [])
            raw_count = int(gen.get("raw_count", len(entries)) or 0)
            malformed = max(0, raw_count - len(entries))
            run_candidates += max(raw_count, len(entries))

            pending_since = self.clock()

            async def on_pending(ids, pending_since=pending_since):
                await self._write(job_id, lambda j: j.update({"pending_ids": ids, "pending_since": iso(pending_since)}))

            db_error: Optional[PersistenceError] = None
            try:
                out = await persister.persist(entries, remaining, seen, on_pending=on_pending)
            except PersistenceError as pe:
                db_error = pe
                out = pe.partial

            usage = gen.get("usage") or {}
            model_key = gen.get("model_key")
            fb = bool(gen.get("fallback_used"))
            seen_list = seen.newest_first(cfg.seen_keys_cap)[::-1]
            line = (f"batch {batch_no}: asked {size}, got {raw_count} -> +{len(out.created)} new, "
                    f"{out.duplicates} dup ({out.dup_existing} existing, {out.dup_job} in job, "
                    f"{out.dup_inflection} inflection), {out.rejected + malformed} rejected"
                    + (f", {out.surplus} unused" if out.surplus else "")
                    + (f", letters {'/'.join(letters)}" if letters else "")
                    + (f" [{model_key}{' fallback' if fb else ''}]" if model_key else ""))

            def apply_batch(j, out=out, malformed=malformed, raw_count=raw_count, line=line,
                            usage=usage, model_key=model_key, fb=fb, seen_list=seen_list, db_error=db_error):
                created_ids = [c["id"] for c in out.created]
                j["batches"] = int(j.get("batches") or 0) + 1
                j["generated_count"] = int(j.get("generated_count") or 0) + max(raw_count, len(entries))
                j["valid_count"] = int(j.get("valid_count") or 0) + len(created_ids)
                j["duplicate_count"] = int(j.get("duplicate_count") or 0) + out.duplicates
                b = dict(j.get("duplicate_breakdown") or {"existing": 0, "in_job": 0, "inflection": 0})
                b["existing"] = int(b.get("existing", 0)) + out.dup_existing
                b["in_job"] = int(b.get("in_job", 0)) + out.dup_job
                b["inflection"] = int(b.get("inflection", 0)) + out.dup_inflection
                j["duplicate_breakdown"] = b
                j["invalid_count"] = int(j.get("invalid_count") or 0) + out.rejected + malformed
                j["surplus_count"] = int(j.get("surplus_count") or 0) + out.surplus
                j["word_ids"] = list(j.get("word_ids") or []) + created_ids
                j["remaining"] = max(0, int(j["requested_count"]) - j["valid_count"])
                j["seen_keys"] = seen_list
                if db_error is None:
                    j["pending_ids"], j["pending_since"] = [], None
                else:   # keep the ids that may or may not have been written; resume adopts them
                    j["pending_ids"] = [p for p in (j.get("pending_ids") or []) if p not in set(created_ids)]
                if model_key:
                    j["model"] = model_key
                    mu = dict(j.get("models_used") or {})
                    mu[model_key] = int(mu.get(model_key, 0)) + 1
                    j["models_used"] = mu
                j["provider"] = gen.get("provider") or j.get("provider")
                if fb:
                    j["fallback_used"] = True
                    j["fallback_batches"] = int(j.get("fallback_batches") or 0) + 1
                t = dict(j.get("tokens") or {"prompt": 0, "completion": 0, "total": 0})
                t["prompt"] = int(t.get("prompt", 0)) + int(usage.get("prompt_tokens") or 0)
                t["completion"] = int(t.get("completion", 0)) + int(usage.get("completion_tokens") or 0)
                t["total"] = int(t.get("total", 0)) + int(usage.get("total_tokens") or 0)
                j["tokens"] = t
                _log(j, line, cfg.log_cap)

            written = await self._write(job_id, apply_batch)
            if written is None:
                return await self.store.get(job_id)
            if db_error is not None:
                return await self._finish(job_id, R_DATABASE,
                                          "The database failed while saving words; words already saved are "
                                          "kept in REVIEW. Resume once the database is healthy.",
                                          error=str(db_error)[:400])
            zero_yield = 0 if out.created else zero_yield + 1
            if letters:
                letter_zero[letters] = 0 if out.created else letter_zero.get(letters, 0) + 1
            # With letter focus a dry group is skipped (above) and the job saturates when
            # all groups are dry; the consecutive limit then only guards the loop.
            zero_limit = cfg.max_zero_yield_batches if not focus else max(
                cfg.max_zero_yield_batches, 2 * len(LETTER_GROUPS))
            if zero_yield >= zero_limit and int(written.get("valid_count") or 0) < requested:
                return await self._finish(job_id, R_SATURATED,
                                          f"{zero_yield} consecutive batches produced no new words: the model keeps "
                                          "proposing words that already exist for these settings. Try a broader "
                                          "topic, level or part of speech.")
