"""Provider catalogue discovery, classification and registry synchronisation.

No network and no database: `discover()` takes an injected fetcher, so these run offline.
"""
from __future__ import annotations

import pytest

from ai import catalogue, registry
from ai.schemas import Capability, Modality


def rows(*ids, **extra):
    return [{"id": i, "object": "model", "owned_by": i.split("/")[0], **extra} for i in ids]


# --------------------------------------------------------------------------- #
# Classification
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("model_id,expected", [
    ("nvidia/nemotron-3.5-embed-1b", catalogue.EMBEDDINGS),
    ("nvidia/nemotron-3.5-embed-8b", catalogue.EMBEDDINGS),
    ("snowflake/arctic-embed-l", catalogue.EMBEDDINGS),
    ("nvidia/nv-embedqa-mistral-7b-v2", catalogue.EMBEDDINGS),
    ("nvidia/nvclip", catalogue.EMBEDDINGS),
    ("nvidia/nemotron-3.5-rerank-8b", catalogue.RERANK),
    ("bigcode/starcoder2-15b", catalogue.COMPLETIONS),
    ("nvidia/ai-synthetic-video-detector", catalogue.VIDEO_ANALYSIS),
    ("nvidia/nemotron-3.5-lightning-30b-a3b", catalogue.CHAT_COMPLETIONS),
    ("google/gemma-3-4b-it", catalogue.CHAT_COMPLETIONS),
])
def test_endpoint_type_is_inferred_from_the_model_id(model_id, expected):
    assert catalogue.classify(model_id)["endpoint_type"] == expected


def test_an_inference_is_labelled_inferred_and_never_confirmed():
    matched = catalogue.classify("snowflake/arctic-embed-l")
    assert matched["classification"] == catalogue.CLASSIFICATION_INFERRED
    assert "model id matched" in matched["classification_basis"]
    # A model id that matches no rule falls back to chat, and says so rather than implying evidence.
    fallback = catalogue.classify("google/gemma-3-4b-it")
    assert fallback["classification"] == catalogue.CLASSIFICATION_INFERRED
    assert fallback["classification_basis"] == "default (assumed OpenAI-compatible chat)"


def test_a_provider_declared_endpoint_wins_over_the_id_heuristic():
    c = catalogue.classify("perplexity-ai/pplx-decider-v1.3",
                           {"supported_endpoints": ["/v1/decisions", "/v1/systemone"]})
    assert c["endpoint_type"] == catalogue.DECISIONS
    assert c["classification"] == catalogue.CLASSIFICATION_DECLARED
    # A decisions endpoint is not a chat model, even though the id says nothing about that.
    assert Capability.CHAT not in c["capabilities"]


def test_provider_flags_become_capabilities():
    c = catalogue.classify("qwen/qwen4-35b-a3b", {
        "model_type": "vlm", "context_window": 1_048_576, "supports_tools": True,
        "supports_structured_output": True, "supports_thinking": True})
    assert c["modality"] == Modality.MULTIMODAL
    for cap in (Capability.VISION, Capability.TOOL_CALLING, Capability.STRUCTURED_OUTPUT,
                Capability.REASONING, Capability.LONG_CONTEXT):
        assert cap in c["capabilities"], cap
    assert c["context_tokens"] == 1_048_576


def test_safety_classifiers_are_not_treated_as_general_chat_models():
    c = catalogue.classify("nvidia/llama-3.1-nemotron-safety-guard-8b-v3")
    assert Capability.MODERATION in c["capabilities"]
    assert Capability.CHAT not in c["capabilities"]


def test_capabilities_are_deduplicated():
    c = catalogue.classify("nvidia/nemotron-3.5-super-vl-120b-a12b", {"model_type": "vlm"})
    assert len(c["capabilities"]) == len(set(c["capabilities"]))


# --------------------------------------------------------------------------- #
# Discovery
# --------------------------------------------------------------------------- #
def test_discovery_records_unknowns_as_unknown_not_as_defaults():
    disc = catalogue.discover(lambda: rows("acme/thing-1b"))
    e = disc["models"]["acme/thing-1b"]
    assert e["api_callable"] is None, "callability must not be assumed before a call"
    assert e["free_endpoint_badge"] is None, "the REST API does not expose the badge; never guess it"
    assert e["benchmarked"] is False
    assert e["listed_in_catalogue"] is True


def test_alternate_host_models_are_not_counted_as_catalogue_listings():
    disc = catalogue.discover(lambda: rows("nvidia/nemotron-3.5-lightning-30b-a3b"),
                              extra_ids=["nvidia/nemotron-3.5-rerank-8b"])
    assert disc["count"] == 2
    listed = disc["models"]["nvidia/nemotron-3.5-lightning-30b-a3b"]
    extra = disc["models"]["nvidia/nemotron-3.5-rerank-8b"]
    assert listed["listed_in_catalogue"] is True
    assert extra["listed_in_catalogue"] is False
    assert extra["api_discoverable"] is False


def test_discovery_skips_rows_without_an_id():
    disc = catalogue.discover(lambda: [{"object": "model"}, {"id": ""}, {"id": "a/b"}])
    assert list(disc["models"]) == ["a/b"]


def test_display_name_is_derived_readably():
    assert catalogue.display_name_for("nvidia/nemotron-3.5-embed-1b") == "Nemotron 3.5 Embed 1B"
    assert catalogue.display_name_for("fastino/gliner2-pii").endswith("PII")


