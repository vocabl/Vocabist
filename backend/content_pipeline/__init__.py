"""Phase 2 content expansion pipeline (offline tooling; never writes to a database).

    taxonomy   the seven learner-facing categories, their storage kind and planned volume
    normalize  deterministic text normalisation, shingles and content hashes
    dedup      exact and near-duplicate detection against existing and accepted content
    records    model output -> the stored row shapes, and the validation of each kind
    prompts    the generation prompts (versioned)
    runner     resumable brainstorm -> write stages through the existing AI gateway
    dataset    accepted datasets in backend/content_library/v2 and their manifests

Generated records are drafts. They are stored as provenance AI_GENERATED and imported as REVIEW
through the existing gated import tools; nothing here publishes or approves anything.
"""
