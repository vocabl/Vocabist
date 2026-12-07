#!/bin/bash
cd /projects/sandbox/audit-work/wt_pr/backend
PY=/projects/sandbox/audit-work/v/bin/python
$PY -m uvicorn --help | grep -c "no-proxy-headers" | sed 's/^/uvicorn supports --no-proxy-headers: /'
run() { # $1 = label, rest = uvicorn flags
  label=$1; shift
  RL_LOGIN_FAIL_IP=3/900 PYTHONDONTWRITEBYTECODE=1 $PY -c "
import sys; sys.argv=['uvicorn','e2e_launch:server.app','--app-dir','/projects/sandbox/audit-work','--port','18099','--host','127.0.0.1','--no-access-log']+sys.argv[1:]
sys.path.insert(0,'/projects/sandbox/audit-work')
import runpy; runpy.run_module('uvicorn', run_name='__main__')
" "$@" >/tmp/e2e.log 2>&1 &
  pid=$!
  for i in $(seq 1 40); do curl -s -o /dev/null http://127.0.0.1:18099/healthz && break; sleep 0.5; done
  codes=""
  for i in 1 2 3 4 5 6; do
    c=$(curl -s -o /dev/null -w "%{http_code}" -X POST http://127.0.0.1:18099/api/auth/login -H 'Content-Type: application/json' -H "X-Forwarded-For: 10.9.$i.$i, 203.0.113.7" -d "{\"email\":\"victim$i@example.org\",\"password\":\"wrong-password-1\"}")
    codes="$codes $c"
  done
  echo "$label -> login statuses with a different forged leftmost IP each time:$codes"
  kill $pid 2>/dev/null; wait $pid 2>/dev/null
}
run "OLD flags (--proxy-headers --forwarded-allow-ips=*) + OLD behaviour of taking uvicorn's client" --proxy-headers --forwarded-allow-ips='*'
run "NEW flag (--no-proxy-headers)" --no-proxy-headers
