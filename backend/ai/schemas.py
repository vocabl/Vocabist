"""Enums, constants and Pydantic I/O schemas for the AI Gateway."""
from __future__ import annotations

from typing import Annotated, Any, Dict, List, Optional
from pydantic import BaseModel, Field, StringConstraints

# Identifiers that reach the router and the state store are validated at the API boundary: lower-case
# letters, digits and a few separators, bounded length. Registry membership is checked separately.
TaskName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
ModelKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]


# --------------------------------------------------------------------------- #
# Capabilities / modality / status (string enums kept as plain constants)
# --------------------------------------------------------------------------- #
class Capability:
    CHAT = "chat"
    REASONING = "reasoning"
    VISION = "vision"
    EMBEDDING = "embedding"
    TRANSLATION = "translation"
    TOOL_CALLING = "tool_calling"
    LONG_CONTEXT = "long_context"
    STRUCTURED_OUTPUT = "structured_output"
    SPEECH = "speech"           # text-to-speech audio generation
    RERANK = "rerank"           # relevance scoring of passages against a query
    MODERATION = "moderation"   # content-safety classification


class Lifecycle:
    """Where a registered model stands. Derived in the registry, never stored."""
    ACTIVE = "active"               # routable and enabled
    INACTIVE = "inactive"           # routable but switched off (admin)
    EXPERIMENTAL = "experimental"   # hosted endpoint verified by a benchmark; off by default, not in any default route
    RETIRED = "retired"             # withdrawn by the provider; kept for historical records only


class Modality:
    TEXT = "text"
    MULTIMODAL = "multimodal"
    EMBEDDING = "embedding"
    TRANSLATION = "translation"
    AUDIO = "audio"


class ModelStatus:
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    UNKNOWN = "UNKNOWN"
    DISABLED = "DISABLED"
    # the provider answered, but the last call still failed (rate limit, rejected request, output refused by
    # validation): reachable, not "unavailable" (ai/diagnostics.py)
    DEGRADED = "DEGRADED"


# --------------------------------------------------------------------------- #
# Tasks
# --------------------------------------------------------------------------- #
class Task:
    VOCABULARY_GENERATION = "vocabulary_generation"
    VOCABULARY_ENRICHMENT = "vocabulary_enrichment"
    ADVANCED_VOCABULARY_ANALYSIS = "advanced_vocabulary_analysis"
    PRACTICE_GENERATION = "practice_generation"
    CLASSIFICATION = "classification"
    SEMANTIC_EMBEDDING = "semantic_embedding"
    TRANSLATION = "translation"
    MULTIMODAL_LEARNING = "multimodal_learning"
    LONG_DOCUMENT_ANALYSIS = "long_document_analysis"
    ADVANCED_AGENTIC_TASK = "advanced_agentic_task"
    AI_COACH_ADVANCED = "ai_coach_advanced"
    AI_COACH = "ai_coach"  # existing student word-coach (behavior preserved)
    SPEECH_SYNTHESIS = "speech_synthesis"  # pronunciation audio fallback (TTS)
    CONTENT_REVIEW = "content_review"  # editorial pre-review of content (admin only; never publishes)


ALL_TASKS: List[str] = [
    Task.VOCABULARY_GENERATION,
    Task.VOCABULARY_ENRICHMENT,
    Task.ADVANCED_VOCABULARY_ANALYSIS,
    Task.PRACTICE_GENERATION,
    Task.CLASSIFICATION,
    Task.SEMANTIC_EMBEDDING,
    Task.TRANSLATION,
    Task.MULTIMODAL_LEARNING,
    Task.LONG_DOCUMENT_ANALYSIS,
    Task.ADVANCED_AGENTIC_TASK,
    Task.AI_COACH_ADVANCED,
    Task.AI_COACH,
    Task.SPEECH_SYNTHESIS,
    Task.CONTENT_REVIEW,
]

