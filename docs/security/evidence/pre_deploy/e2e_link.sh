#!/bin/bash
PY=/projects/sandbox/audit-work/v/bin/python
try() { # label wt flags... (env passed through)
  label=$1; wt=$2; shift 2; rm -f /tmp/e2e_link.txt
  WT=$wt PYTHONDONTWRITEBYTECODE=1 $PY -c "
import sys; sys.argv=['uvicorn','e2e_link:server.app','--app-dir','/projects/sandbox/audit-work','--port','18098','--host','127.0.0.1','--no-access-log']+sys.argv[1:]
import runpy; runpy.run_module('uvicorn', run_name='__main__')" "$@" >/tmp/e2e2.log 2>&1 &
  pid=$!; for i in $(seq 1 40); do curl -s -o /dev/null http://127.0.0.1:18098/healthz && break; sleep 0.5; done
  curl -s -o /dev/null -X POST http://127.0.0.1:18098/api/auth/password-reset/request -H 'Content-Type: application/json' -H 'Host: evil.example' -H 'X-Forwarded-Proto: https' -d '{"email":"victim@example.org"}'
  sleep 1.5; echo "$label -> $(cat /tmp/e2e_link.txt 2>/dev/null || echo '(no email captured)')"; kill $pid 2>/dev/null; wait $pid 2>/dev/null
}
unset PUBLIC_API_URL PASSWORD_RESET_URL_BASE
try "main flags, env UNSET    " /projects/sandbox/audit-work/wt_main/backend --proxy-headers --forwarded-allow-ips='*'
try "PR flags,   env UNSET    " /projects/sandbox/audit-work/wt_pr/backend --no-proxy-headers
PUBLIC_API_URL=https://api.example.org try "PR flags,   PUBLIC_API_URL set" /projects/sandbox/audit-work/wt_pr/backend --no-proxy-headers
