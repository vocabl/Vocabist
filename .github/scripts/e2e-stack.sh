#!/usr/bin/env bash
# Throwaway end-to-end backend for CI: PostgreSQL (the workflow's pgvector service) with every
# migration applied, PostgREST behind nginx at /rest/v1 (what supabase-py talks to on a
# Supabase project), and the real API (DB_BACKEND=supabase) on 0.0.0.0:8000.
# Nothing here touches a real Supabase project, Render or a real provider; the database,
# JWT secret and accounts exist only on this runner and are discarded with it.
#
#   e2e-stack.sh up                 # database + PostgREST + API without NVIDIA
#   e2e-stack.sh restart-api [stub|live] # restart the API; "stub" points NVIDIA at the local stub,
#                                  "live" uses NVIDIA_LIVE_API_KEY (the CI key) against NVIDIA itself
#   e2e-stack.sh logs
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORK="${E2E_WORK:-$ROOT/e2e-work}"
PGURL="${E2E_PG_URL:-postgresql://vocabist@127.0.0.1:5432/vocabist_e2e}"
mkdir -p "$WORK"
log() { echo "[e2e-stack] $*"; }

api_env() {
  # shellcheck disable=SC1091
  source "$WORK/env"
  export DB_BACKEND=supabase SUPABASE_URL="http://127.0.0.1:54321" SUPABASE_SERVICE_ROLE_KEY="$E2E_SERVICE_JWT"
  export ADMIN_EMAILS="e2e-admin@example.com,e2e-admin2@example.com" VOCABIST_AI_STATE_DIR="$WORK/ai-state" PYTHONUNBUFFERED=1
  # Admin 2.0 roles fail closed: the throwaway e2e admin (seeded by "up" with this fixed id) is the stack's
  # super_admin. ADMIN_USER_IDS stays unset so the e2e keeps checking that an unverified admin is refused.
  export ADMIN_ROLES="user_e2eadmin0001:super_admin"
  # in-app roles (migration 047) on, so the e2e checks exercise the PostgreSQL role store through PostgREST;
  # user_e2eadmin0002 is a second allowlisted administrator without any role (the target of those checks)
  export ADMIN_IN_APP_ROLES=true
  unset NVIDIA_API_KEY NVIDIA_API_BASE_URL AZURE_SPEECH_KEY AZURE_SPEECH_REGION || true
  if [ "${1:-}" = "stub" ]; then
    export NVIDIA_API_KEY="e2e-stub-key-not-real" NVIDIA_API_BASE_URL="http://127.0.0.1:9911/v1"  # secret-check: allow (local stub, not a key)
  fi
  if [ "${1:-}" = "live" ]; then
    # the repository CI key (NVIDIA_LIVE_API_KEY from the workflow secret); never a production credential
    [ -n "${NVIDIA_LIVE_API_KEY:-}" ] || { log "live mode needs NVIDIA_LIVE_API_KEY"; return 1; }
    export NVIDIA_API_KEY="$NVIDIA_LIVE_API_KEY"
  fi
}

start_api() {
  api_env "${1:-}"
  ( cd "$ROOT/backend" && nohup python -m uvicorn server:app --host 0.0.0.0 --port 8000 --no-access-log \
      > "$WORK/api.log" 2>&1 < /dev/null & echo $! > "$WORK/api.pid" )
  for _ in $(seq 1 90); do
    if curl -sf http://127.0.0.1:8000/readyz >/dev/null; then
      kill -0 "$(cat "$WORK/api.pid")" 2>/dev/null || { tail -40 "$WORK/api.log"; log "the new API process is not running"; return 1; }
      log "API ready (${1:-no NVIDIA}); NVIDIA key set: $([ -n "${NVIDIA_API_KEY:-}" ] && echo yes || echo no)"; return 0
    fi
    sleep 1
  done
  tail -60 "$WORK/api.log"; log "API did not become ready"; return 1
}

stop_api() {
  if [ -f "$WORK/api.pid" ]; then
    pid="$(cat "$WORK/api.pid")"
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 30); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
    kill -9 "$pid" 2>/dev/null || true
    rm -f "$WORK/api.pid"
  fi
  pkill -f "uvicorn server:app" 2>/dev/null || true
  for _ in $(seq 1 30); do curl -s -o /dev/null http://127.0.0.1:8000/healthz || return 0; sleep 1; done
  log "port 8000 still in use"; return 1
}

