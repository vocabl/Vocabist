# PD-11 — Backup Readiness & Restore Verification (Admin 2.0)

- **Status:** **`PASS`**
- **Verified (UTC):** `2027-01-02T09:38:00Z`
- **Production changes performed:** None (read-only verification of Backup #6 artifact and manifest)

## Latest Verified Full Backup (Backup #6)

- **GitHub Actions workflow:** `.github/workflows/prod-full-db-backup.yml` (*Production full database backup (manual, READ-ONLY, encrypted)*)
- **Run ID / number:** [`53278619632`](https://github.com/vocabl/Vocabist/actions/runs/53278619632) (Run **#6**, `success`)
- **Commit / branch:** `f6b128952628bdd3dd8da7d7db44e9a93302721e` (`main`)
- **Project fingerprint:** `37c182885dcecd46c8369e28562a6d4eb99b7e247a03ba376717e16af631065d`
- **Artifact:** `vocabist-full-db-backup-53278619632` (`id: 18457679279`)
- **Format:** `vocabist-full-db-backup/1`
- **Created at:** `2027-01-02T09:34:56.072634+00:00` (uploaded `2027-01-02T09:34:58Z`)
- **Retention / expiry:** 14 days — expires **`2027-01-16T09:34:56Z`** (`expired: false`)
- **Artifact size (zip):** `20,386,558` bytes
- **Artifact SHA-256:** `80dbedc900644c8507e72b09ff135a3163d30697d5d4dcd9fd9f06c2b4b285d9`
- **Encryption:** GPG symmetric AES-256 (`key_id: 47a43934841e`)
- **Inner dump size / SHA-256:** `20,357,414` bytes / `690f1b10ad496fee6281890f15bee4dc71c0bd0d47716e984e8d4d62517a4dbc`
- **`full_backup.tar.gpg` SHA-256:** `fe908de1e2485231383ff10e1c1e269250253b3f4d77840472929a248647b154`
- **`manifest.public.json` SHA-256:** `4c79b05f5c55ff75c6d36773a8bbe4d3d9cc7b9e8665f07710cd95fc20bc4fe2`

## Coverage & Restore Verification (PostgreSQL 17.6)

- **Source / restore target:** PostgreSQL `17.6` → fresh disposable PostgreSQL `17` container
- **Public tables backed up & restored:** **`94 / 94`** (`table_counts_match: true`)
- **Supabase Auth / Storage:** `auth_users_count: 0`, `storage_buckets_count: 0`, `storage_objects_count: 0` (custom auth lives in `public.users`; all app data is in `public`)
- **Extensions captured:** `pg_trgm`, `pgcrypto`, `uuid-ossp`, `vector`
- **Key RPCs verified post-restore:** `award_xp_idempotent`, `increment_user_xp` (`SECURITY DEFINER`, `search_path=pg_catalog`, `postgres` + `service_role` only), `rate_limit_hit`, `record_answer`, `record_session_answer`
- **Migration probes in snapshot:** `001`–`044` all `true`; `045`, `046`, `047` all `false`

## XP Reconciliation (`1,513` → `1,543`)

**Conclusion: NO discrepancy or inconsistency exists.**

Inspecting `manifest.public.json` inside artifact `18457679279` confirms:

| Source | `users` rows | `users.total_xp` | `profiles` rows | `profiles.total_xp` | Match |
|---|---:|---:|---:|---:|---|
| Earlier `2027-01-01` baseline (`53163388906`) | 134 | 1,513 | 108 | 1,513 | Exact |
| Backup #6 prod snapshot (`53278619632`) | 134 | **1,543** | 108 | **1,543** | Exact |
| Backup #6 PG17 restore (`53278619632`) | 134 | **1,543** | 108 | **1,543** | Exact (`xp_summary_match: true`) |

- **Actual delta:** **`+30 XP` identically on BOTH `public.users` and `public.profiles`** between `2027-01-01` and `2027-01-02` (consistent with normal learner activity, e.g. 3 correct answers at `+10 XP`).
- The report of "`profiles` = `1,513`" in the request text does not match the actual signed/checksummed `manifest.public.json` artifact, where both `users.total_xp` and `profiles.total_xp` are **`1,543`**.
- Note: Backup #6 is the required **`backup_run_id = 53278619632`** to pass to `prod-db-045-047.yml` when approved.

## Conclusion

**PD-11: `PASS`.** Current, encrypted, integrity-checked, and PG17 restore-verified full database backup exists (`53278619632`, expires `2027-01-16T09:34:56Z`) covering all 94 `public` tables with exact row-count and XP parity.
