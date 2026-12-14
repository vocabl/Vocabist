"""Controlled vocabulary-generation validation for PR #13 (docs/ai/VOCABULARY_GENERATION_VALIDATION.md).

Runs ONLY against the throwaway CI stack of .github/scripts/e2e-stack.sh: PostgreSQL + PostgREST + the real API
(DB_BACKEND=supabase, migrations 001-029, durable job store and AI state in that database) on 127.0.0.1, with the
repository CI NVIDIA key. Refuses any other API or database host. Nothing here can reach production.

  seed      insert a representative full-size bank: the 767 headwords (with level and part of speech) of the
            committed calibration population (tests/fixtures/embedding_calibration_v2_full/population.json) plus the
            293 repository entries, as PUBLISHED words (no customer data; no definitions needed for duplicate checks)
  checks    Bolt quarantine through the real admin API and the real router: routing view, admin override refused,
            preferred model refused, a legacy override with Bolt first written straight into ai_settings and a
            small live job run on it (no Bolt call may appear), other tasks keep their Bolt chains
  run       live jobs for the requested targets through the real admin API, polled to a terminal status and resumed
            while the engine reports a resumable limit; per run: counts, duplicates, batches, failures, tokens,
            times, stop reason; then database-side checks (no duplicate words, every saved word is the job's) and
            token reconciliation of every job against ai_usage_events
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse


BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

LOCAL = ("127.0.0.1", "localhost", "::1")
ADMIN = {"email": "e2e-admin@example.com", "password": "e2e-admin-pass-1", "name": "E2E Admin"}   # throwaway account
RESUMABLE = {"batch_limit", "time_limit", "candidate_budget_exhausted", "provider_unavailable", "interrupted",
             "token_budget_exhausted"}
POPULATION = os.path.join(BACKEND, "tests", "fixtures", "embedding_calibration_v2_full", "population.json")


class Refused(Exception):
    pass


def local(url: str) -> str:
    if (urlparse(url).hostname or "") not in LOCAL:
        raise Refused(f"refusing a non-local target: {urlparse(url).hostname}")
    return url


def connect(dsn: str):
    import psycopg2
    c = psycopg2.connect(local(dsn))
    c.autocommit = True
    return c


# --------------------------------------------------------------------------- seed
def bank_rows() -> List[Dict[str, Any]]:
    import content_batches as cb
    import retrieval_quality_experiment as RQE
    from vocab_schema import canonical_id, normalize_headword
    rows: Dict[str, Dict[str, Any]] = {}
    corpus = RQE.load_corpus() + [dict(w, canonical_key=normalize_headword(w.get("headword")))
                                  for w in cb.EXPRESSIONS_P7]
    for w in corpus:
        k = w["canonical_key"]
        if not k or k in rows:
            continue
        rows[k] = {"id": canonical_id(k), "headword": k, "pos": w.get("part_of_speech"), "cefr": w.get("cefr"),
                   "definition": w.get("simple_definition")}
    for p in json.load(open(POPULATION, encoding="utf-8")):
        k = normalize_headword(str(p["id"]).replace("-", " "))
        if k and k not in rows:
            pos = p.get("pos") if p.get("pos") in ("noun", "verb", "adjective", "adverb") else None
            rows[k] = {"id": canonical_id(k), "headword": k, "pos": pos, "cefr": p.get("cefr"), "definition": None}
    return list(rows.values())


def seed(conn) -> Dict[str, Any]:
    with conn.cursor() as c:
        c.execute("SELECT count(*) FROM public.words")
        before = c.fetchone()[0]
        n = 0
        for r in bank_rows():
            c.execute("INSERT INTO public.words (id, headword, canonical_key, part_of_speech, cefr, simple_definition, "
                      "status, provenance) VALUES (%s, %s, %s, %s, %s, %s, 'PUBLISHED', 'CURATED') "
                      "ON CONFLICT DO NOTHING", (r["id"], r["headword"], r["headword"], r["pos"], r["cefr"],
                                                 r["definition"]))
            n += c.rowcount
        c.execute("SELECT count(*), count(*) FILTER (WHERE status = 'PUBLISHED') FROM public.words")
        total, published = c.fetchone()
        c.execute("SELECT cefr, count(*) FROM public.words GROUP BY cefr ORDER BY cefr")
        by_cefr = {str(k): v for k, v in c.fetchall()}
    return {"before": before, "inserted": n, "total": total, "published": published, "by_cefr": by_cefr}


# --------------------------------------------------------------------------- API client
class Api:
    def __init__(self, base: str):
        import httpx
        self.c = httpx.Client(base_url=local(base).rstrip("/") + "/api", timeout=180)
        self.h: Dict[str, str] = {}

    def login(self):
        self.c.post("/auth/register", json=ADMIN)
        r = self.c.post("/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]})
        r.raise_for_status()
        self.h = {"Authorization": f"Bearer {r.json()['token']}"}
        assert self.get("/admin/ai/routing").status_code == 200, "the throwaway account is not an admin"

    def get(self, p, **kw):
        return self.c.get(p, headers=self.h, **kw)

    def post(self, p, json=None, **kw):
        return self.c.post(p, headers=self.h, json=json, **kw)

    def put(self, p, json=None):
        return self.c.put(p, headers=self.h, json=json)


def wait(api: Api, job_id: str, deadline: float, poll: float = 10.0) -> Dict[str, Any]:
    while True:
        j = api.get(f"/admin/ai/jobs/{job_id}").json()
        if j.get("status") in ("COMPLETED", "PARTIAL", "FAILED", "CANCELLED"):
            return j
        if time.time() > deadline:
            api.post(f"/admin/ai/jobs/{job_id}/cancel")
            time.sleep(poll)
            return api.get(f"/admin/ai/jobs/{job_id}").json()
        time.sleep(poll)


KEEP = ("id", "status", "stop_reason", "stop_detail", "requested_count", "valid_count", "generated_count",
        "duplicate_count", "duplicate_breakdown", "invalid_count", "surplus_count", "batches", "failed_batches",
        "retry_count", "resume_count", "model_calls", "models_used", "fallback_batches", "tokens", "excluded_models",
        "created_at", "started_at", "completed_at", "updated_at", "last_error", "log", "params")


def snap(j: Dict[str, Any]) -> Dict[str, Any]:
    return {k: j.get(k) for k in KEEP}


def run_job(api: Api, params: Dict[str, Any], max_run_s: float, max_resumes: int) -> Dict[str, Any]:
    r = api.post("/admin/ai/jobs", params)
    r.raise_for_status()
    job_id = r.json()["id"]
    runs = []
    t0 = time.time()
    while True:
        rs = time.time()
        j = wait(api, job_id, rs + max_run_s)
        runs.append({"seconds": round(time.time() - rs, 1), **snap(j)})
        if j["status"] != "PARTIAL" or j.get("stop_reason") not in RESUMABLE or len(runs) > max_resumes:
            break
        rr = api.post(f"/admin/ai/jobs/{job_id}/resume", {})
        if rr.status_code != 200:
            runs[-1]["resume_refused"] = rr.text[:300]
            break
    return {"job_id": job_id, "params": params, "runs": runs, "final": runs[-1], "seconds": round(time.time() - t0, 1)}


# --------------------------------------------------------------------------- database checks
def db_checks(conn, jobs: List[Dict[str, Any]], bank_ids: set) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    with conn.cursor() as c:
        c.execute("SELECT canonical_key, count(*) FROM public.words GROUP BY canonical_key HAVING count(*) > 1")
        out["duplicate_canonical_keys"] = c.fetchall()
        c.execute("SELECT id FROM public.words WHERE provenance = 'AI_GENERATED'")
        generated = {r[0] for r in c.fetchall()}
        c.execute("SELECT count(*) FROM public.words WHERE provenance = 'AI_GENERATED' AND status <> 'REVIEW'")
        out["generated_not_in_review"] = c.fetchone()[0]
        claimed: List[str] = []
        out["generated_words"] = len(generated)
        per_job = {}
        for j in jobs:
            c.execute("SELECT job->'word_ids' FROM public.ai_generation_jobs WHERE id = %s", (j["job_id"],))
            row = c.fetchone()
            ids = list((row[0] if row else None) or [])
            per_job[j["job_id"]] = {"word_ids": len(ids), "unique": len(set(ids)),
                                    "all_saved_as_ai_generated": set(ids) <= generated,
                                    "overlap_with_seeded_bank": len(set(ids) & bank_ids),
                                    "valid_count": j["final"].get("valid_count")}
            claimed += ids
        out["per_job"] = per_job
        out["words_claimed_by_two_jobs"] = len(claimed) - len(set(claimed))
        out["ai_words_not_claimed_by_any_job"] = len(generated - set(claimed))
    return out


def reconcile(conn, job_id: str, job_tokens: Dict[str, Any]) -> Dict[str, Any]:
    with conn.cursor() as c:
        c.execute("""SELECT count(*),
                            count(*) FILTER (WHERE success),
                            coalesce(sum((event->>'total_tokens')::bigint), 0),
                            coalesce(sum((event->>'est_total_tokens')::bigint) FILTER (WHERE (event->>'tokens_estimated')::boolean), 0),
                            coalesce(sum((event->>'tokens_used')::bigint), 0),
                            coalesce(sum(charged_tokens), 0),
                            coalesce(sum((event->>'tokens_used')::bigint) FILTER (WHERE NOT success), 0)
                     FROM public.ai_usage_events WHERE event->>'job_id' = %s AND task = 'vocabulary_generation'""",
                  (job_id,))
        calls, ok, reported, estimated, used, charged, failed_used = c.fetchone()
        c.execute("""SELECT model, count(*), count(*) FILTER (WHERE NOT success),
                            string_agg(DISTINCT coalesce(event->>'error_code', ''), ',')
                     FROM public.ai_usage_events WHERE event->>'job_id' = %s GROUP BY model ORDER BY model""", (job_id,))
        by_model = {m: {"calls": n, "failed": f, "errors": sorted(x for x in (e or "").split(",") if x)}
                    for m, n, f, e in c.fetchall()}
        c.execute("""SELECT model, coalesce(event->>'error_code', 'ok'), count(*),
                            percentile_disc(0.5) WITHIN GROUP (ORDER BY (event->>'latency_ms')::int)
                     FROM public.ai_usage_events WHERE event->>'job_id' = %s GROUP BY 1, 2 ORDER BY 1, 2""", (job_id,))
        for m, code, n, p50 in c.fetchall():
            by_model.setdefault(m, {"calls": 0, "failed": 0, "errors": []}).setdefault("by_code", {})[code] = \
                {"n": n, "latency_p50_ms": p50}
    jt = job_tokens or {}
    return {"usage_events": calls, "successful_events": ok, "provider_reported_tokens": int(reported),
            "estimated_tokens": int(estimated), "tokens_used": int(used), "ledger_charged_tokens": int(charged),
            "failed_call_tokens_ledger": int(failed_used),
            "job_tokens_total": int(jt.get("total") or 0), "job_failed_calls_total": int(jt.get("failed_calls_total") or 0),
            "job_estimated_total": int(jt.get("estimated_total") or 0),
            "job_equals_usage_events": int(jt.get("total") or 0) == int(used),
            "by_model": by_model}


# --------------------------------------------------------------------------- Bolt checks
def bolt_checks(api: Api, conn) -> Dict[str, Any]:
    # router resolution only (no provider call is made here); resolve_chain drops providers without a key
    os.environ.setdefault("NVIDIA_API_KEY", "resolution-check-only")
    from ai import router
    from ai.schemas import Task
    R: Dict[str, Any] = {}
    view = {r["task"]: r for r in api.get("/admin/ai/routing").json()["routing"]}
    vg = view[Task.VOCABULARY_GENERATION]
    R["default_chain"] = vg["chain"]
    R["bolt_in_vocabulary_chain"] = "nemotron-bolt" in vg["chain"]
    R["quarantine_reported"] = "nemotron-bolt" in (vg.get("quarantined_models") or {})
    r = api.put("/admin/ai/routing", {"task": Task.VOCABULARY_GENERATION,
                                      "chain": ["nemotron-bolt", "nemotron-super-vl"], "enabled": True})
    R["admin_override_with_bolt"] = {"status": r.status_code, "detail": r.text[:200]}
    r = api.post("/admin/ai/jobs", {"count": 5, "cefr": "B1", "model": "nemotron-bolt"})
    R["job_with_preferred_bolt"] = {"status": r.status_code, "detail": r.text[:200]}
    others = {}
    for t, row in view.items():
        default = list(router.DEFAULT_ROUTING.get(t, []))
        if "nemotron-bolt" in default:
            others[t] = {"chain": row["chain"], "equals_default": row["chain"] == default,
                         "bolt_resolved": "nemotron-bolt" in [s.key for s in router.resolve_chain(t, {})]}
    R["other_tasks_with_bolt"] = others
    models = {m["key"]: m for m in api.get("/admin/ai/models").json()["models"]}
    R["models_view_bolt"] = {"enabled": models["nemotron-bolt"].get("enabled"),
                             "quarantined_tasks": models["nemotron-bolt"].get("quarantined_tasks")}
    ping = api.post("/admin/ai/models/nemotron-bolt/ping")          # one call: current provider health, for the record
    R["bolt_provider_ping"] = {"status": ping.status_code, "body": ping.text[:300]}
    # a legacy override saved before the quarantine (Bolt first), written straight into the AI settings table
    with conn.cursor() as c:
        c.execute("SELECT count(*) FROM public.ai_settings WHERE key = 'routing:vocabulary_generation'")
        had = c.fetchone()[0]
        c.execute("""INSERT INTO public.ai_settings (key, value, version, updated_by)
                     VALUES ('routing:vocabulary_generation', %s::jsonb, 1, 'validation-legacy-override')
                     ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, version = public.ai_settings.version + 1""",
                  (json.dumps({"chain": ["nemotron-bolt", "nemotron-super-vl", "inkling-2-mini", "nemotron-lightning"],
                               "enabled": True}),))
    time.sleep(6)                                             # the settings cache (5 s)
    view = {r["task"]: r for r in api.get("/admin/ai/routing").json()["routing"]}
    R["legacy_override_view"] = {"chain": view[Task.VOCABULARY_GENERATION]["chain"],
                                 "warnings": view[Task.VOCABULARY_GENERATION]["warnings"]}
    job = run_job(api, {"count": 10, "cefr": "B1", "part_of_speech": "mixed", "enrichment_level": "standard"},
                  max_run_s=900, max_resumes=0)
    R["legacy_override_job"] = {"job_id": job["job_id"], "status": job["final"]["status"],
                                "valid": job["final"]["valid_count"], "model_calls": job["final"]["model_calls"],
                                "usage": reconcile(conn, job["job_id"], job["final"].get("tokens"))["by_model"]}
    R["legacy_override_job"]["bolt_called"] = "nemotron-bolt" in (R["legacy_override_job"]["usage"] or {}) or \
        "nemotron-bolt" in (job["final"]["model_calls"] or {})
    with conn.cursor() as c:
        c.execute("DELETE FROM public.ai_settings WHERE key = 'routing:vocabulary_generation'")
    time.sleep(6)
    R["legacy_override_removed"] = not had
    R["_job"] = job
    return R


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["seed", "checks", "run", "reset", "route"])
    ap.add_argument("--chain", default="", help="route: comma-separated vocabulary_generation chain; empty = default")
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--dsn", default="postgresql://vocabist@127.0.0.1:5432/vocabist_e2e")
    ap.add_argument("--out", required=True)
    ap.add_argument("--targets", default="50,100,250")
    ap.add_argument("--max-run-s", type=float, default=4200)
    ap.add_argument("--max-resumes", type=int, default=5)
    ap.add_argument("--cefr", default=None, help="override the level of every job of this step")
    ap.add_argument("--label", default="")
    a = ap.parse_args(argv)
    conn = connect(a.dsn)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    if a.step == "seed":
        R = seed(conn)
    elif a.step == "reset":
        # a fresh start for the next configuration of the routing experiment: generated words, jobs and the model
        # runtime (breaker) state go; the seeded bank and the usage history stay (usage is attributed by job id)
        with conn.cursor() as c:
            c.execute("DELETE FROM public.words WHERE provenance = 'AI_GENERATED'")
            w = c.rowcount
            c.execute("DELETE FROM public.ai_generation_jobs")
            j = c.rowcount
            c.execute("DELETE FROM public.ai_model_runtime")
        R = {"deleted_words": w, "deleted_jobs": j}
    elif a.step == "route":
        api = Api(a.api)
        api.login()
        chain = [x for x in a.chain.split(",") if x]
        body = {"task": "vocabulary_generation", "chain": chain, "enabled": bool(chain)}
        r = api.put("/admin/ai/routing", body)
        time.sleep(6)
        view = {x["task"]: x for x in api.get("/admin/ai/routing").json()["routing"]}["vocabulary_generation"]
        R = {"status": r.status_code, "detail": r.text[:300], "chain": view["chain"], "is_override": view["is_override"]}
        if r.status_code != 200:
            print(json.dumps(R))
            return 1
    else:
        api = Api(a.api)
        api.login()
        if a.step == "checks":
            R = bolt_checks(api, conn)
        else:
            settings = {50: {"cefr": "A2"}, 100: {"cefr": "B1"}, 250: {"cefr": "B2"}, 500: {}}
            jobs = []
            for t in [int(x) for x in a.targets.split(",") if x]:
                params = {"count": t, "part_of_speech": "mixed", "enrichment_level": "standard", **settings.get(t, {})}
                if a.cefr:
                    params["cefr"] = a.cefr
                print(f"job target {t}: {params}", flush=True)
                j = run_job(api, params, a.max_run_s, a.max_resumes)
                j["reconciliation"] = reconcile(conn, j["job_id"], j["final"].get("tokens"))
                f = j["final"]
                print(f"  -> {f['status']} {f['stop_reason']} valid {f['valid_count']}/{t} candidates "
                      f"{f['generated_count']} batches {f['batches']} failed {f['failed_batches']} resumes "
                      f"{f['resume_count']} tokens {(f['tokens'] or {}).get('total')} in {j['seconds']} s", flush=True)
                jobs.append(j)
            bank = {r["id"] for r in bank_rows()}
            R = {"label": a.label, "routing": {x["task"]: x for x in api.get("/admin/ai/routing").json()["routing"]}
                 ["vocabulary_generation"]["chain"], "engine_env": {k: v for k, v in os.environ.items() if k.startswith("VOCAB_GEN_")},
                 "jobs": jobs, "database": db_checks(conn, jobs, bank)}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(R, fh, indent=1, sort_keys=True, default=str)
    print(json.dumps(R if a.step == "seed" else {k: v for k, v in R.items() if k != "_job" and k != "jobs"},
                     indent=1, default=str)[:6000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
