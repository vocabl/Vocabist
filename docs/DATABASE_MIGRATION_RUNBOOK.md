# Database migration runbook (existing Supabase project)

This runbook brings the project behind `vocabist-api-staging` up to migration 024 safely.
The project is labelled PRODUCTION, and this runbook treats it as production. Afterwards it
separates staging from production.

**Nothing in this runbook has been run.** Every stage marked **🔒 AUTHORIZATION** needs your
explicit go-ahead. You run it yourself, from your machine. No stage may be skipped. If any
result differs from "Expected", stop and send the output.

Before you start:

- **Tools:**
  - `psql` and `pg_dump`, version 15 or newer, and no older than the server (the audit,
    section 0, shows the server version);
  - Python 3.10+;
  - this repository at `main`.
- **Connection:**
  - Supabase Dashboard → Connect → **Session pooler**: host `aws-0-<region>.pooler.supabase.com`,
    port `5432`, user `postgres.<ref>`, database `postgres`;
  - the database password from your password manager.
- **Secrets stay in environment variables or hidden prompts.** Never paste them into a
  command line, a file in the repository, a chat or a ticket.

Shell set-up, used by every stage below:

**bash**:

```bash
cd /path/to/Vocabist
export PGHOST='aws-0-<region>.pooler.supabase.com' PGPORT=5432 PGUSER='postgres.<ref>' PGDATABASE=postgres PGSSLMODE=require
read -rs -p 'DB password: ' PGPASSWORD; export PGPASSWORD; echo
W=~/vocabist-migration-$(date -u +%Y%m%d); mkdir -p "$W"       # outside the repository
audit() {  # read-only: session guard + the script's own READ ONLY transaction
  PGOPTIONS='-c default_transaction_read_only=on' psql -X -v ON_ERROR_STOP=1 -f backend/migrations/staging_audit.sql > "$W/$1.txt" &&
  python backend/tools/classify_migrations.py "$W/$1.txt" | tee "$W/$1-classified.txt"
}
```

**PowerShell** (Windows PowerShell 5.1 or PowerShell 7):

```powershell
Set-Location C:\path\to\Vocabist
$env:VOCABIST_AUDIT_HOST = 'aws-0-<region>.pooler.supabase.com'
$env:VOCABIST_AUDIT_USER = 'postgres.<ref>'
# VOCABIST_AUDIT_PASSWORD unset -> the runner asks with hidden input each time
$W = Join-Path $HOME ('vocabist-migration-' + (Get-Date).ToUniversalTime().ToString('yyyyMMdd'))
New-Item -ItemType Directory -Force $W | Out-Null
function Invoke-Audit([string]$Name) {
  .\backend\migrations\run_staging_audit.ps1 -OutFile (Join-Path $W "$Name.txt") | Tee-Object (Join-Path $W "$Name-classified.txt")
}
# For the stages that WRITE (5 and 7), psql needs the same settings as PG* variables:
function Set-PgSession {
  $sec = Read-Host -AsSecureString 'DB password'
  $b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
  try { $env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
  $env:PGHOST = $env:VOCABIST_AUDIT_HOST; $env:PGPORT = '5432'; $env:PGUSER = $env:VOCABIST_AUDIT_USER
  $env:PGDATABASE = 'postgres'; $env:PGSSLMODE = 'require'
}
function Clear-PgSession { 'PGPASSWORD','PGHOST','PGPORT','PGUSER','PGDATABASE','PGSSLMODE' | ForEach-Object { Remove-Item "Env:$_" -ErrorAction SilentlyContinue } }
```

## Stage 1: Confirm deployment and identity (read-only, no database connection)

1. Render → `vocabist-api-staging` → Events. **Expected:** "Deploy live" for `f392cb9`.
2. Probe the endpoints (`docs/SUPABASE_EXISTING_DATABASE_RECONCILIATION.md` §A).
   **Expected:** `/healthz` 200, `/readyz` 200, `/api/` 200, `/api/auth/providers` 200,
   `/api/capabilities` **401** (by design without a token).
