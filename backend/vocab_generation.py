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
import re
import time
import uuid
import weakref
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Set, Tuple

from vocab_schema import accent_folded_key, canonical_id, normalize_headword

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
R_TOKEN_BUDGET = "token_budget_exhausted"
R_COST_BUDGET = "cost_budget_exhausted"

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
    # Progress-aware continuation (docs/ai/VOCABULARY_GENERATION_REGRESSION.md). The budget above is a soft
    # checkpoint, not a ceiling: when it is spent the run continues while the last `continue_window_batches`
    # successful batches still yielded at least `min_continue_yield` new words per candidate, up to the hard
    # ceiling of remaining x `max_candidate_factor` (and never above `max_candidates_per_run`). Batches, run
    # time, tokens and cost stay bounded by their own limits below.
    max_candidate_factor: float = 25.0
    max_candidates_per_run: int = 4000
    continue_window_batches: int = 5
    min_continue_yield: float = 0.05
    max_batches_per_run: int = 150
    max_runtime_s: float = 3600.0
    # Rate-limit-aware routing (off by default; docs/ai/PR13_FINAL_RELEASE_READINESS.md). When > 0, a model that
    # answered HTTP 429 in this run is skipped for max(Retry-After, base x 2^(n-1)) seconds (n = its consecutive
    # 429s, capped at rate_limit_cooldown_max_s), then tried again. It never removes the last model of the route.
    rate_limit_cooldown_s: float = 0.0
    rate_limit_cooldown_max_s: float = 900.0
    max_consecutive_failures: int = 4   # each failure = the whole model chain failed
    max_zero_yield_batches: int = 4
    retry_backoff_s: float = 2.0
    retry_backoff_max_s: float = 30.0
    rate_limit_backoff_s: float = 10.0
    rate_limit_backoff_max_s: float = 60.0
    exclusion_cap: int = 200            # headwords sent as "do not repeat"
    exclusion_job_share: float = 0.5    # up to this share comes from this job's own words
    exclusion_char_budget: int = 3600
    seen_keys_cap: int = 5000           # in-job dedupe memory persisted with the job
    # Worker lease: every write renews it to now + stale_after_s. Another worker (this or
    # another instance) may take a RUNNING job over only after its lease expired. It must
    # exceed the longest single step (a model call through the whole route, ~5 min).
    stale_after_s: float = 900.0
    max_resumes: int = 5
    max_auto_recoveries: int = 3        # automatic takeovers of an interrupted job before it needs an admin
    log_cap: int = 50
    # waits (backoff / provider Retry-After) are slept in slices, renewing the lease and
    # checking for cancellation between slices
    wait_poll_s: float = 5.0
    max_retry_after_s: float = 300.0    # a longer Retry-After is capped (the job never sleeps unbounded)
    stop_check_interval_s: float = 2.0  # cancellation checks between word saves
    # Budgets (whole job, across resumes). Tokens include failed calls; when a provider
    # reports no usage the gateway's estimate is used. 0 disables a limit.
    max_tokens_per_job: int = 2_000_000
    cost_per_1k_tokens: float = 0.0     # set to the price of the plan in use; 0 = unknown
    max_cost_per_job: float = 0.0
    est_prompt_tokens: int = 1200       # projection of the next call, for the budget check
    est_tokens_per_word: int = 160

    @classmethod
    def from_env(cls) -> "GenerationConfig":
        c = cls()
        c.max_batch_size = max(1, _env_int("VOCAB_GEN_MAX_BATCH", c.max_batch_size))
        c.min_batch_size = max(1, min(c.max_batch_size, _env_int("VOCAB_GEN_MIN_BATCH", c.min_batch_size)))
        c.candidate_factor = max(1.0, _env_float("VOCAB_GEN_CANDIDATE_FACTOR", c.candidate_factor))
        c.max_batches_per_run = max(1, _env_int("VOCAB_GEN_MAX_BATCHES", c.max_batches_per_run))
        c.max_candidate_factor = max(c.candidate_factor,
                                     _env_float("VOCAB_GEN_MAX_CANDIDATE_FACTOR", c.max_candidate_factor))
        c.max_candidates_per_run = max(1, _env_int("VOCAB_GEN_MAX_CANDIDATES", c.max_candidates_per_run))
        c.continue_window_batches = max(1, _env_int("VOCAB_GEN_CONTINUE_WINDOW", c.continue_window_batches))
        c.min_continue_yield = min(1.0, max(0.0, _env_float("VOCAB_GEN_MIN_CONTINUE_YIELD", c.min_continue_yield)))
        c.max_runtime_s = max(60.0, _env_float("VOCAB_GEN_MAX_RUNTIME_S", c.max_runtime_s))
        c.rate_limit_cooldown_s = max(0.0, _env_float("VOCAB_GEN_RATE_LIMIT_COOLDOWN_S", c.rate_limit_cooldown_s))
        c.rate_limit_cooldown_max_s = max(c.rate_limit_cooldown_s,
                                          _env_float("VOCAB_GEN_RATE_LIMIT_COOLDOWN_MAX_S", c.rate_limit_cooldown_max_s))
        c.max_consecutive_failures = max(1, _env_int("VOCAB_GEN_MAX_FAILURES", c.max_consecutive_failures))
        c.max_zero_yield_batches = max(1, _env_int("VOCAB_GEN_MAX_ZERO_YIELD", c.max_zero_yield_batches))
        c.exclusion_cap = max(0, _env_int("VOCAB_GEN_EXCLUSION_CAP", c.exclusion_cap))
        c.stale_after_s = max(120.0, _env_float("VOCAB_GEN_LEASE_S", c.stale_after_s))
        c.max_auto_recoveries = max(0, _env_int("VOCAB_GEN_MAX_AUTO_RECOVERIES", c.max_auto_recoveries))
        c.max_retry_after_s = max(1.0, _env_float("VOCAB_GEN_MAX_RETRY_AFTER_S", c.max_retry_after_s))
        c.max_tokens_per_job = max(0, _env_int("VOCAB_GEN_MAX_TOKENS", c.max_tokens_per_job))
        c.cost_per_1k_tokens = max(0.0, _env_float("VOCAB_GEN_COST_PER_1K_TOKENS", c.cost_per_1k_tokens))
        c.max_cost_per_job = max(0.0, _env_float("VOCAB_GEN_MAX_COST", c.max_cost_per_job))
        return c


