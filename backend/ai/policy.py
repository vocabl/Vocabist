"""Per-task execution policy: retry, backoff, validation and accounting rules.

One table, read by the gateway and shown in the admin routing view, so "what happens when this
task's model fails" has a single answer. Values for existing tasks reproduce the behaviour the
gateway had before this module existed (1 retry for chat, 2 for embeddings), so introducing the
table changes nothing for a task until its row is edited.

Not here, deliberately:
  * timeouts: a model's timeout is a property of the model (ModelSpec.timeout_s: Riva 5 s, Magpie
    20 s, Ultra 120 s ...), because the same task can be served by models with very different latency;
  * model choice: ai/router.py.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any, Dict, Optional

from .schemas import Task


@dataclass(frozen=True)
class TaskPolicy:
    # same-model retries for transient errors (429, 5xx, connection), before the chain moves on.
    # None = use the gateway default for the call type (CHAT_RETRIES / EMBED_RETRIES).
    retries: Optional[int] = None
    backoff_base_s: Optional[float] = None       # None = gateway RETRY_BACKOFF_S
    backoff_max_s: float = 8.0                   # an exponential backoff never exceeds this
    jitter: float = 0.25                         # +/- fraction applied to every backoff (retry-storm guard)
    output_validation: str = "text"              # json | text | language_checked | vector | audio
    fallback: bool = True                        # may the chain continue after a failure?
    rate_limit_policy: str = "skip_provider_after_2"   # documentation of gateway.rate_limit_skip_after()
    usage_policy: str = "record_every_attempt"   # every attempt, failed or not, is a usage event
    note: str = ""

    def to_public(self) -> Dict[str, Any]:
        return asdict(self)


_JSON = TaskPolicy(output_validation="json")

TASK_POLICIES: Dict[str, TaskPolicy] = {
    Task.VOCABULARY_GENERATION: TaskPolicy(output_validation="json",
                                           note="the generation engine validates every entry and enforces the target count"),
    Task.VOCABULARY_ENRICHMENT: _JSON,
    Task.ADVANCED_VOCABULARY_ANALYSIS: _JSON,
    Task.PRACTICE_GENERATION: _JSON,
    Task.CLASSIFICATION: _JSON,
    Task.SEMANTIC_EMBEDDING: TaskPolicy(output_validation="vector", fallback=False,
                                        note="2 same-model retries (gateway EMBED_RETRIES); no fallback: vectors "
                                             "from different models are not comparable; the vector length must "
                                             "equal the model's registered dimensions"),
    Task.TRANSLATION: TaskPolicy(output_validation="language_checked",
                                 note="a wrong-language or untranslated answer counts as a failed attempt"),
    Task.MULTIMODAL_LEARNING: _JSON,
    Task.LONG_DOCUMENT_ANALYSIS: TaskPolicy(output_validation="text"),
    Task.ADVANCED_AGENTIC_TASK: TaskPolicy(output_validation="text"),
    Task.AI_COACH_ADVANCED: _JSON,
    Task.AI_COACH: _JSON,
    Task.SPEECH_SYNTHESIS: TaskPolicy(output_validation="audio",
                                      note="empty or silent audio is rejected; the app falls back to dictionary audio then device speech"),
    Task.CONTENT_REVIEW: _JSON,
}


def policy_for(task: str) -> TaskPolicy:
    return TASK_POLICIES.get(task) or TaskPolicy()
