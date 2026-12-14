"""Vocabulary generation task.

Produces canonical-shaped raw word dicts via the gateway, ready to be fed into
the EXISTING Vocabist content ingestion/validation pipeline (content_ingest.
ingest_word with provenance=AI_GENERATED → REVIEW). We do NOT invent a second
vocabulary schema here.
"""
from __future__ import annotations

import unicodedata
from typing import Any, Dict, List, Optional

from .. import prompts
from ..gateway import gateway
from ..schemas import Task

_ALLOWED_FIELDS = {
    "headword", "part_of_speech", "cefr", "simple_definition", "easy_meaning",
    "example", "easy_example", "synonyms", "antonyms", "related", "word_family",
    "mnemonic", "common_mistakes", "usage_notes", "topic", "exam_relevance",
}


def _clean_entry(raw: Dict[str, Any], exam: Optional[str]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    # NFC: a model may emit 'é' as e + U+0301; keep the accent, in one canonical form
    hw = unicodedata.normalize("NFC", str(raw.get("headword", ""))).strip()
    if not hw:
        return None
    out: Dict[str, Any] = {}
    for k, v in raw.items():
        if k in _ALLOWED_FIELDS and v is not None:
            out[k] = v
    out["headword"] = hw
    # never let the model invent exam refs
    if exam:
        out["exam_relevance"] = [exam]
    else:
        out["exam_relevance"] = []
    return out


async def generate(
    count: int,
    *,
    cefr: Optional[str] = None,
    topic: Optional[str] = None,
    part_of_speech: Optional[str] = None,
    exam: Optional[str] = None,
    vocabulary_type: Optional[str] = None,
    enrichment_level: str = "standard",
    avoid: Optional[List[str]] = None,
    initial_letters: Optional[str] = None,
    initial_prefixes: Optional[List[str]] = None,
    prefer_model: Optional[str] = None,
    admin_id: Optional[str] = None,
    job_id: Optional[str] = None,
    exclude_models: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Return {entries, raw_count, model_key, provider, model_id, fallback_used, attempts, usage}.

    A reply that parses as JSON but holds no usable entry (no "words" list, or no row
    with a headword) raises MalformedOutput inside the gateway, so the next model in
    the route is tried instead of the empty answer counting as a successful batch.
    """
    messages = [
        {"role": "system", "content": prompts.vocab_generation_system()},
        {"role": "user", "content": prompts.vocab_generation_prompt(
            count, cefr=cefr, topic=topic, part_of_speech=part_of_speech, exam=exam,
            vocabulary_type=vocabulary_type, avoid=avoid, enrichment_level=enrichment_level,
            initial_letters=initial_letters, initial_prefixes=initial_prefixes,
        )},
    ]
    res = await gateway.run_json(
        Task.VOCABULARY_GENERATION, messages, max_tokens=generation_token_budget(count, enrichment_level),
        temperature=GENERATION_TEMPERATURE,
        prefer_model=prefer_model, admin_id=admin_id, job_id=job_id,
        validate_text=_require_usable_rows, exclude_models=exclude_models or None,
    )
    rows = _rows_of(res.data)
    entries = []
    for r in rows:
        c = _clean_entry(r, exam)
        if c:
            entries.append(c)
    return {
        "entries": entries,
        "raw_count": len(rows),
        "model_key": res.model_key,
        "provider": res.provider,
        "model_id": res.model_id,
        "fallback_used": res.fallback_used,
        "served_model": res.served_model,       # the model id the provider says answered
        "attempts": res.attempts,
        "usage": res.usage or {},
        # every model call of this batch (failed fallbacks included) with token usage,
        # and the same-model retries; the job adds them all to its accounting
        "calls": res.calls,
        "retries": res.retries,
        "max_tokens": generation_token_budget(count, enrichment_level),
    }


# Output tokens per entry by enrichment level (standard entries measured ~100-130
# tokens; budget above that so a full batch is not cut off at max_tokens, which the
# NVIDIA provider reports as malformed output and which forced fallbacks).
_TOKENS_PER_ENTRY = {"minimal": 90, "standard": 160, "rich": 280}
_TOKEN_OVERHEAD = 300
_MAX_GENERATION_TOKENS = 8000
# Slightly above the models' defaults (0.2-0.4): low temperatures make the model
# return the same most-frequent words batch after batch.
GENERATION_TEMPERATURE = 0.7


def generation_token_budget(count: int, enrichment_level: str = "standard") -> int:
    per = _TOKENS_PER_ENTRY.get(enrichment_level, _TOKENS_PER_ENTRY["standard"])
    return min(_MAX_GENERATION_TOKENS, _TOKEN_OVERHEAD + per * max(1, int(count)))


def _rows_of(data: Any) -> List[Any]:
    if isinstance(data, dict):
        rows = data.get("words")
        return rows if isinstance(rows, list) else []
    return data if isinstance(data, list) else []


def _require_usable_rows(text: str) -> None:
    from ..gateway import extract_json
    from ..errors import MalformedOutput
    rows = _rows_of(extract_json(text))
    if not any(isinstance(r, dict) and str(r.get("headword", "")).strip() for r in rows):
        raise MalformedOutput("model returned no usable vocabulary entries")


# Rich lexicographic entries (phonetics, roots, mnemonic, ...) cost ~350-420
# output tokens each; budget generously so a 15-word batch is never truncated.
RICH_TOKENS_PER_WORD = 420
RICH_TOKEN_OVERHEAD = 600
RICH_MAX_TOKENS = 8000


def rich_batch_token_budget(count: int) -> int:
    return min(RICH_MAX_TOKENS, RICH_TOKEN_OVERHEAD + RICH_TOKENS_PER_WORD * max(1, int(count)))


async def generate_rows(
    system: str,
    prompt: str,
    *,
    count: int,
    prefer_model: Optional[str] = None,
    admin_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Run a caller-defined vocabulary-generation prompt through the gateway.

    For the offline/admin content scripts (generate_words.py, expand_vocabulary.py)
    that define their own rich schema and validation. Accepts either a bare JSON
    array or {"words": [...]}. Returns {rows, model_key, provider, fallback_used,
    attempts}; callers keep their own validation and ingestion.
    """
    res = await gateway.run_json(
        Task.VOCABULARY_GENERATION,
        [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        max_tokens=rich_batch_token_budget(count),
        prefer_model=prefer_model, admin_id=admin_id,
    )
    data = res.data
    if isinstance(data, dict):
        rows = data.get("words") if isinstance(data.get("words"), list) else []
    elif isinstance(data, list):
        rows = data
    else:
        rows = []
    return {
        "rows": [r for r in rows if isinstance(r, dict)],
        "model_key": res.model_key,
        "provider": res.provider,
        "fallback_used": res.fallback_used,
        "attempts": res.attempts,
    }