# --------------------------------------------------------------------------- #
# Provider error classification (duck-typed on ai.errors' `code` attribute so this
# module does not import the ai package)
# --------------------------------------------------------------------------- #
_TRANSIENT_CODES = {"timeout", "provider_server_error", "connection_error",
                    "malformed_output", "model_unavailable", "model_degraded"}
# A model that answers one of these will answer the same for every batch of this run: skip it for the rest of
# the run (never retried, never a fallback again). Other models are unaffected; a resumed run starts clean, so
# a temporary provider problem never poisons the job.
_EXCLUDE_FOR_RUN = {"bad_request", "model_degraded"}
# token_budget_exhausted: the task's daily token budget (ai/budget.py) is spent. Retrying cannot help
# before the budget resets, so the job stops with its progress saved instead of retrying.
_FATAL_CODES = {"configuration_error", "auth_error", "bad_request", "token_budget_exhausted"}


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
        if reasons[0] == "bad_request":
            # the primary model rejected the request itself: every model would get the same request
            return "fatal", "bad_request"
        # A FALLBACK's bad_request after the primary failed for another reason (2026-12 job: Super VL failed,
        # then Bolt answered 400 and the whole job stopped as provider_configuration) says something about that
        # model, not about the request: the engine skips that model for the run and retries.
        if "rate_limited" in reasons:
            return "rate_limited", "all_models_failed"
        return "transient", "all_models_failed"
    return "transient", str(code)


def error_text(e: BaseException) -> str:
    msg = getattr(e, "message", None) or str(e) or type(e).__name__
    code = getattr(e, "code", None)
    detail = getattr(e, "detail", None)
    reasons = []
    for a in (getattr(e, "attempts", None) or []):
        if isinstance(a, dict):
            st = a.get("http_status")
            r = f"{a.get('model')}:{a.get('reason')}"
            if st is not None:
                r += f"({st})"
            reasons.append(r)
    out = f"{code}: {msg}" if code else f"{type(e).__name__}: {msg}"
    if detail and str(detail) not in out:
        out += f" ({str(detail)[:120]})"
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
        self._folded: Dict[str, List[str]] = {}      # accent-folded key -> keys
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
        self._folded.setdefault(accent_folded_key(key), []).append(key)
        self.rows.append(row if row is not None else {"id": wid, "headword": key})
        for g in ((rec["cefr"], rec["pos"]), (rec["cefr"], ""), ("", rec["pos"]), ("", "")):
            self._groups.setdefault(g, []).append(key)

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        return self.by_key.get(key)

    def variant_of(self, key: str, pos: Any) -> Optional[str]:
        """An existing key that differs only by accents ('cafe' vs 'café') AND has the same
        known part of speech. Accents can separate real words ('resume' verb vs 'résumé'
        noun), so without a part-of-speech match this is never treated as a duplicate."""
        p = norm_pos(pos)
        if not p:
            return None
        for other in self._folded.get(accent_folded_key(key), []):
            if other != key and self.by_key[other]["pos"] == p:
                return other
        return None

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
_ALPHABET = "abcdefghijklmnopqrstuvwxyz"


def _starts(k: str, prefixes: Tuple[str, ...]) -> bool:
    return any(k.startswith(p) for p in prefixes)


def _split(prefix: str, keys: List[str], limit: int, depth: int) -> List[Tuple[str, ...]]:
    """Groups of consecutive child prefixes of `prefix` whose bank slices each fit in `limit`."""
    if len(keys) <= limit or depth >= 3:
        return [(prefix,)]
    children: Dict[str, List[str]] = {}
    rest: List[str] = []                            # the prefix itself ("co") or a non a-z next character
    for k in keys:
        nxt = k[len(prefix):len(prefix) + 1]
        (children.setdefault(prefix + nxt, []) if nxt in _ALPHABET and nxt else rest).append(k)
    out: List[Tuple[str, ...]] = []
    cur: List[str] = []
    n = 0
    for ch in _ALPHABET:
        p = prefix + ch
        ks = children.get(p, [])
        if len(ks) > limit:
            if cur:
                out.append(tuple(cur))
                cur, n = [], 0
            out.extend(_split(p, ks, limit, depth + 1))
            continue
        if cur and n + len(ks) > limit:
            out.append(tuple(cur))
            cur, n = [], 0
        cur.append(p)
        n += len(ks)
    if cur:
        out.append(tuple(cur))
    return out


def focus_groups(keys: Iterable[str], limit: int) -> List[Tuple[str, ...]]:
    """Initial-letter focus groups for a large relevant bank slice. Each group is a tuple of prefixes. A letter
    group (LETTER_GROUPS) is kept as it is when its bank slice fits in `limit` words; otherwise it is split into
    single letters, then two- and three-letter prefixes, so the "do not repeat" list sent with a batch can hold
    EVERY bank word the batch could duplicate. Deterministic. With a small bank this is exactly LETTER_GROUPS
    (one tuple of single letters per group)."""
    keys = [k for k in keys if k]
    out: List[Tuple[str, ...]] = []
    for g in LETTER_GROUPS:
        inside = [k for k in keys if k[:1] in g]
        if len(inside) <= limit:
            out.append(tuple(g))
            continue
        for ch in g:
            out.extend(_split(ch, [k for k in inside if k[:1] == ch], limit, 1))
    return out


