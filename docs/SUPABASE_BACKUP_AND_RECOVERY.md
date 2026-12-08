# Supabase backup and recovery

**Status: no backup exists, and none was created by this work.** The Dashboard shows "Last
backup: No backups". Nothing in this document has been run against the live project. Taking
a backup is runbook stage 2 (`docs/DATABASE_MIGRATION_RUNBOOK.md`). It needs your
authorization, and you run it yourself.

## What a backup must cover

| Data | Where | Covered by `pg_dump` of `postgres` |
|---|---|---|
| Learner accounts, sessions, profiles, progress, XP, analytics, content | `public` schema | yes |
| Supabase Auth users | `auth` schema | yes, if included. The API does not use it (own `users` table); section 11 of the audit counts its rows |
| Storage metadata | `storage.buckets`, `storage.objects` | metadata only |
| **Storage files** | Supabase Storage (S3) | **no.** Download them separately if the audit shows any objects (section 10). The API keeps TTS audio in `tts_cache` (a table), not in Storage |
| Settings: API keys, auth providers, network restrictions, project config | Dashboard | no. Record them by hand (names only, never values, in a document) |
| Render environment variables | Render Dashboard | no. List the names (`docs/STAGING_ENVIRONMENT_SEPARATION.md`) |

## Plan-dependent options (check your project)

These points are from Supabase's documentation as of this writing. This environment could
not re-check them online, so confirm them on the project's Database → Backups page and on
supabase.com/pricing before relying on them.

- **Free plan:** no downloadable daily backups. "No backups" on the Dashboard is consistent
  with this. A logical dump that you take yourself is the only backup.
- **Pro and higher:** daily backups, kept for a plan-dependent number of days, restorable
  from the Dashboard. Point-in-time recovery is a paid add-on.
- Restoring a Dashboard backup **replaces the whole project database**, so it is not a way
  to undo a single migration. For a single migration, use the transaction (`psql -1`) and
  the before/after audit.

## Taking a logical backup (stage 2, needs authorization)

Requirements:

- `pg_dump` at the server's major version or newer. The audit, section 0, shows
  `server_version`; new Supabase projects run PostgreSQL 17.
- A connection with session semantics: Dashboard → Connect → **Session pooler** (port 5432,
  user `postgres.<ref>`), or the direct connection `db.<ref>.supabase.co:5432`. The direct
  connection is IPv6-only unless the IPv4 add-on is enabled. Do not use the transaction
  pooler (port 6543) for `pg_dump`.

**bash**:

```bash
read -rs -p 'DB password: ' PGPASSWORD; export PGPASSWORD; echo
export PGHOST='aws-0-<region>.pooler.supabase.com' PGPORT=5432 PGUSER='postgres.<ref>' PGDATABASE=postgres PGSSLMODE=require
mkdir -p ~/vocabist-backups && cd ~/vocabist-backups
F=vocabist-$(date -u +%Y%m%dT%H%MZ)
pg_dump -Fc --no-owner --no-privileges -n public -f "$F-public.dump"          # what the API uses
pg_dump -Fc --no-owner --no-privileges -f "$F-full.dump"                     # everything you may read
pg_dump --schema-only -n public -f "$F-public-schema.sql"                    # readable schema
sha256sum "$F"-* > "$F.sha256"
pg_restore --list "$F-public.dump" | grep -c 'TABLE DATA'                    # > 0: the file is readable
unset PGPASSWORD
```

**PowerShell**:

```powershell
$sec = Read-Host -AsSecureString 'DB password'
$env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
$env:PGHOST = 'aws-0-<region>.pooler.supabase.com'; $env:PGPORT = '5432'; $env:PGUSER = 'postgres.<ref>'
$env:PGDATABASE = 'postgres'; $env:PGSSLMODE = 'require'
$dir = Join-Path $HOME 'vocabist-backups'; New-Item -ItemType Directory -Force $dir | Out-Null; Set-Location $dir
$F = 'vocabist-' + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmZ')
pg_dump -Fc --no-owner --no-privileges -n public -f "$F-public.dump"
pg_dump -Fc --no-owner --no-privileges -f "$F-full.dump"
pg_dump --schema-only -n public -f "$F-public-schema.sql"
Get-FileHash -Algorithm SHA256 "$F-*" | Format-Table -AutoSize | Out-File "$F.sha256.txt"
(pg_restore --list "$F-public.dump" | Select-String 'TABLE DATA').Count
Remove-Item Env:PGPASSWORD
```

Notes:

- The full dump may print permission warnings for Supabase-owned schemas. The `public` dump
  is the one that matters for Vocabist.
- Keep the files **outside the repository**. Store them encrypted, for example in a password
  manager's file vault or on an encrypted disk. They contain learners' email addresses and
  password hashes.
- Taking a dump is read-only for the database, but it is load. On a small project it takes
  seconds.

## Proving the backup restores (stage 2, local only)

A backup counts only once it has been restored. Restore it into a **disposable local
PostgreSQL**, never into Supabase:

```bash
docker run -d --name vocabist-restore -e POSTGRES_PASSWORD=local -p 55432:5432 pgvector/pgvector:pg17
sleep 5
export PGPASSWORD=local
psql -h localhost -p 55432 -U postgres -c "CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN BYPASSRLS;"
# create vector and pg_trgm in the SAME schema the live audit shows in section 2 (public or extensions):
psql -h localhost -p 55432 -U postgres -c "CREATE SCHEMA IF NOT EXISTS extensions; CREATE EXTENSION IF NOT EXISTS vector SCHEMA extensions; CREATE EXTENSION IF NOT EXISTS pg_trgm SCHEMA extensions;"
pg_restore -h localhost -p 55432 -U postgres -d postgres --no-owner --no-privileges "$F-public.dump"
# expected noise: 'schema "public" already exists'. Any other error means the restore is incomplete.
psql -h localhost -p 55432 -U postgres -X -f backend/migrations/staging_audit.sql > restored-audit.txt
python backend/tools/classify_migrations.py restored-audit.txt
```

Compare `restored-audit.txt` with the live audit. Section 3 row counts and every `fp|` line
must be the same. Ignore `fp|meta|server_version_num` if the versions differ. When finished,
run `docker rm -f vocabist-restore`.

## Recovery options, from least to most drastic

1. **A migration failed.** Nothing to recover. Each file runs with `psql -1`, so a failure
   rolls the whole file back. Re-run the audit to confirm.
2. **A migration succeeded but must be undone.** Each file's header has a "Rollback" line,
   and most are additive (drop the new objects). **020 cannot be undone.** Hashes cannot be
   turned back into tokens; roll forward instead.
3. **Data was damaged.** Restore the affected tables from the `-public.dump` into a scratch
   schema or a local database, and copy the rows back selectively.
4. **Everything is lost.** On Pro or higher, use a Dashboard restore. Otherwise, create a
   project and `pg_restore` the dump into it (`docs/STAGING_ENVIRONMENT_SEPARATION.md`
   explains how to create and configure a project). Then repoint Render.

## Before any change to the live database

- [ ] A dump from **today**, with its SHA-256 recorded.
- [ ] The dump restored locally, and its audit matching the live audit.
- [ ] The live audit (before) saved next to it.
- [ ] Storage objects downloaded, if section 10 shows any.
