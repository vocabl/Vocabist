# Indian Exam Content Acquisition & Population (M1.6)

Branch: `feat/m1-indian-exam-content-population` (based on M1.5 `f4a2b2a02ae5b106519cacb39225f798269c560a`, target: `feat/m1-verified-indian-exam-content`).

## Summary of Dataset (`backend/data/indian_exam_content_v1.json`, schema v2)
- **12 source records**:
  - **3 downloaded & SHA-256 inspected official PDFs** (stored outside git):
    1. `doc_upsc_cse_2026_notice` — UPSC Civil Services Examination, 2026 (`05/2026-CSE`, dated `2026-02-04`, 159 pages, 2,895,151 bytes, SHA-256 `f68a7de905ff05c6ab76c6bc03ddd5ee2b835e5150f46c8760fd6eb4df82dce2`). Verbatim Section III syllabus extracted from pp. 32–33.
    2. `doc_ibps_clerk_xii_pdf` — IBPS CRP Clerks-XII Notification (49 pages, 2,021,309 bytes, SHA-256 `efc485cebb94f5f3ad96a1fd573781223895ead1cca0760523bba70317001336`). Exam structure extracted from p. 8 (Prelims English 30Q/30M/20m; Mains General English 40Q/40M/35m).
    3. `doc_ibps_rrb_xiii_pdf` — IBPS CRP RRBs-XIII Notification (76 pages, 2,285,938 bytes, SHA-256 `163a7284328a24816c39935ccc348d43a2f1548ebd4bd0068884e6b33f0ac4b4`). Optional English/Hindi in Mains (40Q/40M).
  - **5 inspected official/MoE HTML references**:
    - `doc_upsc_exam_faq` (`upsc.gov.in/about-us/divisions/examination/`) — confirms 25% qualifying Paper A/B, 33% CSAT, -1/3 Prelims negative marking.
    - `doc_imd_recruits_2026` (`internal.imd.gov.in/pages/recruits_mausam.php`) — confirms IMD Scientific Assistant 2026 recruitment via SSC JE 2026 (direct PDF links returned HTTP 404).
    - `doc_sathee_ssc_cgl_2026` (`sathee.iitk.ac.in`, citing `Notice_of_adv_cgl_2026.pdf`) — verbatim SSC CGL Tier-I & Tier-II Module-I Section-II English wording.
    - `doc_sathee_ssc_je_2026` (`sathee.iitk.ac.in`, citing `Notice_of_adv_je_2026.pdf`) — confirms SSC JE 2026 covers Reasoning, General Awareness, and Engineering Parts A–G (including SA IMD Parts D/E/F) with **no English section**.
    - `doc_sathee_ibps_po` (`sathee.iitk.ac.in`) — explicitly PYQ-referenced editorial classification for IBPS PO English.
  - **4 portal references / blocked downloads (honestly tracked)**:
    - `doc_ssc_gov_portal` (`ssc.gov.in` — returned HTTP 404 to automated HEAD check).
    - `doc_sbi_careers` (`sbi.bank.in/web/careers/current-openings` — updated official domain, PDFs pending manual retrieval).
    - `doc_rpsc_portal` (`rpsc.rajasthan.gov.in/syllabus` — **BLOCKED**: connection timed out after 15s from remote VM).
    - `doc_rspcb_portal` (`environment.rajasthan.gov.in/rpcb` — **BLOCKED**: connection timed out after 15s from remote VM).
- **54 structured syllabus records** across all 8 examination slugs:
  - `ssc_cgl`: 15 (`explicit_syllabus`, citing `Notice_of_adv_cgl_2026.pdf` via SATHEE)
  - `upsc`: 7 (`explicit_syllabus`, verbatim from downloaded Notice `05/2026-CSE` pp. 32–33)
  - `banking`: 10 (3 `explicit_syllabus` from IBPS PDFs + 7 `editorial_classification` from SATHEE IBPS PO)
  - `rpsc`: 3 (`inferred_relevance`, blocked pending RPSC PDF)
  - `rspcb_jee`: 5 (`inferred_relevance`, blocked pending RSPCB PDF)
  - `rpsc_ae_chemical`: 4 (`inferred_relevance`, blocked pending RPSC PDF)
  - `ssc_je`: 6 (`explicit_syllabus`, **no English section**)
  - `scientific_assistant`: 4 (`explicit_syllabus`, **no English section**)