def group_label(prefixes: Tuple[str, ...]) -> str:
    return "/".join(prefixes)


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
                     cfg: GenerationConfig, rng: random.Random, letters: Optional[str] = None,
                     prefixes: Optional[Tuple[str, ...]] = None) -> List[str]:
    """Bounded "do not repeat" list: this job's own proposals first (the model repeats
    itself most), then a rotating sample of bank words at the same level and part of
    speech, then the same level. Never the whole bank. With `letters` / `prefixes`, only
    words that start with one of them are considered (the batch is asked for those); the
    focus groups (focus_groups) are sized so that this slice of the bank fits completely,
    and it is placed before this job's words outside the focus."""
    cap = cfg.exclusion_cap
    out: List[str] = []
    seen: Set[str] = set()
    chars = 0
    if letters and not prefixes:
        prefixes = tuple(letters)
    outside: List[str] = []
    if prefixes:
        # this job's words in the focus first; its other recent words go last: the model's favourite
        # words leak through a letter constraint, but bank words in the focus matter more
        inside = [k for k in job_keys_newest_first if _starts(k, prefixes)]
        outside = [k for k in job_keys_newest_first if not _starts(k, prefixes)]
        job_keys_newest_first = inside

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
        pool = [k for k in tier if k not in seen and (not prefixes or _starts(k, prefixes))]
        pick = pool if len(pool) <= room else rng.sample(pool, room)
        for k in pick:
            if not take(k):
                return out
    for k in outside:
        if not take(k):
            break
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
    dup_variant: int = 0      # same word without/with accents and the same part of speech (cafe / café)
    rejected: int = 0
    surplus: int = 0          # valid-looking, not saved: the target was already met
    stopped: bool = False     # the save loop stopped early (cancelled / claim lost)
    reject_codes: Dict[str, int] = field(default_factory=dict)

    @property
    def duplicates(self) -> int:
        return self.dup_existing + self.dup_job + self.dup_inflection + self.dup_variant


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
                      on_pending: Optional[Callable[[List[str]], Awaitable[None]]] = None,
                      should_stop: Optional[Callable[[], Awaitable[bool]]] = None) -> BatchOutcome:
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
            if self.index.variant_of(key, e.get("part_of_speech")):
                res.dup_variant += 1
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
                if should_stop is not None and await should_stop():
                    res.stopped = True       # cancelled (or claim lost) during the save
                    break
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
            if res.stopped:
                for _e, key, _c in todo[attempted:]:
                    seen.discard(key)        # never saved: still a candidate if the job resumes
            else:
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

    def discard(self, k: str) -> None:
        self._d.pop(k, None)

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


_TS_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2})(:\d{2})?(\.\d+)?)?\s*(Z|z|[+-]\d{2}(?::?\d{2})?)?$")


