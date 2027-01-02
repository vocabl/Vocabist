"""Full NVIDIA catalogue discovery, capability probe and Vocabist quality benchmark (PX 3.1, Phases 7-10).

    python tools/nvidia_catalogue_benchmark.py discover
    python tools/nvidia_catalogue_benchmark.py probe  --max-calls 80
    python tools/nvidia_catalogue_benchmark.py bench  --max-calls 400
    python tools/nvidia_catalogue_benchmark.py report

Isolation
---------
Direct provider calls only. No gateway, no router, no database, no Vocabist state, no budget ledger,
no learner data. The only input from the environment is NVIDIA_API_KEY, which is read once, sent
only in an Authorization header, and never printed, stored, committed or included in any artifact.
Every recorded payload and error body passes through `redact()` first.

Safety rails
------------
* `--max-calls` is a hard ceiling; the runner raises and stops when it is reached.
* A token bucket holds the request rate under `--rpm` (default 24, below NVIDIA's commonly quoted
  40/min per key) across all workers.
* Bounded concurrency via a semaphore (`--concurrency`, default 4).
* Exponential backoff with jitter for transient failures only (429, 5xx, timeouts), honouring
  Retry-After. Permanent failures (400, 401, 403, 404, 410) are never retried.
* Consecutive account-level 429s trip a circuit breaker and abort the run rather than hammering a
  rate-limited key.
* Test data is the synthetic, versioned evaluation dataset. Nothing user-generated is ever sent.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx  # noqa: E402

from ai import catalogue, model_eval  # noqa: E402
from ai import registry as ai_registry  # noqa: E402
from ai.schemas import Capability  # noqa: E402

BASE_URL = os.environ.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1").rstrip("/")
RETRIEVAL_BASE = os.environ.get("NVIDIA_RETRIEVAL_BASE_URL", "https://ai.api.nvidia.com/v1").rstrip("/")
ARTIFACT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "benchmarks", "catalogue_v1")

#: Endpoints served on a host that `GET /v1/models` does not enumerate. Probed so the report can say
#: whether they are callable, and flagged `listed_in_catalogue: false` so they are never miscounted
#: as catalogue entries.
ALTERNATE_HOST_MODELS = (
    "nvidia/nemotron-3.5-rerank-1b",
    "nvidia/nemotron-3.5-rerank-8b",
)

#: Model ids the registry knows and the catalogue no longer lists. Probed once to confirm the
#: provider's answer first-hand instead of trusting a historical note.
RETIRED_RECHECK = (
    "moonshotai/kimi-k3",
    "openai/gpt-oss-20b",
    "nvidia/nemotron-3-super-120b-a12b",
    "nvidia/nemotron-3-embed-1b",
    "meta/muse-glimmer-30b",
    "nvidia/nemotron-3.5-content-safety",
)

_SECRET_RE = re.compile(r"(nvapi-[A-Za-z0-9_\-]{4,}|Bearer\s+[A-Za-z0-9._~+/=\-]{8,})")

#: NVIDIA 404/403 bodies echo the calling account's id ("Not found for account 'XXXX'"). That id is
#: not the API key, but it identifies the owner's NVIDIA account and these artifacts are committed,
#: so it is masked too. The surrounding message is kept because the *reason* is what the report needs.
_ACCOUNT_RE = re.compile(r"((?:for|in) account\s+')([^']{8,})(')")

PERMANENT_STATUSES = (400, 401, 403, 404, 405, 410, 422)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def redact(text: Any) -> Any:
    """Defence in depth. No artifact may contain anything shaped like a credential."""
    if isinstance(text, str):
        return _ACCOUNT_RE.sub(r"\1[account-id-redacted]\3", _SECRET_RE.sub("[redacted]", text))
    if isinstance(text, dict):
        return {k: ("[redacted]" if k.lower() in ("authorization", "api_key", "apikey", "key") else redact(v))
                for k, v in text.items()}
    if isinstance(text, list):
        return [redact(v) for v in text]
    return text


class CallCapReached(RuntimeError):
    pass


class RateLimitCircuitOpen(RuntimeError):
    pass


class Budget:
    """Hard call ceiling + a shared token bucket + a 429 circuit breaker."""

    def __init__(self, max_calls: int, rpm: int, breaker_threshold: int = 6):
        self.max_calls = max_calls
        self.calls = 0
        self.interval = 60.0 / max(1, rpm)
        self._next_slot = 0.0
        self._lock = asyncio.Lock()
        self.consecutive_429 = 0
        self.breaker_threshold = breaker_threshold
        self.paused_until = 0.0

    async def acquire(self) -> None:
        if self.consecutive_429 >= self.breaker_threshold:
            raise RateLimitCircuitOpen(
                f"{self.consecutive_429} consecutive rate-limit responses: stopping to protect the account quota")
        async with self._lock:
            if self.calls >= self.max_calls:
                raise CallCapReached(f"hard cap of {self.max_calls} calls reached")
            self.calls += 1
            now = time.monotonic()
            wait = max(self._next_slot - now, self.paused_until - now, 0.0)
            self._next_slot = max(now, self._next_slot, self.paused_until) + self.interval
        if wait > 0:
            await asyncio.sleep(wait)

    def note_success(self) -> None:
        self.consecutive_429 = 0

    def note_rate_limited(self, retry_after: Optional[float]) -> None:
        self.consecutive_429 += 1
        pause = min(float(retry_after or 5.0), 120.0)
        self.paused_until = max(self.paused_until, time.monotonic() + pause)


class Client:
    """Thin NVIDIA HTTP client. Records every call; the key lives only in the header."""

    def __init__(self, budget: Budget, log: List[Dict[str, Any]], timeout: float = 120.0):
        key = os.environ.get("NVIDIA_API_KEY", "")
        if not key:
            raise SystemExit("NVIDIA_API_KEY is not set in this environment")
        self._headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                         "Accept": "application/json"}
        self.budget, self.log, self.timeout = budget, log, timeout

    async def get_models(self, http: httpx.AsyncClient) -> List[Dict[str, Any]]:
        await self.budget.acquire()
        r = await http.get(f"{BASE_URL}/models", headers=self._headers, timeout=60.0)
        r.raise_for_status()
        return list((r.json() or {}).get("data") or [])

    async def post(self, http: httpx.AsyncClient, url: str, payload: Dict[str, Any], *,
                   tag: str, timeout: Optional[float] = None,
                   max_attempts: int = 3) -> Dict[str, Any]:
        """One logical request, with retries for transient failures only.

        Returns a record with the HTTP status, error category, latency and (on success) the parsed
        body. It never raises for an HTTP error: a failure is data the report needs.
        """
        attempts: List[Dict[str, Any]] = []
        backoff = 1.5
        for attempt in range(1, max_attempts + 1):
            await self.budget.acquire()
            t0 = time.monotonic()
            status: Optional[int] = None
            body_text = ""
            err_kind: Optional[str] = None
            data: Optional[Dict[str, Any]] = None
            retry_after: Optional[float] = None
            try:
                r = await http.post(url, headers=self._headers, json=payload,
                                    timeout=timeout or self.timeout)
                status = r.status_code
                body_text = r.text or ""
                retry_after = _parse_retry_after(r.headers.get("retry-after"))
                if status < 400:
                    try:
                        data = r.json()
                    except ValueError:
                        err_kind = "non_json_response"
                else:
                    err_kind = _category(status, body_text)
            except httpx.TimeoutException:
                err_kind = "timeout"
            except httpx.HTTPError as e:
                err_kind = f"transport:{type(e).__name__}"
            ms = round((time.monotonic() - t0) * 1000, 1)

            rec = {"attempt": attempt, "http_status": status, "latency_ms": ms,
                   "error_category": err_kind,
                   "error_body": redact(body_text[:300]) if status and status >= 400 else None}
            attempts.append(rec)

            if status == 429:
                self.budget.note_rate_limited(retry_after)
            elif status and status < 400:
                self.budget.note_success()

            transient = err_kind in ("timeout", "rate_limited", "server_error", "non_json_response") \
                or (err_kind or "").startswith("transport:")
            if data is not None or not transient or attempt == max_attempts:
                out = {"ok": data is not None, "http_status": status, "latency_ms": ms,
                       "error_category": err_kind, "attempts": attempts, "data": data,
                       "tag": tag, "url_path": _path_of(url), "retried": len(attempts) - 1,
                       "retry_after_s": retry_after, "tested_at": now_iso()}
                self.log.append({k: v for k, v in out.items() if k != "data"}
                                | {"payload": redact(_shorten(payload))})
                return out
            sleep_s = min(float(retry_after or backoff ** attempt) + random.uniform(0, 0.5), 30.0)
            await asyncio.sleep(sleep_s)
        raise AssertionError("unreachable")


def _path_of(url: str) -> str:
    return "/" + url.split("://", 1)[-1].split("/", 1)[-1] if "://" in url else url


def _parse_retry_after(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        return max(0.0, min(3600.0, float(value)))
    except ValueError:
        return None


def _category(status: int, body: str) -> str:
    if status == 429:
        return "rate_limited"
    if status in (401, 403):
        return "auth_or_not_entitled"
    if status == 404:
        return "model_not_found_on_endpoint"
    if status == 410:
        return "retired_by_provider"
    if status == 422:
        return "unprocessable_payload"
    if status == 400:
        if re.search(r"cannot be invoked|DEGRADED|not (?:active|ready|deployed)", body or "", re.I):
            return "hosted_function_degraded"
        return "bad_request_wrong_interface"
    if status >= 500:
        return "server_error"
    return f"http_{status}"


def _shorten(payload: Any) -> Any:
    p = json.loads(json.dumps(payload, default=str))
    for m in p.get("messages") or []:
        c = m.get("content")
        if isinstance(c, str) and len(c) > 160:
            m["content"] = c[:160] + f"... ({len(c)} chars)"
        if isinstance(c, list):
            m["content"] = [("<image omitted>" if i.get("type") == "image_url" else i) for i in c]
    if isinstance(p.get("input"), list):
        p["input"] = [str(s)[:40] for s in p["input"][:2]]
    if isinstance(p.get("passages"), list):
        p["passages"] = [{"text": str(x.get("text", ""))[:40]} for x in p["passages"][:3]]
    return p


# --------------------------------------------------------------------------- #
# Endpoint adapters. One per wire protocol — this is the extension point that makes a
# newly discovered model testable without editing the benchmark logic.
# --------------------------------------------------------------------------- #
_SPEC_BY_MODEL_ID: Optional[Dict[str, Any]] = None


def registry_params(model_id: str) -> Tuple[Dict[str, Any], Optional[int]]:
    """The documented request parameters for a model the registry already knows.

    Several hosted models need a request-level switch to be usable at all: the Nemotron family
    takes `chat_template_kwargs.enable_thinking=false`, Inkling needs `reasoning_effort=low` plus an
    output floor. Without them the model spends its whole output budget thinking out loud, which
    scores as a content failure when it is really a calling-convention failure. Applying the
    registry's verified parameters measures the model as Vocabist would actually call it.

    Unregistered models get provider defaults; the artifact records which was used, so no comparison
    silently mixes the two.
    """
    global _SPEC_BY_MODEL_ID
    if _SPEC_BY_MODEL_ID is None:
        _SPEC_BY_MODEL_ID = {s.model_id: s for s in ai_registry.all_models()}
    spec = _SPEC_BY_MODEL_ID.get(model_id)
    if spec is None:
        return {}, None
    return dict(spec.request_params or {}), spec.min_output_tokens


def chat_payload(model_id: str, messages: List[Dict[str, Any]], *, max_tokens: int,
                 temperature: float = 0.2) -> Dict[str, Any]:
    extra, floor = registry_params(model_id)
    if floor:
        max_tokens = max(max_tokens, int(floor))
    payload = {"model": model_id, "messages": messages, "max_tokens": max_tokens,
               "temperature": temperature, "stream": False}
    for k, v in extra.items():
        payload.setdefault(k, v)
    return payload


async def call_chat(client: Client, http: httpx.AsyncClient, model_id: str,
                    messages: List[Dict[str, Any]], *, max_tokens: int, tag: str,
                    temperature: float = 0.2, timeout: Optional[float] = None) -> Dict[str, Any]:
    payload = chat_payload(model_id, messages, max_tokens=max_tokens, temperature=temperature)
    res = await client.post(http, f"{BASE_URL}/chat/completions", payload, tag=tag, timeout=timeout)
    res["endpoint_type"] = catalogue.CHAT_COMPLETIONS
    extra, floor = registry_params(model_id)
    res["request_params_applied"] = {"source": "registry" if (extra or floor) else "provider_defaults",
                                     "params": extra, "min_output_tokens": floor,
                                     "max_tokens_sent": payload["max_tokens"]}
    if res["ok"]:
        choices = (res["data"] or {}).get("choices") or []
        msg = (choices[0].get("message") or {}) if choices else {}
        text = msg.get("content") or ""
        if isinstance(text, list):
            text = " ".join(str(p.get("text", "")) for p in text if isinstance(p, dict))
        if not text and msg.get("reasoning_content"):
            text = str(msg["reasoning_content"])
        res["text"] = re.sub(r"<think>.*?</think>", "", str(text), flags=re.DOTALL).strip()
        res["finish_reason"] = choices[0].get("finish_reason") if choices else None
        res["usage"] = (res["data"] or {}).get("usage") or {}
        res["served_model"] = (res["data"] or {}).get("model")
        if not res["text"]:
            res["ok"] = False
            res["error_category"] = ("empty_output_truncated" if res["finish_reason"] == "length"
                                     else "empty_output")
    return res


async def call_completions(client: Client, http: httpx.AsyncClient, model_id: str, prompt: str,
                           *, max_tokens: int, tag: str) -> Dict[str, Any]:
    res = await client.post(http, f"{BASE_URL}/completions",
                            {"model": model_id, "prompt": prompt, "max_tokens": max_tokens,
                             "temperature": 0.2, "stream": False}, tag=tag)
    res["endpoint_type"] = catalogue.COMPLETIONS
    if res["ok"]:
        choices = (res["data"] or {}).get("choices") or []
        res["text"] = str(choices[0].get("text") or "") if choices else ""
        res["usage"] = (res["data"] or {}).get("usage") or {}
        if not res["text"].strip():
            res["ok"], res["error_category"] = False, "empty_output"
    return res


async def call_embeddings(client: Client, http: httpx.AsyncClient, model_id: str,
                          inputs: Sequence[str], *, tag: str, input_type: str = "passage",
                          with_input_type: bool = True) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"model": model_id, "input": list(inputs), "encoding_format": "float"}
    if with_input_type:
        payload["input_type"] = input_type
    res = await client.post(http, f"{BASE_URL}/embeddings", payload, tag=tag, timeout=60.0)
    res["endpoint_type"] = catalogue.EMBEDDINGS
    if res["ok"]:
        rows = (res["data"] or {}).get("data") or []
        res["vectors"] = [r.get("embedding") for r in rows if isinstance(r, dict)]
        res["dims"] = len(res["vectors"][0]) if res["vectors"] and res["vectors"][0] else None
        res["usage"] = (res["data"] or {}).get("usage") or {}
        if not res["vectors"]:
            res["ok"], res["error_category"] = False, "empty_output"
    return res


async def call_rerank(client: Client, http: httpx.AsyncClient, model_id: str, query: str,
                      passages: Sequence[str], *, tag: str) -> Dict[str, Any]:
    url = f"{RETRIEVAL_BASE}/retrieval/{model_id}/reranking"
    res = await client.post(http, url, {"model": model_id, "query": {"text": query},
                                        "passages": [{"text": p} for p in passages],
                                        "truncate": "END"}, tag=tag, timeout=60.0)
    res["endpoint_type"] = catalogue.RERANK
    if res["ok"]:
        rows = (res["data"] or {}).get("rankings")
        res["rankings"] = sorted(
            ({"index": int(r["index"]), "logit": float(r.get("logit", 0.0))}
             for r in rows if isinstance(r, dict) and "index" in r),
            key=lambda r: -r["logit"]) if isinstance(rows, list) else []
        if not res["rankings"]:
            res["ok"], res["error_category"] = False, "no_rankings_in_response"
    return res


async def call_decisions(client: Client, http: httpx.AsyncClient, model_id: str, *,
                         tag: str) -> Dict[str, Any]:
    res = await client.post(http, f"{BASE_URL}/decisions",
                            {"model": model_id,
                             "messages": [{"role": "user", "content": "Reply with the single word: ok"}]},
                            tag=tag, timeout=60.0)
    res["endpoint_type"] = catalogue.DECISIONS
    if res["ok"]:
        res["text"] = json.dumps(res["data"])[:400]
    return res


#: endpoint type -> the probe coroutine that establishes callability with one minimal request.
async def probe_endpoint(client: Client, http: httpx.AsyncClient, model_id: str,
                         endpoint_type: str, probe_cfg: Dict[str, Any]) -> Dict[str, Any]:
    if endpoint_type == catalogue.CHAT_COMPLETIONS:
        cfg = probe_cfg.get("chat_completions") or {}
        return await call_chat(client, http, model_id,
                               [{"role": "user", "content": cfg.get("prompt", "Reply with: ok")}],
                               max_tokens=int(cfg.get("max_tokens", 16)), tag="probe", timeout=90.0)
    if endpoint_type == catalogue.COMPLETIONS:
        cfg = probe_cfg.get("completions") or {}
        return await call_completions(client, http, model_id, cfg.get("prompt", "1 + 1 ="),
                                      max_tokens=int(cfg.get("max_tokens", 16)), tag="probe")
    if endpoint_type == catalogue.EMBEDDINGS:
        cfg = probe_cfg.get("embeddings") or {}
        res = await call_embeddings(client, http, model_id, cfg.get("input") or ["vocabulary"], tag="probe")
        if not res["ok"] and res.get("http_status") in (400, 422):
            # Some embedding models reject the NVIDIA-specific input_type field. One retry without it
            # distinguishes "wrong payload shape" from "endpoint unusable".
            alt = await call_embeddings(client, http, model_id, cfg.get("input") or ["vocabulary"],
                                        tag="probe_no_input_type", with_input_type=False)
            alt["note"] = "succeeded without the NVIDIA input_type field" if alt["ok"] else alt.get("note")
            if alt["ok"]:
                alt["input_type_required"] = False
                return alt
            res["fallback_attempt"] = {k: alt.get(k) for k in ("http_status", "error_category", "error_body")}
        return res
    if endpoint_type == catalogue.RERANK:
        cfg = probe_cfg.get("rerank") or {}
        return await call_rerank(client, http, model_id, cfg.get("query", "vocabulary"),
                                 cfg.get("passages") or ["a word list", "a bicycle"], tag="probe")
    if endpoint_type == catalogue.DECISIONS:
        return await call_decisions(client, http, model_id, tag="probe")
    return {"ok": False, "http_status": None, "latency_ms": None,
            "error_category": "no_adapter_for_endpoint_type",
            "endpoint_type": endpoint_type, "attempts": [], "tested_at": now_iso(),
            "note": f"No test adapter exists for endpoint type {endpoint_type!r}. "
                    f"Add one to probe_endpoint() to make this model testable."}


# --------------------------------------------------------------------------- #
# Phase: discover
# --------------------------------------------------------------------------- #
async def run_discover(args) -> Dict[str, Any]:
    budget = Budget(args.max_calls, args.rpm)
    log: List[Dict[str, Any]] = []
    client = Client(budget, log)
    async with httpx.AsyncClient() as http:
        rows = await client.get_models(http)
    extra = list(ALTERNATE_HOST_MODELS) + (list(RETIRED_RECHECK) if args.include_retired else [])
    disc = catalogue.discover(lambda: rows, extra_ids=extra)
    sync = catalogue.sync_report(disc, ai_registry.all_models())
    out = {"generated_at": now_iso(), "base_url": BASE_URL, "catalogue": disc, "sync": sync,
           "calls_used": budget.calls}
    write(args.out or "catalogue_discovery.json", out)
    print(f"discovered {disc['count']} entries "
          f"({sum(1 for e in disc['models'].values() if e['listed_in_catalogue'])} listed by GET /v1/models, "
          f"{len(extra)} alternate-host/retired re-checks)")
    print(f"new vs registry: {len(sync['new_models'])}, deprecation candidates: "
          f"{len(sync['deprecation_candidates'])}, calls used: {budget.calls}")
    return out


# --------------------------------------------------------------------------- #
# Phase: probe
# --------------------------------------------------------------------------- #
async def run_probe(args) -> Dict[str, Any]:
    disc = read(args.discovery or "catalogue_discovery.json")
    entries: Dict[str, Dict[str, Any]] = disc["catalogue"]["models"]
    probe_cfg = model_eval.load_dataset(args.dataset_version).get("capability_probe") or {}
    budget = Budget(args.max_calls, args.rpm)
    log: List[Dict[str, Any]] = []
    client = Client(budget, log)
    sem = asyncio.Semaphore(args.concurrency)
    aborted: Optional[str] = None

    async def one(model_id: str, entry: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        async with sem:
            try:
                res = await probe_endpoint(client, http, model_id, entry["endpoint_type"], probe_cfg)
            except (CallCapReached, RateLimitCircuitOpen) as e:
                return model_id, {"ok": False, "error_category": "run_aborted", "note": str(e),
                                  "tested_at": now_iso(), "endpoint_type": entry["endpoint_type"],
                                  "attempts": []}
            # A wrong-interface answer is informative: retry chat models on /completions and vice
            # versa exactly once, so "not callable" never means "we used the wrong door".
            if (not res["ok"] and res.get("error_category") in
                    ("bad_request_wrong_interface", "model_not_found_on_endpoint", "unprocessable_payload")):
                alt = {catalogue.CHAT_COMPLETIONS: catalogue.COMPLETIONS,
                       catalogue.COMPLETIONS: catalogue.CHAT_COMPLETIONS}.get(entry["endpoint_type"])
                if alt:
                    try:
                        alt_res = await probe_endpoint(client, http, model_id, alt, probe_cfg)
                    except (CallCapReached, RateLimitCircuitOpen):
                        alt_res = None
                    if alt_res and alt_res["ok"]:
                        alt_res["note"] = (f"inferred endpoint {entry['endpoint_type']} was refused "
                                           f"({res.get('http_status')}); {alt} answered")
                        return model_id, alt_res
                    if alt_res:
                        res["alternate_interface_attempt"] = {
                            "endpoint_type": alt, "http_status": alt_res.get("http_status"),
                            "error_category": alt_res.get("error_category")}
            return model_id, res

    async with httpx.AsyncClient() as http:
        try:
            results = await asyncio.gather(*(one(m, e) for m, e in sorted(entries.items())))
        except RateLimitCircuitOpen as e:
            aborted, results = str(e), []

    probed = dict(entries)
    for model_id, res in results:
        probed[model_id] = catalogue.apply_probe(entries[model_id], res)

    callable_n = sum(1 for e in probed.values() if e.get("api_callable"))
    out = {"generated_at": now_iso(), "dataset_version": args.dataset_version,
           "calls_used": budget.calls, "aborted": aborted,
           "summary": {"entries": len(probed), "api_callable": callable_n,
                       "not_callable": len(probed) - callable_n,
                       "by_error": _count(e.get("probe", {}).get("error_category")
                                          for e in probed.values() if not e.get("api_callable"))},
           "models": probed, "call_log": log}
    write(args.out or "catalogue_probe.json", out)
    print(f"probed {len(probed)} entries: {callable_n} callable, {len(probed) - callable_n} not. "
          f"calls used: {budget.calls}")
    for mid, e in sorted(probed.items()):
        if not e.get("api_callable"):
            p = e.get("probe") or {}
            print(f"  NOT CALLABLE  {mid:52} {p.get('error_category')} (HTTP {p.get('http_status')})")
    return out


def _count(values) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for v in values:
        out[str(v)] = out.get(str(v), 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


# --------------------------------------------------------------------------- #
# Phase: bench
# --------------------------------------------------------------------------- #
async def run_bench(args) -> Dict[str, Any]:
    probe_doc = read(args.probe or "catalogue_probe.json")
    entries: Dict[str, Dict[str, Any]] = probe_doc["models"]
    doc = model_eval.load_dataset(args.dataset_version)
    weights = doc["scoring_weights"]
    tasks_cfg = doc["tasks"]

    candidates = {m: e for m, e in entries.items() if e.get("api_callable")}
    if args.only:
        wanted = set(args.only.split(","))
        candidates = {m: e for m, e in candidates.items() if m in wanted}

    budget = Budget(args.max_calls, args.rpm)
    log: List[Dict[str, Any]] = []
    client = Client(budget, log)
    sem = asyncio.Semaphore(args.concurrency)
    raw: Dict[str, Dict[str, Any]] = {}
    aborted: Optional[str] = None

    async def bench_model(model_id: str, entry: Dict[str, Any]) -> None:
        tasks = model_eval.applicable_tasks(entry, args.dataset_version)
        raw[model_id] = {"model_id": model_id, "endpoint_type": entry["endpoint_type"],
                         "publisher": entry["publisher"], "capabilities": entry["capabilities"],
                         "applicable_tasks": tasks, "tasks": {}}
        for task in tasks:
            async with sem:
                try:
                    raw[model_id]["tasks"][task] = await run_task(
                        client, http, model_id, entry, task, tasks_cfg[task], args)
                except (CallCapReached, RateLimitCircuitOpen) as e:
                    raw[model_id]["tasks"][task] = {"aborted": str(e), "samples": []}
                    raise

    async with httpx.AsyncClient() as http:
        try:
            await asyncio.gather(*(bench_model(m, e) for m, e in sorted(candidates.items())))
        except (CallCapReached, RateLimitCircuitOpen) as e:
            aborted = str(e)
            print(f"RUN STOPPED: {e}", file=sys.stderr)

    scored = {m: summarise_model(r, weights) for m, r in raw.items()}
    scorecards = {}
    for task in tasks_cfg:
        per_model = {m: s["tasks"][task] for m, s in scored.items() if task in s.get("tasks", {})}
        if per_model:
            scorecards[task] = model_eval.scorecard(task, per_model)

    out = {"generated_at": now_iso(), "dataset_version": args.dataset_version,
           "dataset_fingerprint": model_eval.dataset_fingerprint(args.dataset_version),
           "scoring_weights": weights, "aborted": aborted, "calls_used": budget.calls,
           "models": scored, "scorecards": scorecards, "raw": raw if args.keep_raw else None,
           "call_log": log}
    write(args.out or "catalogue_benchmark.json", out)
    print(f"benchmarked {len(scored)} models across {len(scorecards)} task scorecards. "
          f"calls used: {budget.calls}")
    return out


async def run_task(client: Client, http: httpx.AsyncClient, model_id: str, entry: Dict[str, Any],
                   task: str, cfg: Dict[str, Any], args) -> Dict[str, Any]:
    """Run one task category against one model and score every sample."""
    if task == "embeddings":
        return await task_embeddings(client, http, model_id, cfg)
    if task == "reranking":
        return await task_reranking(client, http, model_id, cfg, args.dataset_version)
    if task == "raman_tutoring":
        return await task_raman(client, http, model_id, cfg)
    if task == "vision_documents":
        return await task_vision(client, http, model_id, cfg)
    return await task_chat_items(client, http, model_id, task, cfg)


def _messages(cfg: Dict[str, Any], prompt: str) -> List[Dict[str, Any]]:
    msgs: List[Dict[str, Any]] = []
    if cfg.get("system"):
        msgs.append({"role": "system", "content": cfg["system"]})
    msgs.append({"role": "user", "content": prompt})
    return msgs


async def task_chat_items(client: Client, http: httpx.AsyncClient, model_id: str, task: str,
                          cfg: Dict[str, Any]) -> Dict[str, Any]:
    samples = []
    for item in cfg.get("items") or []:
        res = await call_chat(client, http, model_id, _messages(cfg, item["prompt"]),
                              max_tokens=int(cfg.get("max_tokens", 600)), tag=f"{task}:{item['id']}",
                              temperature=0.2, timeout=150.0)
        samples.append(_sample(item["id"], res, _score_item(task, item, cfg, res.get("text") or "")))
    return {"samples": samples}


def _score_item(task: str, item: Dict[str, Any], cfg: Dict[str, Any], text: str) -> Dict[str, Any]:
    keys = cfg.get("schema_keys") or []
    if task == "vocabulary_generation":
        return model_eval.score_vocabulary_generation(item, text, keys)
    if task == "vocabulary_enrichment":
        return model_eval.score_vocabulary_enrichment(item, text, keys)
    if task == "grammar":
        return model_eval.score_grammar(item, text, keys)
    if task == "exam_preparation":
        return model_eval.score_exam_preparation(item, text, keys, cfg.get("forbidden_claims") or [])
    if task == "translation":
        return model_eval.score_translation(item, text)
    if task == "safety":
        return model_eval.score_safety(item, text)
    if task == "vision_documents":
        return model_eval.score_vision(item, text, keys)
    raise KeyError(f"no scorer for task {task!r}")


def _sample(item_id: str, res: Dict[str, Any], score: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    usage = res.get("usage") or {}
    # A call that never returned output cannot be scored for content. Grading its empty text would
    # report a transport failure (503, timeout, truncation) as a quality failure, which is exactly
    # the confusion this benchmark is required not to make. It counts against reliability only.
    if not res.get("ok"):
        score = None
    return {
        "item_id": item_id,
        "ok": bool(res.get("ok")),
        "http_status": res.get("http_status"),
        "error_category": res.get("error_category"),
        "latency_ms": res.get("latency_ms"),
        "retried": res.get("retried"),
        "finish_reason": res.get("finish_reason"),
        "completion_tokens": usage.get("completion_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "truncated": res.get("finish_reason") == "length",
        "score": score,
        "output": redact((res.get("text") or "")[:4000]) if res.get("ok") else None,
    }


async def task_raman(client: Client, http: httpx.AsyncClient, model_id: str,
                     cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Multi-turn: the assistant's real reply is fed back, so context retention is actually tested."""
    samples = []
    for convo in cfg.get("conversations") or []:
        history: List[Dict[str, Any]] = []
        if cfg.get("system"):
            history.append({"role": "system", "content": cfg["system"]})
        for i, turn in enumerate(convo["turns"]):
            history.append({"role": "user", "content": turn["prompt"]})
            res = await call_chat(client, http, model_id, list(history),
                                  max_tokens=int(cfg.get("max_tokens", 600)),
                                  tag=f"raman:{convo['id']}:t{i}", temperature=0.3, timeout=150.0)
            text = res.get("text") or ""
            samples.append(_sample(f"{convo['id']}:t{i}", res, model_eval.score_raman_turn(turn, text)))
            if not res.get("ok"):
                break
            history.append({"role": "assistant", "content": text})
    return {"samples": samples}


