# Verified Indian Exam Content & Syllabus Intelligence (M1.5)

Branch: `feat/m1-verified-indian-exam-content` (based on M1.4 `9657b10dbf43fd0c9a672eb1f6e8680aff4b8df9`).

## Architecture
- **Source registry & workflow:** `backend/indian_exam_content.py` (pure Python, deterministic, zero AI/network calls).
- **Word DNA & FSRS-6 preserved:** Canonical vocabulary lives in `public.words`; FSRS-6 remains the sole review scheduler and `MASTERED` authority.
- **Exam metadata extended:** `backend/exam_intelligence.py` now classifies technical exams (`rspcb_jee`, `rpsc_ae_chemical`, `ssc_je`, `scientific_assistant`) with `vocabulary_kind: "technical_terminology"`.
- **Database (proposed, unapplied):** `backend/migrations/proposed/035_indian_exam_sources_and_review.sql` (+ rollback & verify SQL). Custom-auth RLS (`service_role` only; `anon`/`authenticated` revoked on tables and sequence).

## Official Source Registry Status
Only issuing-authority portal domains have been verified (`ssc.gov.in`, `ibps.in`, `sbi.bank.in`, `upsc.gov.in`, `rpsc.rajasthan.gov.in`, `environment.rajasthan.gov.in`). Detailed syllabus PDFs and PYQ banks remain in `research` (`coverage_label: under_research`) until downloaded, rights-cleared, and approved by a human reviewer. No protected question text is copied.

## APIs
- Learner (authenticated): `GET /api/exams/{slug}/sources`, `GET /api/exams/{slug}/coverage`, and additive `coverage` on `GET /api/exams/{slug}`.
- Admin-only (`Depends(get_current_admin)`): `GET /api/admin/exams/sources`, `POST /api/admin/exams/content/validate`, `POST /api/admin/exams/content/review`.

## Evaluation & Tests
- `python3 backend/tools/eval_indian_exam_content.py`
- `pytest backend/tests/test_indian_exam_content.py`