# --------------------------------------------------------------------------- #
# Probe merging
# --------------------------------------------------------------------------- #
def test_a_successful_probe_confirms_the_endpoint_type():
    disc = catalogue.discover(lambda: rows("bigcode/starcoder2-15b"))
    entry = disc["models"]["bigcode/starcoder2-15b"]
    assert entry["endpoint_type"] == catalogue.COMPLETIONS
    merged = catalogue.apply_probe(entry, {"ok": True, "endpoint_type": catalogue.CHAT_COMPLETIONS,
                                           "url_path": "/v1/chat/completions",
                                           "tested_at": "2027-01-02T00:00:00+00:00"})
    assert merged["api_callable"] is True
    assert merged["endpoint_type"] == catalogue.CHAT_COMPLETIONS
    assert merged["classification"] == catalogue.CLASSIFICATION_CONFIRMED
    assert merged["last_tested"] == "2027-01-02T00:00:00+00:00"


def test_a_failed_probe_records_not_callable_and_keeps_the_reason():
    disc = catalogue.discover(lambda: rows("google/gemma-3-4b-it"))
    entry = disc["models"]["google/gemma-3-4b-it"]
    probe = {"ok": False, "http_status": 404, "error_category": "model_not_found_on_endpoint",
             "endpoint_type": catalogue.CHAT_COMPLETIONS}
    merged = catalogue.apply_probe(entry, probe)
    assert merged["api_callable"] is False
    assert merged["probe"]["error_category"] == "model_not_found_on_endpoint"
    # A failed probe must not promote the classification.
    assert merged["classification"] == catalogue.CLASSIFICATION_INFERRED


def test_apply_probe_does_not_mutate_the_input_entry():
    disc = catalogue.discover(lambda: rows("a/b"))
    entry = disc["models"]["a/b"]
    catalogue.apply_probe(entry, {"ok": True, "endpoint_type": catalogue.CHAT_COMPLETIONS})
    assert entry["api_callable"] is None


# --------------------------------------------------------------------------- #
# Registry synchronisation
# --------------------------------------------------------------------------- #
def test_sync_separates_new_models_from_registered_ones():
    disc = catalogue.discover(lambda: rows("nvidia/nemotron-3.5-lightning-30b-a3b", "acme/brand-new"))
    rep = catalogue.sync_report(disc, registry.all_models())
    assert "acme/brand-new" in [m["model_id"] for m in rep["new_models"]]
    assert "nvidia/nemotron-3.5-lightning-30b-a3b" in [m["model_id"] for m in rep["matched"]]
    assert disc["models"]["nvidia/nemotron-3.5-lightning-30b-a3b"]["registry_key"] == "nemotron-lightning"


def test_sync_never_proposes_a_routing_change():
    disc = catalogue.discover(lambda: rows("acme/brand-new"))
    rep = catalogue.sync_report(disc, registry.all_models())
    assert rep["routing_change_required"] is False
    assert "owner decision" in rep["note"]


def test_a_missing_active_model_is_a_deprecation_candidate():
    disc = catalogue.discover(lambda: rows("nvidia/nemotron-3.5-lightning-30b-a3b"))
    rep = catalogue.sync_report(disc, registry.all_models())
    keys = {r["registry_key"] for r in rep["deprecation_candidates"]}
    assert "nemotron-super-vl" in keys, "an active registered model absent from the catalogue must be flagged"
    assert "nemotron-lightning" not in keys


def test_already_retired_and_alternate_host_models_are_expected_absences():
    disc = catalogue.discover(lambda: rows("nvidia/nemotron-3.5-lightning-30b-a3b"))
    rep = catalogue.sync_report(disc, registry.all_models())
    expected = {r["registry_key"] for r in rep["expected_absent"]}
    candidates = {r["registry_key"] for r in rep["deprecation_candidates"]}
    # Retired by the provider: absence is the expected state, not news.
    assert {"kimi-k3", "gpt-oss-20b", "nemotron-super"} <= expected
    # Served on another host: GET /v1/models was never going to list them.
    assert {"nemotron-rerank-1b", "nemotron-rerank-8b", "magpie-tts"} <= expected
    assert not (expected & candidates)


def test_endpoint_type_disagreements_are_surfaced():
    disc = catalogue.discover(lambda: rows("nvidia/nemotron-3.5-embed-1b"))
    rep = catalogue.sync_report(disc, registry.all_models())
    # The registry says embeddings and so does the heuristic: no disagreement for this one.
    assert rep["endpoint_type_disagreements"] == []
    row = next(m for m in rep["matched"] if m["model_id"] == "nvidia/nemotron-3.5-embed-1b")
    assert row["endpoint_type_agrees"] is True


# --------------------------------------------------------------------------- #
# Task gating
# --------------------------------------------------------------------------- #
def test_a_text_model_is_never_offered_a_vision_task():
    disc = catalogue.discover(lambda: rows("acme/text-only"))
    cats = catalogue.testable_task_categories(disc["models"]["acme/text-only"])
    assert "vision_documents" not in cats
    assert "vocabulary_generation" in cats


def test_a_vision_model_keeps_the_vision_task():
    disc = catalogue.discover(lambda: rows("acme/thing-vl-8b", model_type="vlm"))
    cats = catalogue.testable_task_categories(disc["models"]["acme/thing-vl-8b"])
    assert "vision_documents" in cats


def test_a_moderation_model_is_only_offered_the_safety_task():
    disc = catalogue.discover(lambda: rows("fastino/gliner2-pii"))
    assert catalogue.testable_task_categories(disc["models"]["fastino/gliner2-pii"]) == ["safety"]


def test_every_endpoint_type_has_a_task_category_mapping():
    for etype in catalogue.ENDPOINT_TYPES:
        assert etype in catalogue.TASK_CATEGORIES_BY_ENDPOINT
        assert etype in catalogue.ENDPOINT_PATHS