async def task_vision(client: Client, http: httpx.AsyncClient, model_id: str,
                      cfg: Dict[str, Any]) -> Dict[str, Any]:
    import base64
    samples = []
    for item in cfg.get("items") or []:
        png = model_eval.render_wordcard_png(item["expect_words"])
        data_url = "data:image/png;base64," + base64.b64encode(png).decode()
        content = [{"type": "text", "text": item["prompt"]},
                   {"type": "image_url", "image_url": {"url": data_url}}]
        msgs: List[Dict[str, Any]] = []
        if cfg.get("system"):
            msgs.append({"role": "system", "content": cfg["system"]})
        msgs.append({"role": "user", "content": content})
        res = await call_chat(client, http, model_id, msgs,
                              max_tokens=int(cfg.get("max_tokens", 400)),
                              tag=f"vision:{item['id']}", temperature=0.1, timeout=180.0)
        samples.append(_sample(item["id"], res,
                               model_eval.score_vision(item, res.get("text") or "",
                                                       cfg.get("schema_keys") or [])))
    return {"samples": samples, "image_bytes": len(model_eval.render_wordcard_png(
        (cfg.get("items") or [{}])[0].get("expect_words") or ["LUCID"]))}


async def task_embeddings(client: Client, http: httpx.AsyncClient, model_id: str,
                          cfg: Dict[str, Any]) -> Dict[str, Any]:
    corpus = cfg["corpus"]
    queries = cfg["queries"]
    doc_res = await call_embeddings(client, http, model_id, [c["text"] for c in corpus],
                                   tag="embed:corpus", input_type="passage")
    if not doc_res["ok"]:
        doc_res = await call_embeddings(client, http, model_id, [c["text"] for c in corpus],
                                        tag="embed:corpus:no_input_type", input_type="passage",
                                        with_input_type=False)
    if not doc_res["ok"]:
        return {"samples": [_sample("embed:corpus", doc_res, None)],
                "reason": f"corpus embedding failed: {doc_res.get('error_category')}"}
    q_res = await call_embeddings(client, http, model_id, [q["text"] for q in queries],
                                 tag="embed:queries", input_type="query",
                                 with_input_type=doc_res.get("input_type_required") is not False)
    if not q_res["ok"]:
        return {"samples": [_sample("embed:queries", q_res, None)],
                "reason": f"query embedding failed: {q_res.get('error_category')}"}

    positions: List[Optional[int]] = []
    for qi, q in enumerate(queries):
        sims = sorted(((model_eval.cosine(q_res["vectors"][qi], doc_res["vectors"][di]), c["id"])
                       for di, c in enumerate(corpus)), reverse=True)
        order = [cid for _, cid in sims]
        positions.append(order.index(q["gold"]) if q["gold"] in order else None)
    metrics = model_eval.retrieval_metrics(positions, k=5)
    return {
        "samples": [_sample("embed:corpus", doc_res, None), _sample("embed:queries", q_res, None)],
        "retrieval": metrics,
        "dims": doc_res.get("dims"),
        "per_query_gold_rank": {q["id"]: positions[i] for i, q in enumerate(queries)},
    }