def _parse_ts(v: Any) -> Optional[float]:
    """Epoch seconds from a number, datetime or timestamp string, in every form PostgreSQL /
    PostgREST / Python emit: '2026-12-06T14:03:59.123456+00:00', '2026-12-06 14:03:59.1234567+00',
    '...Z', '+0530', no offset (UTC), date only. None when unparseable."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, datetime):
        return v.timestamp() if v.tzinfo else v.replace(tzinfo=timezone.utc).timestamp()
    if not isinstance(v, str) or not v.strip():
        return None
    m = _TS_RE.match(v.strip())
    if not m:
        return None
    date, hm, sec, frac, off = m.groups()
    text = f"{date}T{hm or '00:00'}{sec or ':00'}"
    if frac:
        text += (frac + "000000")[:7]                  # '.' + exactly 6 digits
    if not off or off in ("Z", "z"):
        off = "+00:00"
    elif len(off) == 3:
        off += ":00"
    elif ":" not in off:
        off = off[:3] + ":" + off[3:]
    try:
        return datetime.fromisoformat(text + off).timestamp()
    except ValueError:
        return None


def new_job_record(job_id: str, params: Dict[str, Any], admin_id: str, now: float,
                   signature: Optional[str] = None, idempotency_key: Optional[str] = None) -> Dict[str, Any]:
    requested = int(params.get("count", 10))
    return {
        "id": job_id,
        "task": "vocabulary_generation",
        "status": QUEUED,
        "params": params,
        "settings_signature": signature,
        "idempotency_key": idempotency_key,
        "requested_count": requested,
        "generated_count": 0,         # candidates returned by the model
        "valid_count": 0,             # NEW, VALID, UNIQUE words saved (the target counter)
        "invalid_count": 0,           # rejected by validation or malformed
        "duplicate_count": 0,
        "duplicate_breakdown": {"existing": 0, "in_job": 0, "inflection": 0, "variant": 0},
        "surplus_count": 0,
        "remaining": requested,
        "batches": 0,
        "failed_batches": 0,
        "retry_count": 0,             # waits on rate limits / failures (job level + same-model retries)
        "retry_waits_s": [],          # the last waits, seconds
        "model": None,
        "provider": None,
        "models_used": {},            # successful batches per model
        "model_calls": {},            # every call per model: {calls, failures, tokens}
        "fallback_used": False,
        "fallback_batches": 0,
        "tokens": {"prompt": 0, "completion": 0, "total": 0, "failed_calls_total": 0,
                   "estimated_total": 0},
        "estimated_cost": None,
        "budgets": {"tokens": None, "cost": None},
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
        "lease_expires_ts": None,
        "claim_count": 0,
        "recoveries": 0,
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


def lease_expiry(job: Dict[str, Any], stale_after_s: float) -> float:
    """When the current worker's lease ends (records from before leases: last heartbeat
    + stale_after_s)."""
    t = _parse_ts(job.get("lease_expires_ts"))
    return t if t is not None else heartbeat_of(job) + stale_after_s


def lease_expired(job: Dict[str, Any], now: float, stale_after_s: float) -> bool:
    return now > lease_expiry(job, stale_after_s)


def try_claim(job: Optional[Dict[str, Any]], worker_id: str, now: float,
              stale_after_s: float) -> Optional[Dict[str, Any]]:
    """Atomic claim (runs inside the store's compare-and-swap). Only a QUEUED job, or a
    RUNNING job whose lease expired, can be claimed; a live lease held by another worker
    (in this or any other instance) is never taken over."""
    if not job:
        return None
    st = job.get("status")
    takeover = (st == RUNNING and job.get("worker_id") != worker_id
                and lease_expired(job, now, stale_after_s))
    if st == QUEUED or takeover:
        if takeover:
            job["recoveries"] = int(job.get("recoveries") or 0) + 1
            _log(job, "previous worker's lease expired (restart or crash); run taken over", 50)
        job["status"] = RUNNING
        job["worker_id"] = worker_id
        job["claim_count"] = int(job.get("claim_count") or 0) + 1
        job["heartbeat_ts"] = now
        job["lease_expires_ts"] = now + stale_after_s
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
    """Mark an orphaned QUEUED/RUNNING job (no live worker, lease expired) as interrupted,
    in place, so an admin can resume it. Returns True when the job changed. A COMPLETED
    or CANCELLED job is never touched."""
    if job.get("status") not in ACTIVE_STATUSES or job.get("id") in active_ids:
        return False
    if not lease_expired(job, now, stale_after_s):
        return False
    job["status"] = final_status(job)
    if job["status"] == COMPLETED:          # every word was saved before the crash
        job["stop_reason"], job["stop_detail"] = R_TARGET, "All requested words were saved."
    else:
        job["stop_reason"] = R_INTERRUPTED
        job["stop_detail"] = ("The server stopped while this job was running. Words saved "
                              "so far are kept in REVIEW; resume to generate the rest.")
    job["worker_id"] = None
    job["lease_expires_ts"] = None
    job["completed_at"] = iso(now)
    job["updated_at"] = iso(now)
    _log(job, "marked interrupted (lease expired, no live worker)", 50)
    return True


def prepare_resume(job: Dict[str, Any], now: float, max_resumes: int,
                   budgets: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Reset a PARTIAL/FAILED job to QUEUED in place. Returns an error string if not allowed.
    `budgets` ({tokens, cost}) may raise the job's budgets for the resumed run."""
    if job.get("status") not in RESUMABLE_STATUSES:
        return f"only PARTIAL or FAILED jobs can be resumed (status is {job.get('status')})"
    if int(job.get("valid_count") or 0) >= int(job.get("requested_count") or 0):
        return "the job already has every requested word"
    if int(job.get("resume_count") or 0) >= max_resumes:
        return f"this job was already resumed {max_resumes} times; start a new job"
    job.setdefault("seen_keys", [])
    job.setdefault("pending_ids", [])
    if budgets:
        b = dict(job.get("budgets") or {})
        for k in ("tokens", "cost"):
            if budgets.get(k) is not None:
                b[k] = budgets[k]
        job["budgets"] = b
    job["status"] = QUEUED
    job["resume_count"] = int(job.get("resume_count") or 0) + 1
    job["stop_reason"] = job["stop_detail"] = None
    job["excluded_models"] = {}        # a resumed run tries every model of the route again
    job["completed_at"] = None
    job["worker_id"] = None
    job["lease_expires_ts"] = None
    job["recoveries"] = 0
    job["heartbeat_ts"] = now
    job["updated_at"] = iso(now)
    _log(job, f"resumed (#{job['resume_count']}) for the remaining "
              f"{int(job['requested_count']) - int(job.get('valid_count') or 0)} words", 50)
    return None


def _log(job: Dict[str, Any], line: str, cap: int) -> None:
    log = list(job.get("log") or [])
    log.append(line)
    job["log"] = log[-cap:]


_VIEW_HIDDEN = ("seen_keys", "worker_id", "heartbeat_ts", "_version", "idempotency_key")


def job_view(job: Dict[str, Any], now: Optional[float] = None, stale_after_s: float = 900.0) -> Dict[str, Any]:
    """API shape: the stored record plus derived progress; drops internal bookkeeping."""
    out = {k: v for k, v in job.items() if k not in _VIEW_HIDDEN}
    requested = int(job.get("requested_count") or 0)
    done = min(int(job.get("valid_count") or 0), requested)
    pct = int(100 * done / requested) if requested else 0
    if job.get("status") != COMPLETED:
        pct = min(pct, 99)              # never show 100% for a job that did not complete
    out["remaining"] = max(0, requested - done)
    out["progress"] = {"done": done, "total": requested, "percent": pct,
                       "label": f"{done} / {requested} unique words generated"}
    out["seen_count"] = len(job.get("seen_keys") or []) if "seen_keys" in job else int(job.get("seen_count") or 0)
    out["resumable"] = (job.get("status") in RESUMABLE_STATUSES and done < requested)
    out["has_worker"] = bool(job.get("worker_id"))
    if job.get("status") in ACTIVE_STATUSES and now is not None:
        out["lease_expired"] = lease_expired(job, now, stale_after_s)
    out.setdefault("stop_reason", None)
    out.setdefault("excluded_models", {})
    out.setdefault("last_error", job.get("error"))
    out.setdefault("retry_count", 0)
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


def _calls_of(src: Any) -> List[Dict[str, Any]]:
    """Model calls (each with usage) from a generate result dict or a provider exception.
    Older/simple sources without per-call data fall back to the reported usage."""
    calls = (src.get("calls") if isinstance(src, dict) else getattr(src, "calls", None)) or []
    if calls:
        return list(calls)
    if isinstance(src, dict):
        u = src.get("usage") or {}
        if any(u.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens")):
            p, c = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
            return [{"model": src.get("model_key"), "ok": True, "reason": None,
                     "usage": {"prompt": p, "completion": c, "total": int(u.get("total_tokens") or p + c),
                               "estimated": False}}]
        return []
    out = []
    for a in getattr(src, "attempts", None) or []:
        if isinstance(a, dict) and a.get("usage"):
            out.append({"model": a.get("model"), "ok": False, "reason": a.get("reason"), "usage": a["usage"]})
    return out


def _retries_of(src: Any) -> List[Dict[str, Any]]:
    r = (src.get("retries") if isinstance(src, dict) else getattr(src, "retries", None)) or []
    return list(r)


def account_calls(job: Dict[str, Any], calls: List[Dict[str, Any]], retries: List[Dict[str, Any]],
                  cfg: GenerationConfig) -> None:
    """Add every model call (failed ones too) to the job's token and per-model counters."""
    t = dict(job.get("tokens") or {})
    for k in ("prompt", "completion", "total", "failed_calls_total", "estimated_total"):
        t[k] = int(t.get(k) or 0)
    mc = {k: dict(v) for k, v in (job.get("model_calls") or {}).items()}
    for c in calls:
        u = c.get("usage") or {}
        p, comp = int(u.get("prompt") or 0), int(u.get("completion") or 0)
        tot = int(u.get("total") or (p + comp))
        t["prompt"] += p
        t["completion"] += comp
        t["total"] += tot
        if not c.get("ok"):
            t["failed_calls_total"] += tot
        if u.get("estimated"):
            t["estimated_total"] += tot
        key = c.get("model") or "unknown"
        m = mc.setdefault(key, {"calls": 0, "failures": 0, "tokens": 0})
        m["calls"] = int(m.get("calls", 0)) + 1
        m["failures"] = int(m.get("failures", 0)) + (0 if c.get("ok") else 1)
        m["tokens"] = int(m.get("tokens", 0)) + tot
    job["tokens"] = t
    job["model_calls"] = mc
    if retries:
        job["retry_count"] = int(job.get("retry_count") or 0) + len(retries)
    if cfg.cost_per_1k_tokens > 0:
        job["estimated_cost"] = round(t["total"] / 1000.0 * cfg.cost_per_1k_tokens, 6)


def job_budgets(job: Dict[str, Any], cfg: GenerationConfig) -> Tuple[int, float]:
    """(token budget, cost budget) for the job: per-job values (set at creation or on
    resume) override the configured defaults. 0 = no limit."""
    b = job.get("budgets") or {}
    params = job.get("params") or {}
    tok = b.get("tokens") or params.get("token_budget") or cfg.max_tokens_per_job
    cost = b.get("cost") or params.get("cost_budget") or cfg.max_cost_per_job
    return int(tok or 0), float(cost or 0.0)


class GenerationEngine:
    """Runs one job to a terminal status. `store` provides:

        async get(job_id) -> job | None
        async mutate(job_id, fn) -> job | None   # atomic compare-and-swap edit; fn edits the
                                                 # job in place and returns it, or None to skip
        async status(job_id) -> {status, worker_id} | None    (optional, cheap)
    """

    STORE_RETRIES = 3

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
    async def _mutate(self, job_id: str, fn):
        """store.mutate with a few retries on store errors (a network blip must not end a run;
        if the store stays down the lease expires and recovery takes over)."""
        from generation_job_store import DuplicateActive, InvariantViolation
        for n in range(self.STORE_RETRIES):
            try:
                return await self.store.mutate(job_id, fn)
            except (DuplicateActive, InvariantViolation):
                raise
            except Exception:  # noqa: BLE001
                if n == self.STORE_RETRIES - 1:
                    raise
                await self.sleep(1.0 * (n + 1))

    async def _status(self, job_id: str) -> Optional[Dict[str, Any]]:
        fn = getattr(self.store, "status", None)
        if fn is not None:
            return await fn(job_id)
        j = await self.store.get(job_id)
        return {"status": j.get("status"), "worker_id": j.get("worker_id")} if j else None

    async def _write(self, job_id: str, apply: Callable[[Dict[str, Any]], None]) -> Optional[Dict[str, Any]]:
        """Guarded update: applies only while this worker holds the claim; renews the lease."""
        wid = self.worker_id
        now = self.clock()
        lease = self.cfg.stale_after_s

        def fn(job):
            if not job or job.get("worker_id") != wid:
                return None
            apply(job)
            job["heartbeat_ts"] = now
            job["lease_expires_ts"] = now + lease
            job["updated_at"] = iso(now)
            return job

        return await self._mutate(job_id, fn)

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
            job["lease_expires_ts"] = None
            job["completed_at"] = job.get("completed_at") or iso(now)
            job["updated_at"] = iso(now)
            _log(job, f"finished: {job['status']} ({job.get('stop_reason')})", cap)
            return job

        return await self._mutate(job_id, fn)

    async def release(self, job_id: str) -> Optional[Dict[str, Any]]:
        """Graceful shutdown: end this worker's lease now (status stays RUNNING) so another
        instance resumes the job at once instead of after the lease timeout. Not counted
        as a crash recovery."""
        wid = self.worker_id
        now = self.clock()

        def fn(job):
            if not job or job.get("worker_id") != wid or job.get("status") != RUNNING:
                return None
            job["lease_expires_ts"] = now - 1
            job["released"] = True
            job["updated_at"] = iso(now)
            _log(job, "worker released the job at shutdown", self.cfg.log_cap)
            return job

        return await self.store.mutate(job_id, fn)

    async def _wait(self, job_id: str, seconds: float) -> Optional[str]:
        """Sleep `seconds` in slices; between slices renew the lease and check the job.
        Returns None when the wait completed, 'cancelled' or 'lost' when it was cut short."""
        left = max(0.0, float(seconds))
        while left > 0:
            chunk = min(self.cfg.wait_poll_s, left)
            await self.sleep(chunk)
            left -= chunk
            st = await self._status(job_id)
            if not st or st.get("worker_id") != self.worker_id:
                return "lost"
            if st.get("status") == CANCELLED:
                return "cancelled"
            if left > 0 and await self._write(job_id, lambda j: None) is None:
                return "lost"
        return None

    # ---- main ------------------------------------------------------------ #
    async def run(self, job_id: str) -> Optional[Dict[str, Any]]:
        now = self.clock()
        stale = self.cfg.stale_after_s

        def claim(j):
            was_released = bool(j and j.get("released"))
            out = try_claim(j, self.worker_id, now, stale)
            if out is not None and was_released:
                out["recoveries"] = max(0, int(out.get("recoveries") or 0) - 1)   # handover, not a crash
                out.pop("released", None)
            return out

        job = await self._mutate(job_id, claim)
        if not job or job.get("worker_id") != self.worker_id:
            return None                      # not claimable: cancelled, finished or owned by a live worker
        try:
            return await self._run_claimed(job_id, job)
        except Exception as e:  # noqa: BLE001 - last resort: never leave a job RUNNING
            try:
                return await self._finish(job_id, R_INTERNAL, "Unexpected error in the generation worker.",
                                          error=f"{type(e).__name__}: {e}"[:400])
            except Exception:  # noqa: BLE001 - store down: the lease expires and recovery takes over
                return None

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
            known = set(j.get("word_ids") or [])
            got = [a for a in adopt if a not in known][:room]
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
        token_budget, cost_budget = job_budgets(job, cfg)

        started = self.clock()
        remaining0 = max(0, requested - int(job.get("valid_count") or 0))
        # soft checkpoint (the PR #5-era 5x budget) and hard ceiling (progress-aware continuation in between)
        budget = max(cfg.min_candidate_budget, math.ceil(remaining0 * cfg.candidate_factor))
        hard_budget = min(cfg.max_candidates_per_run, max(budget, math.ceil(remaining0 * cfg.max_candidate_factor)))
        budget = min(budget, hard_budget)            # max_candidates_per_run is absolute
        recent: List[Tuple[int, int]] = []    # (candidates, new words) of the last successful batches
        continued = False
        excluded: Dict[str, str] = {}         # model -> reason, skipped for the rest of this run
        cooldown: Dict[str, Tuple[float, int]] = {}   # model -> (skipped until, consecutive 429s); rate-limit routing

        def note_rate_limits(attempts_: List[Dict[str, Any]], served: Optional[str] = None) -> List[str]:
            """Update the per-model 429 cooldowns from one call's attempts. Returns the models newly cooled."""
            if cfg.rate_limit_cooldown_s <= 0:
                return []
            now_ = self.clock()
            out_ = []
            for a in attempts_:
                m_ = a.get("model")
                if a.get("reason") != "rate_limited" or not m_:
                    continue
                n_ = cooldown.get(m_, (0.0, 0))[1] + 1
                ra_ = a.get("retry_after")
                wait_ = max(float(ra_) if isinstance(ra_, (int, float)) else 0.0,
                            cfg.rate_limit_cooldown_s * (2 ** (n_ - 1)))
                cooldown[m_] = (now_ + min(cfg.rate_limit_cooldown_max_s, wait_), n_)
                out_.append(m_)
            if served and served in cooldown:
                del cooldown[served]
            return out_

        def cooling() -> List[str]:
            now_ = self.clock()
            return sorted(m_ for m_, (u_, _) in cooldown.items() if u_ > now_)
        size_cap = cfg.max_batch_size         # halved after a truncated / timed-out batch, regrows on success
        run_candidates = run_batches = consecutive_failures = zero_yield = 0
        last_error: Optional[str] = None
        groups: List[Tuple[str, ...]] = []
        if needs_letter_focus(index, params, cfg):
            groups = focus_groups(relevant_keys(index, params),
                                  max(1, cfg.exclusion_cap - int(cfg.exclusion_cap * cfg.exclusion_job_share)))
        letter_start = random.Random(job_id).randrange(len(groups)) if groups else 0
        letter_zero: Dict[Tuple[str, ...], int] = {}     # consecutive no-new-word batches per focus group
        focus_round = 0

        def recent_yield() -> Optional[float]:
            win = recent[-cfg.continue_window_batches:]
            cand = sum(c for c, _ in win)
            return (sum(n for _, n in win) / cand) if cand else None
        last_stop_check = [float("-inf")]

        async def should_stop() -> bool:
            now = self.clock()
            if now - last_stop_check[0] < cfg.stop_check_interval_s:
                return False
            last_stop_check[0] = now
            st = await self._status(job_id)
            return (not st) or st.get("worker_id") != self.worker_id or st.get("status") == CANCELLED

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
            if run_candidates >= hard_budget:
                return await self._finish(job_id, R_BUDGET,
                                          f"Stopped at the hard candidate limit of this run: {run_candidates} "
                                          f"candidate words ({hard_budget} allowed: the smaller of "
                                          f"{cfg.max_candidate_factor:g}x the {remaining0} needed and the per-run "
                                          f"maximum of {cfg.max_candidates_per_run}) with "
                                          f"{remaining} words still to generate; most candidates were duplicates "
                                          "or rejected. Resume to continue.")
            if run_candidates >= budget:
                y = recent_yield()
                if y is None or y < cfg.min_continue_yield:
                    return await self._finish(job_id, R_BUDGET,
                                              f"Stopped after {run_candidates} candidate words "
                                              f"({cfg.candidate_factor:g}x the {remaining0} needed) with {remaining} "
                                              f"still to generate: the last batches yielded "
                                              f"{0 if y is None else round(100 * y, 1)}% new words, below the "
                                              f"{round(100 * cfg.min_continue_yield, 1)}% needed to continue; most "
                                              "candidates were duplicates or rejected.")
                if not continued:
                    continued = True
                    await self._write(job_id, lambda j, y=y, rc=run_candidates: _log(
                        j, f"candidate checkpoint {rc} reached; continuing: last batches yielded "
                           f"{round(100 * y, 1)}% new words (hard limit {hard_budget})", cfg.log_cap))

            size = next_batch_size(remaining, valid, int(cur.get("generated_count") or 0), cfg)
            size = max(1, min(size, size_cap, hard_budget - run_candidates))

            # token / cost budgets: stop before a call that would exceed them
            spent = int((cur.get("tokens") or {}).get("total") or 0)
            # the next batch's cost: the configured estimate, or this job's observed average
            # per batch when that is higher (so real costs, not guesses, bound the overshoot)
            done_batches = int(cur.get("batches") or 0) + int(cur.get("failed_batches") or 0)
            observed = math.ceil(spent / done_batches) if done_batches else 0
            projected = max(cfg.est_prompt_tokens + cfg.est_tokens_per_word * size, observed)
            if token_budget and spent + projected > token_budget:
                return await self._finish(job_id, R_TOKEN_BUDGET,
                                          f"Stopped: {spent} tokens used of the {token_budget} token budget; "
                                          f"the next batch (about {projected}) would exceed it. Resume with a "
                                          "larger budget to continue.")
            if cost_budget and cfg.cost_per_1k_tokens > 0:
                spent_cost = spent / 1000.0 * cfg.cost_per_1k_tokens
                if spent_cost + projected / 1000.0 * cfg.cost_per_1k_tokens > cost_budget:
                    return await self._finish(job_id, R_COST_BUDGET,
                                              f"Stopped: estimated cost {spent_cost:.4f} of the {cost_budget:g} "
                                              "budget; the next batch would exceed it.")

            batch_no = int(cur.get("batches") or 0) + int(cur.get("failed_batches") or 0) + 1
            rng = random.Random(f"{job_id}:{batch_no}")
            letters: Optional[Tuple[str, ...]] = None
            focus = bool(groups)
            if focus:
                live = [g for g in groups if letter_zero.get(g, 0) < 2]
                if not live:
                    return await self._finish(job_id, R_SATURATED,
                                              "Every initial-letter group was tried twice without a new word: "
                                              "the model has no more new words for these settings. Try a broader "
                                              "topic, level or part of speech.")
                letters = live[(letter_start + focus_round) % len(live)]
                focus_round += 1
            call_params = dict(params)
            if letters:
                if all(len(p) == 1 for p in letters):
                    call_params["initial_letters"] = "".join(letters)
                else:
                    call_params["initial_prefixes"] = list(letters)
            cooled_now = [m_ for m_ in cooling() if m_ not in excluded]
            if excluded or cooled_now:
                call_params["exclude_models"] = sorted(set(excluded) | set(cooled_now))
            avoid = build_exclusions(seen.newest_first(), index, params, cfg, rng, prefixes=letters)

            if await self._write(job_id, lambda j: None) is None:     # heartbeat before a long model call
                return await self.store.get(job_id)
            try:
                gen = await self.generate_fn(size, avoid, call_params, cur)
            except Exception as e:  # noqa: BLE001
                kind, code = classify_error(e)
                last_error = error_text(e)
                attempts = [a for a in (getattr(e, "attempts", None) or []) if isinstance(a, dict)]
                if code == "no_model_available" and (excluded or cooled_now) and not attempts:
                    # every remaining model of the route was skipped: for this run (exhausted), or only for a
                    # rate-limit cooldown (the cooldowns are dropped and the batch is retried with every model)
                    kind = "cooling" if cooled_now else "exhausted"
                    if cooled_now:
                        cooldown.clear()
                if kind == "cooling":
                    continue                          # no provider was called: retry at once with every model
                cooled = note_rate_limits(attempts)
                newly = {a.get("model"): a.get("reason") for a in attempts
                         if a.get("reason") in _EXCLUDE_FOR_RUN and a.get("model") and a.get("model") not in excluded}
                if kind != "fatal":
                    excluded.update(newly)
                if any(a.get("reason") in ("malformed_output", "timeout") for a in attempts) \
                        or code in ("malformed_output", "timeout"):
                    size_cap = max(cfg.min_batch_size, math.ceil(size / 2))
                run_batches += 1
                consecutive_failures += 1
                n_fail = consecutive_failures
                delay = backoff_s(kind, n_fail, cfg)
                ra = getattr(e, "retry_after", None)
                if isinstance(ra, (int, float)) and ra > 0:
                    delay = max(delay, min(float(ra), cfg.max_retry_after_s))
                calls, retries = _calls_of(e), _retries_of(e)
                will_wait = kind not in ("fatal", "exhausted") and n_fail < cfg.max_consecutive_failures
                if (newly or cooled) and kind != "fatal":
                    delay = 0.0                       # the next attempt uses other models: no reason to wait
                snapshot = dict(excluded)

                def apply_fail(j, code=code, last_error=last_error, calls=calls, retries=retries,
                               delay=delay, will_wait=will_wait, newly=newly, snapshot=snapshot, cooled=cooled):
                    j["failed_batches"] = int(j.get("failed_batches") or 0) + 1
                    j["last_error"] = last_error
                    account_calls(j, calls, retries, cfg)
                    j["excluded_models"] = snapshot
                    for m, r in newly.items():
                        if m in snapshot:
                            _log(j, f"model {m} skipped for the rest of this run ({r})", cfg.log_cap)
                    if cooled:
                        _log(j, "rate limited (429), skipped while cooling down: " + ", ".join(cooled), cfg.log_cap)
                    if will_wait:
                        j["retry_count"] = int(j.get("retry_count") or 0) + 1
                        j["retry_waits_s"] = (list(j.get("retry_waits_s") or []) + [round(delay, 2)])[-20:]
                    _log(j, f"batch {batch_no}: generation failed ({code})"
                            + (f"; waiting {delay:g} s" if will_wait else ""), cfg.log_cap)

                if await self._write(job_id, apply_fail) is None:
                    return await self.store.get(job_id)
                if kind == "exhausted":
                    return await self._finish(job_id, R_PROVIDER,
                                              "Every model of the route was skipped in this run ("
                                              + ", ".join(f"{m}: {r}" for m, r in sorted(excluded.items()))
                                              + "). Resume later: a resumed run tries every model again.",
                                              error=last_error)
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
                outcome = await self._wait(job_id, delay)
                if outcome == "cancelled":
                    return await self._finish(job_id, R_CANCELLED, "Cancelled by an administrator.")
                if outcome == "lost":
                    return await self.store.get(job_id)
                continue

            consecutive_failures = 0
            run_batches += 1
            size_cap = min(cfg.max_batch_size, size_cap + cfg.min_batch_size)
            ok_newly = {c.get("model"): c.get("reason") for c in (gen.get("calls") or [])
                        if isinstance(c, dict) and not c.get("ok") and c.get("reason") in _EXCLUDE_FOR_RUN
                        and c.get("model") and c.get("model") not in excluded}
            excluded.update(ok_newly)
            cooled_ok = note_rate_limits([a for a in (gen.get("attempts") or []) if isinstance(a, dict)],
                                         served=gen.get("model_key"))
            entries = list(gen.get("entries") or [])
            raw_count = int(gen.get("raw_count", len(entries)) or 0)
            malformed = max(0, raw_count - len(entries))
            run_candidates += max(raw_count, len(entries))

            pending_since = self.clock()

            async def on_pending(ids, pending_since=pending_since):
                await self._write(job_id, lambda j: j.update({"pending_ids": ids, "pending_since": iso(pending_since)}))

            db_error: Optional[PersistenceError] = None
            try:
                out = await persister.persist(entries, remaining, seen, on_pending=on_pending,
                                              should_stop=should_stop)
            except PersistenceError as pe:
                db_error = pe
                out = pe.partial

            model_key = gen.get("model_key")
            fb = bool(gen.get("fallback_used"))
            calls, retries = _calls_of(gen), _retries_of(gen)
            seen_list = seen.newest_first(cfg.seen_keys_cap)[::-1]
            line = (f"batch {batch_no}: asked {size}, got {raw_count} -> +{len(out.created)} new, "
                    f"{out.duplicates} dup ({out.dup_existing} existing, {out.dup_job} in job, "
                    f"{out.dup_inflection} inflection, {out.dup_variant} accent variant), "
                    f"{out.rejected + malformed} rejected"
                    + (f", {out.surplus} unused" if out.surplus else "")
                    + (", save stopped early" if out.stopped else "")
                    + (f", letters {group_label(letters)}" if letters else "")
                    + (f" [{model_key}{' fallback' if fb else ''}]" if model_key else ""))

            def apply_batch(j, out=out, malformed=malformed, raw_count=raw_count, line=line, cooled_ok=cooled_ok,
                            calls=calls, retries=retries, model_key=model_key, fb=fb, seen_list=seen_list,
                            db_error=db_error):
                created_ids = [c["id"] for c in out.created]
                j["batches"] = int(j.get("batches") or 0) + 1
                j["generated_count"] = int(j.get("generated_count") or 0) + max(raw_count, len(entries))
                j["valid_count"] = int(j.get("valid_count") or 0) + len(created_ids)
                j["duplicate_count"] = int(j.get("duplicate_count") or 0) + out.duplicates
                b = dict(j.get("duplicate_breakdown") or {})
                for k, v in (("existing", out.dup_existing), ("in_job", out.dup_job),
                             ("inflection", out.dup_inflection), ("variant", out.dup_variant)):
                    b[k] = int(b.get(k, 0)) + v
                j["duplicate_breakdown"] = b
                j["invalid_count"] = int(j.get("invalid_count") or 0) + out.rejected + malformed
                if out.reject_codes:
                    rc = dict(j.get("reject_codes") or {})
                    for k, v in out.reject_codes.items():
                        rc[k] = int(rc.get(k, 0)) + int(v)
                    j["reject_codes"] = rc
                j["surplus_count"] = int(j.get("surplus_count") or 0) + out.surplus
                j["word_ids"] = list(j.get("word_ids") or []) + created_ids
                j["remaining"] = max(0, int(j["requested_count"]) - j["valid_count"])
                j["seen_keys"] = seen_list
                if db_error is None and not out.stopped:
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
                account_calls(j, calls, retries, cfg)
                if cooled_ok:
                    _log(j, "rate limited (429), skipped while cooling down: " + ", ".join(cooled_ok), cfg.log_cap)
                if ok_newly:
                    j["excluded_models"] = dict(excluded)
                    for m, r in ok_newly.items():
                        _log(j, f"model {m} skipped for the rest of this run ({r})", cfg.log_cap)
                _log(j, line, cfg.log_cap)

            written = await self._write(job_id, apply_batch)
            if written is None:
                return await self.store.get(job_id)
            if db_error is not None:
                return await self._finish(job_id, R_DATABASE,
                                          "The database failed while saving words; words already saved are "
                                          "kept in REVIEW. Resume once the database is healthy.",
                                          error=str(db_error)[:400])
            if out.stopped:
                continue        # loop top: CANCELLED -> finish cancelled; claim lost -> stop quietly
            recent.append((max(raw_count, len(entries)), len(out.created)))
            zero_yield = 0 if out.created else zero_yield + 1
            if letters:
                letter_zero[letters] = 0 if out.created else letter_zero.get(letters, 0) + 1
            # With letter focus a dry group is skipped (above) and the job saturates when
            # all groups are dry; the consecutive limit then only guards the loop.
            zero_limit = cfg.max_zero_yield_batches if not focus else max(
                cfg.max_zero_yield_batches, 2 * len(groups))
            if zero_yield >= zero_limit and int(written.get("valid_count") or 0) < requested:
                return await self._finish(job_id, R_SATURATED,
                                          f"{zero_yield} consecutive batches produced no new words: the model keeps "
                                          "proposing words that already exist for these settings. Try a broader "
                                          "topic, level or part of speech.")