case "${1:-up}" in
  up)
    psql "${PGURL%/*}/postgres" -v ON_ERROR_STOP=1 -q -c "CREATE DATABASE vocabist_e2e" 2>/dev/null || true
    psql "$PGURL" -v ON_ERROR_STOP=1 -q <<'SQL'
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN CREATE ROLE anon NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN CREATE ROLE service_role NOLOGIN BYPASSRLS; END IF;
END $$;
GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT EXECUTE ON FUNCTIONS TO anon, authenticated, service_role;
SQL
    for f in "$ROOT"/backend/migrations/0[0-2][0-9]_*.sql; do
      case "$(basename "$f")" in 000_*) continue ;; esac
      log "migration $(basename "$f")"
      psql "$PGURL" -v ON_ERROR_STOP=1 -q -f "$f" >/dev/null
    done
    # applied in production through the guarded stages m027 / m029 / apply-xp-043-044 / apply-031-042
    # (030 stays omitted here because deploy-scope-check.yml tests no030 -> with030 -> rolledback)
    for f in \
      027_ai_generation_jobs.sql \
      029_ai_operational_state.sql \
      031_security_and_email_verification.sql \
      032_tts_cache_r2.sql \
      033_adaptive_vocabulary_intelligence.sql \
      034_exam_vocabulary_intelligence.sql \
      035_indian_exam_sources_and_review.sql \
      036_raman_conversations.sql \
      037_vocabist_games.sql \
      038_games_persistence_hardening.sql \
      039_personal_vocabulary_ecosystem.sql \
      040_offline_learning_sync.sql \
      041_social_learning_communities.sql \
      042_games_expansion.sql \
      043_harden_increment_user_xp.sql \
      044_durable_xp_idempotency.sql \
      045_admin_security_foundation.sql \
      046_admin_platform.sql \
      047_admin_roles_and_exam_review.sql; do
      log "migration proposed/$f"
      psql "$PGURL" -v ON_ERROR_STOP=1 -q -f "$ROOT/backend/migrations/proposed/$f" >/dev/null
    done
    # Admin 2.0 bootstrap on this throwaway stack only: the e2e admin account exists before the API starts, with
    # the fixed id that ADMIN_ROLES names, unverified (tests/e2e/api_e2e.py verifies it later). Its password is
    # the throwaway one the e2e scripts already use, read from api_e2e.py so it is not repeated here.
    ADMIN_HASH="$(cd "$ROOT/backend" && python3 - <<'PY'
import ast, re, bcrypt
src = open("tests/e2e/api_e2e.py", encoding="utf-8").read()
acct = ast.literal_eval(re.search(r"^ADMIN = (\{.*\})$", src, re.M).group(1))
print(bcrypt.hashpw(acct["password"].encode(), bcrypt.gensalt(rounds=10)).decode())
PY
)"
    psql "$PGURL" -v ON_ERROR_STOP=1 -q -v h="$ADMIN_HASH" <<'SQL'
INSERT INTO public.users (user_id, email, name, password_hash, email_verified)
VALUES ('user_e2eadmin0001', 'e2e-admin@example.com', 'E2E Admin', :'h', false)
ON CONFLICT (user_id) DO NOTHING;
INSERT INTO public.users (user_id, email, name, password_hash, email_verified)
VALUES ('user_e2eadmin0002', 'e2e-admin2@example.com', 'E2E Admin Two', NULL, true)
ON CONFLICT (user_id) DO NOTHING;
SQL
    SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
    JWT="$(SECRET="$SECRET" python3 - <<'PY'
import base64, hashlib, hmac, json, os, time
b = lambda d: base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).rstrip(b"=")
head, body = b({"alg": "HS256", "typ": "JWT"}), b({"role": "service_role", "iss": "e2e", "exp": int(time.time()) + 86400})
sig = base64.urlsafe_b64encode(hmac.new(os.environ["SECRET"].encode(), head + b"." + body, hashlib.sha256).digest()).rstrip(b"=")
print((head + b"." + body + b"." + sig).decode())
PY
)"
    umask 077
    printf 'E2E_SERVICE_JWT=%s\n' "$JWT" > "$WORK/env"
    docker rm -f e2e-postgrest e2e-gateway >/dev/null 2>&1 || true
    docker run -d --name e2e-postgrest --network host \
      -e PGRST_DB_URI="$PGURL" -e PGRST_DB_SCHEMAS=public -e PGRST_DB_ANON_ROLE=anon \
      -e PGRST_JWT_SECRET="$SECRET" -e PGRST_SERVER_PORT=3000 -e PGRST_DB_MAX_ROWS=1000 \
      postgrest/postgrest:v12.2.3 >/dev/null
    cat > "$WORK/nginx.conf" <<'NGINX'
server {
  listen 54321;
  client_max_body_size 20m;
  location /rest/v1/ { proxy_pass http://127.0.0.1:3000/; proxy_set_header Host $host; }
}
NGINX
    docker run -d --name e2e-gateway --network host -v "$WORK/nginx.conf:/etc/nginx/conf.d/default.conf:ro" \
      nginx:1.27-alpine >/dev/null
    for _ in $(seq 1 60); do
      code="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $JWT" http://127.0.0.1:54321/rest/v1/topics || true)"
      [ "$code" = "200" ] && break; sleep 1
    done
    [ "$code" = "200" ] || { docker logs e2e-postgrest | tail -40; log "PostgREST not reachable ($code)"; exit 1; }
    log "PostgREST ready behind /rest/v1"
    start_api ""
    ;;
  restart-api)
    stop_api
    start_api "${2:-}"
    ;;
  stop)
    stop_api || true
    ;;
  logs)
    tail -200 "$WORK/api.log" || true
    docker logs e2e-postgrest 2>&1 | tail -40 || true
    ;;
  *) echo "usage: $0 up|restart-api [stub]|stop|logs"; exit 2 ;;
esac
