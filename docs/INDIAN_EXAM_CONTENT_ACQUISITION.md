# Indian Exam Content Acquisition & Population (M1.6)

Branch: `feat/m1-indian-exam-content-population` (based on M1.5 `f4a2b2a02ae5b106519cacb39225f798269c560a`).

## Dataset (`backend/data/indian_exam_content_v1.json`)
- **7 source records** (official issuing-authority portals + IIT Kanpur SATHEE MoE portal reference for SSC English wording). All marked `reproduction_permitted: false` / `license_status: "reference_only"` — zero protected question banks copied.
- **23 syllabus topics** across `ssc_cgl` (10 explicit), `upsc` (4 explicit qualifying Paper B), `banking` (1 editorial), `rpsc` (1 inferred), `rspcb_jee` (4 inferred secondary leads), `rpsc_ae_chemical` (1 placeholder pending PDF), `ssc_je` (1), `scientific_assistant` (1).
- **13 original vocabulary / technical terminology candidate records** (5 `exam_english` + 8 `technical_terminology`), all `review_status: "pending_review"`.
- **3 original Vocabist-authored practice questions** (`source_type: "editorial_practice"`, `is_official_pyq: false`, `review_status: "pending_review"`).
- **Zero auto-approved items.** Learner endpoint `GET /api/exams/{slug}/content` strictly filters to `review_status == "approved"`.

## Proposed Migration 035 — Live PostgreSQL 17.12 Validation
Validated on disposable container `vocabist-m035-pg17` (PostgreSQL `17.12`, destroyed after test) after `001`–`024` and proposed `027`, `029`, `031`–`034`. Verified clean install, `035_functional_check.sql`, CHECK constraints (AI-PYQ block, AI-approval block, restricted-license block, URL regex), duplicate fingerprint rejection, real `anon`/`authenticated`/`service_role` permissions (tables + sequence), idempotency, rollback, and reinstall. **Migration 035 remains proposed and unapplied in staging/production.**