# Capability a model MUST have to serve a given task.
TASK_REQUIRED_CAPABILITY: Dict[str, str] = {
    Task.VOCABULARY_GENERATION: Capability.CHAT,
    Task.VOCABULARY_ENRICHMENT: Capability.CHAT,
    Task.ADVANCED_VOCABULARY_ANALYSIS: Capability.CHAT,
    Task.PRACTICE_GENERATION: Capability.CHAT,
    Task.CLASSIFICATION: Capability.CHAT,
    Task.SEMANTIC_EMBEDDING: Capability.EMBEDDING,
    Task.TRANSLATION: Capability.TRANSLATION,
    Task.MULTIMODAL_LEARNING: Capability.VISION,
    Task.LONG_DOCUMENT_ANALYSIS: Capability.CHAT,
    Task.ADVANCED_AGENTIC_TASK: Capability.CHAT,
    Task.AI_COACH_ADVANCED: Capability.CHAT,
    Task.AI_COACH: Capability.CHAT,
    Task.SPEECH_SYNTHESIS: Capability.SPEECH,
    Task.CONTENT_REVIEW: Capability.CHAT,
}


# --------------------------------------------------------------------------- #
# Job statuses
# --------------------------------------------------------------------------- #
class JobStatus:
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


# --------------------------------------------------------------------------- #
# Admin API request bodies
# --------------------------------------------------------------------------- #
class RoutingUpdateBody(BaseModel):
    task: TaskName
    chain: List[ModelKey] = Field(default_factory=list, max_length=12)  # ordered model keys
    enabled: bool = True
    # compare-and-swap: the version the client read (GET /ai/routing). Omitted: the server's current version.
    expected_version: Optional[int] = Field(default=None, ge=0, le=10**12)
    # D-11: a reason (3-500 characters) is required when the change affects a protected model
    reason: Optional[str] = Field(default=None, max_length=500)


class BudgetUpdateBody(BaseModel):
    """Daily token budget for one task. daily_tokens=0 removes the limit."""
    task: TaskName
    daily_tokens: int = Field(ge=0, le=10_000_000_000)
    enabled: bool = True
    expected_version: Optional[int] = Field(default=None, ge=0, le=10**12)


class MonitorSettingsBody(BaseModel):
    """Global monitor settings. Unknown fields are rejected; intervals are checked against 30/60/300."""
    model_config = {"extra": "forbid"}
    enabled: Optional[bool] = None
    default_interval_s: Optional[int] = Field(default=None, ge=1, le=3600)
    # the Auto-Pinger switch (ai/monitor.scheduler_policy): honoured when AI_MONITOR_SCHEDULER is unset; default off
    scheduler_enabled: Optional[bool] = None
    expected_version: Optional[int] = Field(default=None, ge=0, le=10**12)


class MonitorModelBody(BaseModel):
    """Per-model monitor settings."""
    model_config = {"extra": "forbid"}
    enabled: Optional[bool] = None
    interval_s: Optional[int] = Field(default=None, ge=1, le=3600)
    expected_version: Optional[int] = Field(default=None, ge=0, le=10**12)
    # D-11: a reason (3-500 characters) is required when the change affects a protected model
    reason: Optional[str] = Field(default=None, max_length=500)


class ModelToggleBody(BaseModel):
    enabled: bool
    expected_version: Optional[int] = Field(default=None, ge=0, le=10**12)
    # D-11: a reason (3-500 characters) is required when the change affects a protected model
    reason: Optional[str] = Field(default=None, max_length=500)


class GenerateBody(BaseModel):
    count: int = Field(default=10, ge=1, le=500)
    cefr: Optional[str] = None
    topic: Optional[str] = None
    part_of_speech: Optional[str] = None
    exam: Optional[str] = None
    vocabulary_type: Optional[str] = None       # e.g. academic / high-frequency / advanced / contextual
    model: Optional[str] = None                  # force a specific model key (Auto if None)
    enrichment_level: str = "standard"           # minimal | standard | rich
    quality: str = "standard"                    # standard | high | maximum
    # Per-job budgets (whole job, failed calls included); None = server defaults
    # (VOCAB_GEN_MAX_TOKENS / VOCAB_GEN_MAX_COST). cost_budget needs VOCAB_GEN_COST_PER_1K_TOKENS.
    token_budget: Optional[int] = Field(default=None, ge=1000, le=50_000_000)
    cost_budget: Optional[float] = Field(default=None, gt=0, le=100_000)


class RegenerateFieldBody(BaseModel):
    field: str                                   # definition | examples | synonyms | antonyms | cefr | word_family | memory_hook | common_mistake
    model: Optional[str] = None


class TranslateBody(BaseModel):
    text: str
    source_language: str = "en"
    target_language: str
    model: Optional[str] = None


class RejectBody(BaseModel):
    reason: Optional[str] = None