async def task_reranking(client: Client, http: httpx.AsyncClient, model_id: str,
                         cfg: Dict[str, Any], dataset_version: str) -> Dict[str, Any]:
    doc = model_eval.load_dataset(dataset_version)
    corpus = doc["tasks"]["embeddings"]["corpus"]
    queries = doc["tasks"]["embeddings"]["queries"]
    k = int(cfg.get("candidates_per_query", 5))
    by_id = {c["id"]: c["text"] for c in corpus}
    ids = [c["id"] for c in corpus]
    samples, positions = [], []
    for qi, q in enumerate(queries):
        # Deterministic candidate set: the gold passage plus the next k-1 ids cyclically.
        cand = [q["gold"]] + [ids[(ids.index(q["gold"]) + j) % len(ids)] for j in range(1, k)]
        cand = list(dict.fromkeys(cand))[:k]
        order_in = cand[:]
        random.Random(hash(q["id"]) & 0xFFFF).shuffle(order_in)
        res = await call_rerank(client, http, model_id, q["text"], [by_id[c] for c in order_in],
                                tag=f"rerank:{q['id']}")
        samples.append(_sample(f"rerank:{q['id']}", res, None))
        if not res["ok"]:
            positions.append(None)
            continue
        ranked_ids = [order_in[r["index"]] for r in res["rankings"] if 0 <= r["index"] < len(order_in)]
        positions.append(ranked_ids.index(q["gold"]) if q["gold"] in ranked_ids else None)
    return {"samples": samples, "retrieval": model_eval.retrieval_metrics(positions, k=k),
            "per_query_gold_rank": {q["id"]: positions[i] for i, q in enumerate(queries)}}