3. Render → Environment. The `SUPABASE_URL` host is `<ref>.supabase.co`. Supabase → Project
   Settings → General must show the same project ID.
4. In the app:
   - sign in;
   - answer one practice question;
   - change Settings → Time format.

   Note which of these fail. This is the learner-facing symptom of missing migrations.

## Stage 2: 🔒 AUTHORIZATION A (read-only connection to production): audit

```bash
audit 01-before
```

```powershell
Invoke-Audit '01-before'
```

**Expected:**

- The output ends with a classification table and a plan.
- Section 0 shows `read_only_transaction | on`.
- Section 3 row counts match what you know (`analytics_events` about 852, `articles` 4, …).

A mismatch means a different project. **Stop** in that case.

Keep `01-before.txt`. It contains counts, names and digests, no row content.

## Stage 3: 🔒 AUTHORIZATION B (read-only, larger load): backup and restore test

Follow `docs/SUPABASE_BACKUP_AND_RECOVERY.md`, "Taking a logical backup" and "Proving the
backup restores".

**Expected:**

- the dump files and their SHA-256 values in `$W`;
- a local restore whose audit shows the same section 3 counts and the same `fp|` lines as
  `01-before.txt`.

**No backup that restores means no stage 5.**

## Stage 4: Review the plan (no connection)

Read `01-before-classified.txt`.

