# PD-11 — Backup Readiness (Admin 2.0)

- **Status:** **`READY FOR OWNER APPROVAL`** (existing verified backup present; run a fresh backup immediately before applying `045`–`047`)
- **Date:** `2027-01-02`
- **Production changes performed:** None (no backup triggered, no settings changed)

## Available Backup Mechanism

- **Workflow:** `.github/workflows/prod-full-db-backup.yml` (*Production full database backup (manual, READ-ONLY, encrypted)*)
- **Tool:** `backend/tools/full_db_backup.py`
- **Protected environment:** `vocabist-production-db` (required reviewer: `vocabl`)
- **Scope:** Complete `public` schema + all table rows (`users`, `profiles`, `user_sessions`, `user_word_progress`, `analytics_events`, `words`, `exams`, `pronunciation_drills`, `content_audit_log`, etc.) via `pg_dump --format=custom --no-owner --no-privileges`
- **Read-only guarantee:** `REPEATABLE READ READ ONLY` transaction + `pg_dump`
- **Encryption:** GnuPG symmetric AES-256 (`VOCABIST_BACKUP_KEY`) + SHA-256 checksums (`SHA256SUMS`) + decryption verification
- **Automated restore verification:** Restores into a fresh disposable `pgvector/pgvector:pg17` container, checks every table row count, `users.xp`/`profiles.xp` sums, and `increment_user_xp`, `rate_limit_hit`, `award_xp_idempotent` RPC definitions/ACLs

## Latest Verified Backup Evidence

- **GitHub Actions run:** `53162455446` (`main` `bba212f`, approved by `vocabl`, `success`)
- **Artifact:** `vocabist-full-db-backup-53162455446` (`id: 18411311088`)
- **Size:** `20,335,229` bytes
- **Retention / expiry:** 14 days — expires **`2027-01-15T16:05:10Z`** (`expired: false`)
- **Age note:** Captured on `2027-01-01` prior to Migration `031`–`042` apply (`53163388906`). A **fresh** full backup should be triggered immediately before applying `045`–`047`.

## Owner Action Required (Before `045`–`047` Apply)

1. Dispatch **Production full database backup (manual, READ-ONLY, encrypted)** on `main` with:
   - `confirm = create-full-db-backup`
   - `expected_project_sha256 = 37c182885dcecd46c8369e28562a6d4eb99b7e247a03ba376717e16af631065d`
2. Approve the `vocabist-production-db` environment prompt.
3. Record the new run ID and artifact ID before executing PD-12 / production apply.
