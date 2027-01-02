"""Product experience 3: syllabus inventory is dataset-only, and Bolt stays quarantined for vocabulary generation
until a live reactivation check exists. No network and no database."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import indian_exam_content as iec
from ai.router import TASK_QUARANTINE, resolve_chain
from ai.schemas import Task


def test_syllabus_status_counts_the_shipped_dataset_and_does_not_claim_jobs():
    s = iec.syllabus_generation_status()
    assert s["live_database_queried"] is False
    assert s["generation_jobs"]["available"] is False
    assert s["topics_total"] == 54
    assert s["exams_with_topics"] == 8
    assert s["topics_approved"] == 0
    assert s["topics_pending_review"] + s["topics_research"] == s["topics_total"]
    assert all(e["generated"] for e in s["exams"])


def test_bolt_remains_quarantined_for_vocabulary_generation():
    from ai.router import DEFAULT_ROUTING
    assert "nemotron-bolt" in TASK_QUARANTINE[Task.VOCABULARY_GENERATION]
    assert "nemotron-bolt" not in DEFAULT_ROUTING[Task.VOCABULARY_GENERATION]
    assert DEFAULT_ROUTING[Task.VOCABULARY_ENRICHMENT][0] == "nemotron-bolt"
    chain = resolve_chain(Task.VOCABULARY_GENERATION, {})
    assert "nemotron-bolt" not in [m.key for m in chain]
