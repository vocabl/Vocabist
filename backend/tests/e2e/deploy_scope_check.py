"""Deployment-scope check for the PR #13 release: the merged code (PR #13 + Track B) against a database WITHOUT
migration 030 (production's schema today), then with 030 applied, then with 030 rolled back.

CI ONLY: runs against the throwaway stack of .github/scripts/e2e-stack.sh on 127.0.0.1 and refuses any other host.
Accounts are throwaway (the stack's e2e admin and one learner). Nothing here can reach production.

    python tests/e2e/deploy_scope_check.py --phase no030 --out DIR/no030.json
    python tests/e2e/deploy_scope_check.py --phase with030 --out DIR/with030.json
    python tests/e2e/deploy_scope_check.py --phase rolledback --out DIR/rolledback.json

Per phase it records the HTTP status of every Track B endpoint (learner and admin, reads and writes), of the existing
endpoints those commits touched (/expressions, the review queue, the admin library), a fingerprint of the words table
(every column but content_collection), the content audit log, the API process memory and the API log's tracebacks.
Exit 1 when an EXISTING endpoint fails, when a Track B endpoint answers 5xx with 030 applied, or when a write
changed the words table or the audit log.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from urllib.parse import urlparse

import httpx

LOCAL = ("127.0.0.1", "localhost", "::1")
API = os.environ.get("E2E_API", "http://127.0.0.1:8000")
DSN = os.environ.get("E2E_PG_URL", "postgresql://vocabist@127.0.0.1:5432/vocabist_e2e")
WORK = os.environ.get("E2E_WORK", "e2e-work")
ADMIN = {"email": "e2e-admin@example.com", "password": "e2e-admin-pass-1", "name": "E2E Admin"}
LEARNER = {"email": "e2e-scope-learner@example.com", "password": "e2e-scope-pass-1", "name": "E2E Scope"}

for u in (API, DSN):
    if (urlparse(u).hostname or "") not in LOCAL:
        sys.exit(f"refusing a non-local target: {urlparse(u).hostname}")


def client(acct):
    c = httpx.Client(base_url=API + "/api", timeout=120)
    c.post("/auth/register", json=acct)
    r = c.post("/auth/login", json={"email": acct["email"], "password": acct["password"]})
    r.raise_for_status()
    c.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return c


def db_state():
    import psycopg2
    conn = psycopg2.connect(DSN)
    conn.autocommit = True
    with conn.cursor() as c:
        c.execute("""SELECT count(*), md5(coalesce(string_agg(concat_ws('|', id, headword, canonical_key, status,
                     provenance, part_of_speech, cefr, simple_definition), ',' ORDER BY id), ''))
                     FROM public.words WHERE provenance IS DISTINCT FROM 'AI_GENERATED'""")
        n, fp = c.fetchone()
        c.execute("SELECT status, count(*) FROM public.words WHERE provenance = 'AI_GENERATED' GROUP BY status")
        ai = {k: v for k, v in c.fetchall()}
        c.execute("SELECT count(*) FROM public.words WHERE status = 'PUBLISHED'")
        published = c.fetchone()[0]
        c.execute("SELECT count(*) FROM public.content_audit_log")
        audit = c.fetchone()[0]
        c.execute("""SELECT to_regclass('public.listening_exercises') IS NOT NULL,
                            to_regclass('public.pronunciation_drills') IS NOT NULL,
                            EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                                    AND table_name = 'words' AND column_name = 'content_collection')""")
        lt, dt, col = c.fetchone()
    conn.close()
    return {"curated_words": n, "curated_fingerprint": fp, "published_words": published, "ai_generated_by_status": ai,
            "content_audit_log_rows": audit, "migration_030": {"listening_exercises": lt, "pronunciation_drills": dt,
                                                               "words.content_collection": col}}


def api_rss_mb():
    try:
        pid = open(os.path.join(WORK, "api.pid")).read().strip()
        for line in open(f"/proc/{pid}/status"):
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        return None


def log_errors():
    try:
        text = open(os.path.join(WORK, "api.log"), encoding="utf-8", errors="replace").read()
    except OSError:
        return {}
    kinds = re.findall(r"^(\w+(?:\.\w+)*(?:Error|Exception)\w*):", text, re.M)
    return {"tracebacks": text.count("Traceback (most recent call last)"),
            "exception_lines": dict(sorted({k: kinds.count(k) for k in set(kinds)}.items())),
            "unavailable_warnings": len(re.findall(r"(listening|drills) unavailable", text))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["no030", "with030", "rolledback"], required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    has030 = a.phase == "with030"
    before = db_state()
    adm, lrn = client(ADMIN), client(LEARNER)
    checks = []

    def rec(group, name, r, ok):
        body = r.text[:200] if r.status_code >= 400 else ""
        checks.append({"group": group, "check": name, "status": r.status_code, "ok": bool(ok), "body": body})
        return r

    # --- existing production endpoints touched by the 36 commits (must work in every phase)
    h = httpx.get(API + "/healthz", timeout=30)
    rec("existing", "GET /healthz", h, h.status_code == 200)
    r = httpx.get(API + "/readyz", timeout=30)
    rec("existing", "GET /readyz database", r, r.status_code == 200 and r.json()["checks"]["database"] is True)
    ex = rec("existing", "GET /expressions", lrn.get("/expressions"), None)
    checks[-1]["ok"] = ex.status_code == 200 and isinstance(ex.json().get("expressions"), list)
    checks[-1]["count"] = len(ex.json().get("expressions") or []) if ex.status_code == 200 else None
    r = rec("existing", "GET /expressions?collection=real_world_english", lrn.get(
        "/expressions", params={"collection": "real_world_english"}), None)
    checks[-1]["ok"] = r.status_code == 200
    for p in ("/comparisons", "/scenarios", "/progress", "/progress/overview"):
        r = lrn.get(p)
        rec("existing", f"GET {p}", r, r.status_code == 200)
    for p, params in (("/admin/vocabulary/review", {"limit": 50}),
                      ("/admin/vocabulary/review", {"limit": 50, "collection": "real_world_english"}),
                      ("/admin/library", {}), ("/admin/ai/routing", {}), ("/admin/ai/jobs", {})):
        r = adm.get(p, params=params)
        rec("existing", f"GET {p} {params or ''}".strip(), r, r.status_code == 200)

    # --- Track B learner endpoints
    for kind in ("listening", "drills"):
        r = lrn.get(f"/{kind}")
        rec("track_b_learner", f"GET /{kind}", r, r.status_code == 200)
        checks[-1]["items"] = len(r.json().get("items") or []) if r.status_code == 200 else None
        checks[-1]["available_flag"] = r.json().get("available") if r.status_code == 200 else None
    for name, call in (("GET /listening/x", lambda: lrn.get("/listening/e2e-missing")),
                       ("GET /listening/x/transcript", lambda: lrn.get("/listening/e2e-missing/transcript")),
                       ("POST /listening/x/check", lambda: lrn.post("/listening/e2e-missing/check", json={"answers": {}})),
                       ("GET /drills/x", lambda: lrn.get("/drills/e2e-missing")),
                       ("POST /drills/x/practised", lambda: lrn.post("/drills/e2e-missing/practised", json={})),
                       ("POST /speaking kind=drill", lambda: lrn.post("/speaking", json={
                           "kind": "drill", "drill_id": "e2e-missing", "part": 0, "audio": "A" * 64,
                           "request_id": "e2e-scope-0001"}))):
        r = call()
        # a missing item is 404 (or 503 when speech assessment is not configured); 5xx without 030 is the finding
        rec("track_b_learner", name, r, r.status_code < 500 or (not has030 and r.status_code == 500)
            or r.status_code == 503)

    # --- Track B admin endpoints
    first = {}
    for kind in ("listening", "drills", "words"):
        r = adm.get(f"/admin/content/{kind}", params={"limit": 1})
        rec("track_b_admin", f"GET /admin/content/{kind}", r, r.status_code == 200)
        if r.status_code == 200:
            js = r.json()
            items = js.get("items") or []
            checks[-1]["total"] = js.get("total")
            checks[-1]["storage_flag"] = js.get("storage")
            checks[-1]["first_status"] = items[0].get("status") if items else None
            first[kind] = items[0].get("id") if items else None
    for kind in ("listening", "drills"):
        iid = first.get(kind)
        if not iid:
            continue
        r = adm.get(f"/admin/content/{kind}/{iid}")
        rec("track_b_admin", f"GET /admin/content/{kind}/<draft>", r, r.status_code == 200)
        # a draft that was never imported has no stored row: publish/reject must refuse (404/409), never write
        for action, body in (("publish", {"reviewed": True}), ("reject", {"reason": "e2e scope check"})):
            r = adm.post(f"/admin/content/{kind}/{iid}/{action}", json=body)
            rec("track_b_admin", f"POST /admin/content/{kind}/<draft>/{action}", r,
                r.status_code in (404, 409, 422) or (not has030 and r.status_code == 500))
        r = adm.post(f"/admin/content/{kind}/bulk-status", json={"ids": [iid], "action": "reject", "confirm": 1,
                                                                 "reason": "e2e scope check"})
        rec("track_b_admin", f"POST /admin/content/{kind}/bulk-status", r,
            r.status_code < 500 or (not has030 and r.status_code == 500))
        checks[-1]["result"] = {k: len(v) for k, v in r.json().items() if isinstance(v, list)} \
            if r.status_code == 200 else None
    r = adm.post("/admin/content/words/first/publish", json={"reviewed": True})
    rec("track_b_admin", "POST /admin/content/words/<id>/publish (words are reviewed in the queue)", r,
        r.status_code in (404, 409, 422))

    after = db_state()
    unchanged = {k: before[k] == after[k] for k in ("curated_fingerprint", "content_audit_log_rows",
                                                     "published_words", "ai_generated_by_status")}
    existing_ok = all(c["ok"] for c in checks if c["group"] == "existing")
    track_b_ok = all(c["ok"] for c in checks if c["group"] != "existing")
    out = {"phase": a.phase, "db_before": before, "db_after": after, "writes_changed_nothing": unchanged,
           "api_rss_mb": api_rss_mb(), "api_log": log_errors(), "existing_ok": existing_ok,
           "track_b_ok": track_b_ok, "track_b_5xx": [c["check"] for c in checks
                                                     if c["group"] != "existing" and c["status"] >= 500],
           "checks": checks}
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(out, open(a.out, "w"), indent=1, default=str)
    for c in checks:
        print(f"{'PASS' if c['ok'] else 'FAIL'} [{c['group']}] {c['check']}: {c['status']}")
    print(json.dumps({k: v for k, v in out.items() if k != "checks"}, indent=1, default=str))
    return 0 if existing_ok and track_b_ok and all(unchanged.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
