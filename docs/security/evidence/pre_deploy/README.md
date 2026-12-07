# Pre-deployment review evidence

Produced in the reviewer's sandbox (paths inside the scripts point there; adapt them to run elsewhere). Everything ran
against throwaway local databases; nothing touched production.

| File | What it shows |
|---|---|
| `postgrest_real_check_result.txt` | SEC-12 and the new RPC on a real PostgREST 16.7: hostile searches before/after, 40 concurrent calls vs limit 7, anon/authenticated denied |
| `migration_023_compat_result.txt` | old code vs a 023 database, missing-dependency failure leaves nothing behind, new code full suite, rollback on a populated database |
| `live_stack_before_after_migration_result.txt` | uvicorn -> FastAPI (PR) -> PostgREST -> PostgreSQL: migration absent, then applied to the running system |
| `uvicorn_forged_xff_result.txt` | forged `X-Forwarded-For` on a real uvicorn process, old and new flags |
| `reset_link_host_poisoning_result.txt` | R-1: link base URL with and without `PUBLIC_API_URL` |
| `*.py`, `*.sh` | the scripts that produced them |