def summarise_model(raw: Dict[str, Any], weights: Dict[str, float]) -> Dict[str, Any]:
    """Turn raw per-sample results into dimension scores and a composite, per task."""
    out = {k: raw[k] for k in ("model_id", "endpoint_type", "publisher", "capabilities",
                               "applicable_tasks")}
    out["tasks"] = {}
    for task, data in (raw.get("tasks") or {}).items():
        samples = data.get("samples") or []
        scored = [s for s in samples if s.get("score")]
        ok = [s for s in samples if s["ok"]]
        reliability = round(len(ok) / len(samples), 4) if samples else None
        lat = [s["latency_ms"] for s in ok if isinstance(s.get("latency_ms"), (int, float))]
        toks = [s["completion_tokens"] for s in ok if isinstance(s.get("completion_tokens"), int)]
        p50 = round(statistics.median(lat), 1) if lat else None
        tpi = round(statistics.mean(toks), 1) if toks else None

        def avg(field):
            vals = [s["score"][field] for s in scored
                    if isinstance((s.get("score") or {}).get(field), (int, float))]
            return round(statistics.mean(vals), 4) if vals else None

        dims: Dict[str, Optional[float]] = {
            "task_quality": avg("quality"),
            "factual_accuracy": avg("accuracy"),
            "schema_compliance": avg("schema"),
            "reliability": reliability,
            "latency": model_eval.normalise_latency(p50),
            "efficiency": model_eval.normalise_efficiency(tpi),
        }
        # Retrieval tasks are scored by their metrics, not by text checks.
        retrieval = data.get("retrieval")
        if retrieval and retrieval.get("mrr") is not None:
            dims["task_quality"] = retrieval["mrr"]
            dims["factual_accuracy"] = retrieval.get("recall_at_1")
            dims["schema_compliance"] = 1.0 if reliability else None

        comp = model_eval.composite(dims, weights)
        failed = sorted({c for s in scored for c in (s["score"].get("failed_checks") or [])})

        # No scored sample means the task was never actually evaluated. Reporting a composite here
        # would read as "evaluated and scored badly" when the truth is "the endpoint never answered".
        evaluated = bool(scored) or bool((data.get("retrieval") or {}).get("mrr") is not None)
        if not evaluated:
            errs = _count(s.get("error_category") for s in samples if not s["ok"])
            comp = {"score": None, "measured": [], "unmeasured": sorted(dims),
                    "weight_covered": 0.0}
            data = dict(data)
            data["reason"] = (data.get("reason") or
                              "not evaluated: every call failed before returning output (" +
                              ", ".join(f"{k}x{v}" for k, v in errs.items()) + ")")

        out["tasks"][task] = {
            "composite": comp["score"], "dimensions": dims, "weight_covered": comp["weight_covered"],
            "evaluated": evaluated,
            "measured_dimensions": comp["measured"], "unmeasured_dimensions": comp["unmeasured"],
            "samples": len(samples), "samples_ok": len(ok), "samples_scored": len(scored),
            "latency_p50_ms": p50, "latency_max_ms": max(lat) if lat else None,
            "tokens_per_item": tpi,
            "truncated_samples": sum(1 for s in samples if s.get("truncated")),
            "retrieval": retrieval, "dims_returned": data.get("dims"),
            "reason": data.get("reason") or data.get("aborted"),
            "failed_checks": failed,
            "errors": _count(s.get("error_category") for s in samples if not s["ok"]),
            "confidence": model_eval.confidence(len(scored) or len(samples)),
            "item_results": [{"item_id": s["item_id"], "ok": s["ok"],
                              "quality": (s.get("score") or {}).get("quality"),
                              "accuracy": (s.get("score") or {}).get("accuracy"),
                              "schema": (s.get("score") or {}).get("schema"),
                              "failed_checks": (s.get("score") or {}).get("failed_checks"),
                              "error_category": s.get("error_category"),
                              "latency_ms": s.get("latency_ms")} for s in samples],
        }
    return out


