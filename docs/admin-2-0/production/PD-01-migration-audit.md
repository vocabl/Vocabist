# PD-01 — Production Migration Audit (Admin 2.0)

- **Status:** **`PASS`**
- **Audit timestamp (UTC):** `2027-01-02T09:11:16Z`
- **Main commit audited:** `f09b40c221e8f64be6727dbc3cb9de2e9be3c480` (PRs #63 and #64 merged)
- **GitHub Actions live audit run:** [`53276605476`](https://github.com/vocabl/Vocabist/actions/runs/53276605476) (`PD-01 Production Read-Only Migration Audit`, `environment: vocabist-production-db`, `success`)
- **Production project fingerprint:** `37c18288` (`37c182885dcecd46c8369e28562a6d4eb99b7e247a03ba376717e16af631065d`, exact constant-time match)
- **PostgreSQL version:** `17.6`
- **Database role:** `postgres`
- **TLS verified:** `True` (`sslmode=verify-full`, pinned Supabase Root CA bundle)
- **Read-only confirmed / write probe refused:** `True` / `True`
- **Machine-readable artifact:** [`PD-01-migration-audit.json`](./PD-01-migration-audit.json)

> No migrations were applied, repaired, or registered on production during PD-01. Zero production data, schema, roles, or configuration changed.

---

## 1. Live Catalogue Verification Summary

| Scope | Count | Result | Notes |
|---|---|---|---|
| Dependencies (`003`, `004`, `006`, `016`, `017`, `018`) | 6 / 6 | **`APPLIED`** | All prerequisite tables and `user_word_progress.first_mastered_at` present |
| Existing migrations (`025`–`044`) | 20 / 20 | **`APPLIED`** | Includes `025`, `026`, `028` (previously unverified) |
| Migration `041` RLS check (all 5 tables) | 5 / 5 | **`APPLIED`** | `social_profiles`, `communities`, `social_challenges`, `social_notifications`, `social_moderation_audit` all have `relrowsecurity = true` |
| Migration `042` 9-game CHECK constraints | 3 / 3 | **`APPLIED`** | `game_sessions`, `social_challenges`, `game_daily_challenges` include `daily_treasure_hunt` |
| Migration `043` (`increment_user_xp` hardening) | 2 / 2 | **`APPLIED`** | `SECURITY DEFINER`, `search_path=pg_catalog`, `PUBLIC` lacks `EXECUTE` |
| Migration `044` (`xp_award_ledger` + `award_xp_idempotent`) | 3 / 3 | **`APPLIED`** | Table & hardened `SECURITY DEFINER` RPC present |
| Proposed Admin 2.0 objects (`045`–`047`) | 0 / 11 | **ABSENT** | `unexpected_045_047_objects: []` |
| Blockers | 0 | **`PASS`** | `blockers: []` |

---

## 2. Security Review — `postgres` Role Boundary

**Finding (non-blocking for PD-01, recommended hardening):**

The live PD-01 audit authenticated using the privileged `postgres` role via `VOCABIST_PROD_DB_URL`.

- **Actual protection achieved:** The audit tool ran inside `BEGIN TRANSACTION READ ONLY`, confirmed `SHOW transaction_read_only = on`, and verified PostgreSQL refused a `CREATE TEMP TABLE` write probe before running the single catalogue `SELECT` query.
- **Residual risk:** Because `postgres` is a privileged role, it is technically capable of executing `SET TRANSACTION READ WRITE` or opening a separate read-write session outside the audited transaction. Therefore, `transaction_read_only = on` is a **cooperative transaction-level safeguard**, not a hard least-privilege RBAC boundary.
- **Recommended follow-up (requires separate owner approval; NOT executed here):** Provision a dedicated least-privilege read-only role (e.g., `vocabist_audit_ro` with `NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION`, read-only access to catalogue metadata) and store its URL in a separate `AUDIT_DB_URL` secret for future read-only audits.
- **Do not modify production roles without explicit owner approval.**

---

## 3. Conclusion

**PD-01: `PASS`.** All dependencies (`003`, `004`, `006`, `016`, `017`, `018`) and existing migrations (`025`–`044`, including `041` RLS and `043`/`044` XP RPC hardening) are verified **`APPLIED`** against live production (`37c18288`, PG `17.6`), and zero objects from proposed migrations `045`–`047` exist.