| The plan says | Meaning | Next |
|---|---|---|
| `Apply in this order, each in one transaction: 010, 011, …` | every listed migration is C; 001–009 are A; no data pre-check fails | send it to the reviewer; stage 5 |
| `STOP … NNN is B` | some objects of NNN exist, some do not | do not re-run blindly. Send the output. The usual cause is a file pasted only partly into the SQL editor |
| `STOP … NNN is D` | an object exists with another definition (hand edit, other version) | send the output; decide per object |
| `STOP … would stop on existing data` | 013/014 would refuse existing duplicates | decide which rows to keep (the migration's message names the query), then audit again |
| `STOP … baseline 001-009 not fully present` | the base schema itself differs | send the output; nothing is applied on top of an unknown base |
| `STOP … applied out of order` | a later migration exists without its dependency | send the output |

020 is never in the list. It has its own stage (7).

## Stage 5: 🔒 AUTHORIZATION C (WRITES to production): apply the listed migrations

Requirements:

- the backup from stage 3 is from **today**;
- the plan from stage 4 has been reviewed.

Use a quiet hour. The migrations take short locks on `analytics_events`,
`user_word_progress`, `words` and `articles`. On this data size each one takes seconds.

Replace the list with **exactly** the plan's list:

```bash
for n in 010 011 012 013 014 015 016 017 018 019 021 022 023 024; do     # <- the plan's list
  echo "== $n"
  if ! psql -1 -X -v ON_ERROR_STOP=1 -f backend/migrations/${n}_*.sql > "$W/apply-$n.log" 2>&1; then
    echo "STOPPED at $n (that file was rolled back); see $W/apply-$n.log"; break
  fi
done
psql -X -c "NOTIFY pgrst, 'reload schema';"
```

```powershell
Set-PgSession
foreach ($n in '010','011','012','013','014','015','016','017','018','019','021','022','023','024') {   # <- the plan's list
  $f = (Get-ChildItem "backend\migrations\${n}_*.sql").FullName
  "== $n"; psql -1 -X -v ON_ERROR_STOP=1 -f $f *> (Join-Path $W "apply-$n.log")
  if ($LASTEXITCODE -ne 0) { "STOPPED at $n (rolled back); see apply-$n.log"; break }
}
psql -X -c "NOTIFY pgrst, 'reload schema';"
Clear-PgSession
```

- `-1` runs each file in a single transaction. A failure rolls that file back completely,
  and the loop stops.
- The files' guards refuse a migration whose dependency is missing.
- CI applies every file twice and from a partial state on each backend change.
- **Expected:** every log ends without `ERROR`. `NOTICE … already exists, skipping` lines
  are normal.

**If it stops:**

1. Nothing of that file was applied. The earlier files were applied, and they are
   consistent.
2. Run stage 6's audit.
3. Send the log.

Do not edit migration files to make them pass.

## Stage 6: Verify (read-only)

```bash
audit 02-after
```

```powershell
Invoke-Audit '02-after'
```

**Expected:**

- 001–019 and 021–024 **A**.
- 020 B or C. 020 is not applied yet; B is normal, because the API re-hashes a raw row
  when it is used.
- The plan says "Apply in this order, each in one transaction: nothing".

**Then, in the app:**

- practice answer saved;
- session completes with XP;
- Settings → Time format saves;
- Smart Review opens.

The Render logs must show no `PGRST202` or `PGRST204`.

## Stage 7: 🔒 AUTHORIZATION D (irreversible data change): migration 020

Only when all of these hold:

- Stage 1 showed that `f392cb9` is deployed. `f392cb9` includes session hashing
  (`backend/session_tokens.py`).
- `GET /api/auth/me` with an **existing** session returns 200. Check it in the app: an
  account that was signed in before today still opens without a new sign-in.
- Nobody plans to roll the API back past session hashing. After 020 that would sign
  everyone out.

```bash
psql -1 -X -v ON_ERROR_STOP=1 -f backend/migrations/020_hash_session_tokens.sql > "$W/apply-020.log" 2>&1 || echo "STOPPED: see $W/apply-020.log"
audit 03-after-020          # expected: 020 A (raw = 0); everything else unchanged
```

```powershell
Set-PgSession
psql -1 -X -v ON_ERROR_STOP=1 -f backend\migrations\020_hash_session_tokens.sql *> (Join-Path $W 'apply-020.log')
Clear-PgSession
Invoke-Audit '03-after-020'
```

**Rollback:** none. Hashes cannot be turned back into tokens. Restoring the stage 3 dump of
`user_sessions` would restore the raw tokens, which is not advised.

## Stage 8: 🔒 AUTHORIZATION E (new billable resources): create the staging project

Follow `docs/STAGING_ENVIRONMENT_SEPARATION.md`, "Creating staging", steps 1–3:

1. Create the Supabase project.
2. Apply 001–024 with `psql -1` and audit it. Expected: all A except 020 E.
3. Copy the content tables (read-only on production), or seed.

## Stage 9: 🔒 AUTHORIZATION F (new Render service): staging API

Follow `docs/STAGING_ENVIRONMENT_SEPARATION.md` steps 4–6:

1. Create a new Render service with the staging environment values.
2. Verify it: health checks, `api_e2e.py`, audit.
3. Build a debug app against it.

Do not touch `vocabist-api-staging` or `render.yaml`.

## Stage 10: 🔒 AUTHORIZATION G (process change): from now on

- Every new migration goes to staging first:
  1. audit;
  2. apply with `psql -1`;
  3. audit;
  4. app checks.
- Only then does it go to production: stages 2, 3, 5 and 6 of this runbook.
- Keep each `*-before.txt` and `*-after.txt` audit in `$W`. Until the Supabase CLI is
  adopted, they are the migration history (reconciliation §E).
- Optional:
  - adopt the Supabase CLI history, marking only verified-A migrations
    (`supabase migration repair --status applied`);
  - rename services and projects to their true roles once nothing depends on the old names.
- Update `docs/RENDER.md` so that `vocabist-api-staging` is documented as the production
  API.

## Stop conditions (any stage)

- The audit shows a project you did not expect (row counts, database name).
- Any class other than the one expected at that stage.
- Any `ERROR` in an apply log.
- No backup from today that restores.
- Any doubt about which API version is deployed, before stage 7.