- **84 canonical Word DNA-linked vocabulary & technical terminology candidates** (all `review_status: "pending_review"`):
  - General/Exam English (`exam_english`): 46 (`ssc_cgl`: 18, `banking`: 12, `upsc`: 10, `rpsc`: 6)
  - Technical Terminology (`technical_terminology`): 38 (`rspcb_jee`: 18, `rpsc_ae_chemical`: 10, `ssc_je`: 6, `scientific_assistant`: 4)
- **24 original Vocabist-authored practice questions** (`source_type: "editorial_practice"`, `question_category: "editorial_practice"`, `license_status: "owned"`, `is_official_pyq: false`, `review_status: "pending_review"`).
- **Zero auto-approved items. Zero copyrighted question banks copied. Zero fabricated official PYQs.**

## Learner & Admin Integration
- `GET /api/exams/{slug}/sources` — returns official portal registry (`sources`) plus inspected document provenance (`documents` with SHA-256, page count, publication date, copyright status, change history).
- `GET /api/exams/{slug}/syllabus` — structured syllabus topics with explicit `topic_origin` and `review_status`.
- `GET /api/exams/{slug}/content` — strictly returns human-approved items only, separating `approved_vocabulary`, `approved_technical_terminology`, and `approved_questions`, plus `has_english_section` and pending/research counts.
- `GET /api/exams/{slug}/coverage` — denominator-backed breakdown (official docs acquired, topics by origin, approved vocab vs technical terms, PYQs, pending/research/needs_correction/rejected/archived, `missing_content_areas`).
- `GET /api/admin/exams/review-queue` — admin-only review queue with `summary` grouped by status and exam.
- `GET /api/admin/exams/coverage` — admin-only cross-exam coverage summary across all 8 Indian exams.
- `frontend/app/exam/[slug].tsx` — renders expanded Source Coverage card (with no-English-section notice for `ssc_je`/`scientific_assistant`), Syllabus Topics, Approved-Only Verified Exam Content (honest empty state when awaiting review), and Official Source Provenance.

## Proposed Migration 035 — Live PostgreSQL 17.12 Validation
Validated on a fresh disposable `postgres:17` Docker container (PostgreSQL `17.12`, destroyed on exit) after `001`–`003` and proposed `034`:
- Clean install and `035_functional_check.sql` passed.
- Idempotent re-application passed.
- Duplicate fingerprint rejected (`unique_violation`).
- CHECK constraints passed: AI-generated PYQ blocked, AI-generated approval blocked, restricted-license approval blocked, non-HTTP URL rejected.
- Foreign key integrity passed (`source_id` validation).
- Audit row insertion verified.
- Role-level privilege isolation verified inside transactions: `anon` blocked from `exam_sources` and `exam_content_review_audit_id_seq`; `authenticated` blocked from `exam_content_items` and `exam_content_review_audit`; `service_role` allowed.
- Rollback + reinstall + post-reinstall `035_functional_check.sql` passed.
- **Migration 035 remains proposed and unapplied in staging/production.**

## Remaining Gaps & Owner Actions
1. Human editorial review & approval of the 108 pending items (`84` vocab/technical + `24` practice questions) via admin review workflow — none were auto-approved.
2. Manual download from an India network of blocked Rajasthan portals (`rpsc.rajasthan.gov.in`, `environment.rajasthan.gov.in/rpcb`) and direct SSC PDFs (`Notice_of_adv_cgl_2026.pdf`, `Notice_of_adv_je_2026.pdf`) plus IMD SA PDFs (`20260918_rec_292.pdf`, `20260907_rec_288.pdf`).
3. Owner decision on applying proposed Migrations 033, 034, and 035 to staging/production.
4. No copyrighted PYQ question text is included; acquire explicit licensing before ingesting historical question banks.