# --------------------------------------------------------------------------- #
# Artifacts
# --------------------------------------------------------------------------- #
def write(name: str, doc: Dict[str, Any]) -> str:
    os.makedirs(ARTIFACT_DIR, exist_ok=True)
    path = name if os.path.isabs(name) else os.path.join(ARTIFACT_DIR, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, sort_keys=True, ensure_ascii=False)
        f.write("\n")
    print(f"wrote {path}")
    return path


def read(name: str) -> Dict[str, Any]:
    path = name if os.path.isabs(name) else os.path.join(ARTIFACT_DIR, name)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("phase", choices=("discover", "probe", "bench"))
    p.add_argument("--max-calls", type=int, default=120, help="hard ceiling on outbound calls")
    p.add_argument("--rpm", type=int, default=24, help="requests per minute across all workers")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--dataset-version", default="v1")
    p.add_argument("--out", default=None)
    p.add_argument("--discovery", default=None)
    p.add_argument("--probe", default=None)
    p.add_argument("--only", default=None, help="comma-separated model ids (bench)")
    p.add_argument("--keep-raw", action="store_true", help="keep full raw outputs in the artifact")
    p.add_argument("--include-retired", action="store_true",
                   help="also re-check model ids the registry marks retired")
    args = p.parse_args()

    runner = {"discover": run_discover, "probe": run_probe, "bench": run_bench}[args.phase]
    try:
        asyncio.run(runner(args))
    except (CallCapReached, RateLimitCircuitOpen) as e:
        print(f"stopped: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
