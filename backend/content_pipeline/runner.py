"""Resumable batch generation through the existing AI gateway.

    plan cell   (category, subcategory, level) with a target (taxonomy.plan_rows)
    brainstorm  one call returns distinct briefs for a cell; briefs that duplicate existing or
                already-seen items are dropped before any record is written (no wasted calls)
    write       one call writes complete records for a few briefs; each record is built in the
                stored shape, validated and deduplicated; accepted ones are appended to
                <out>/accepted/<category>.jsonl, rejected ones (with reasons) to <out>/rejected/

Everything is checkpointed after every model call (<out>/state.json, written atomically), so a
run that stops (time limit, call or token cap, provider outage, cancelled job) resumes where it
left off and never regenerates an accepted item. Cells are visited round-robin so a partial run
still covers every subcategory and level evenly.

Routing: Task.PRACTICE_GENERATION, the existing content-generation route (default chain
nemotron-super-vl -> nemotron-bolt -> nemotron-lightning; admin-configurable). The gateway does
fallback, same-model retries, circuit breaking and token budgets; this runner adds pacing
(min interval between calls), a consecutive-failure stop, and per-call token accounting from the
gateway's own call records. NVIDIA's hosted endpoints have no published per-token price
(ai/pricing.py), so cost is reported as tokens, and as "unavailable" in currency.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from content_pipeline import dataset, dedup, prompts, records as R
from content_pipeline import normalize as nz
from content_pipeline.taxonomy import CATEGORIES, plan_rows

WRITE_BATCH = {"scenario": 1, "listening": 1, "comparison": 2, "word": 2}
DRILLS_PER_CALL = 8
BRAINSTORM_N = 15
MAX_TOKENS = {"brainstorm": 1500, "scenario": 3200, "listening": 3400, "comparison": 3200, "word": 4000, "drill": 3000,
              "precheck": 1800}
PRECHECK_REJECT = ("needs_correction", "blocked")
TEMPERATURE = {"brainstorm": 0.9, "write": 0.6}
SATURATE_AFTER = 4              # brainstorms in a row that yield nothing new
WORD_TOPIC = {"work-business": "business", "workplace-business": "business", "workplace": "business",
              "professional": "business", "academic-advanced": "academic"}


@dataclass
class Caps:
    max_calls: int = 200
    max_tokens: int = 3_000_000
    time_limit_s: float = 5 * 3600
    min_interval_s: float = 4.0
    max_consecutive_failures: int = 8
    rate_limit_backoff_s: float = 30.0      # first wait when every model in the chain was rate limited
    verify: bool = True             # second, independent model check (the existing content pre-review)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _items_of(data: Any) -> List[Any]:
    """The list a reply holds: "records" / "items", else the only list value, else a bare list."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("records", "items"):
            if isinstance(data.get(k), list):
                return data[k]
        lists = [v for v in data.values() if isinstance(v, list)]
        if len(lists) == 1:
            return lists[0]
    return []


def _require_records(text: str) -> None:
    """validate_text for the gateway: a reply without a usable list is a model failure, so the
    gateway tries the next model instead of counting an empty answer."""
    from ai.gateway import extract_json
    from ai.errors import MalformedOutput
    try:
        data = extract_json(text)
    except Exception:  # noqa: BLE001
        raise MalformedOutput("reply is not JSON")
    if not [x for x in _items_of(data) if isinstance(x, dict)]:
        raise MalformedOutput("no records in the reply")


class Runner:
    def __init__(self, out: Path, categories: List[str], *, call: Callable[..., Awaitable[Any]], caps: Caps,
                 run_id: str = "local", root: Path = dataset.ROOT, sleep=asyncio.sleep, clock=time.monotonic,
                 review_call: Optional[Callable[..., Awaitable[Any]]] = None):
        self.out, self.caps, self.call, self.run_id, self.root = Path(out), caps, call, run_id, root
        self.review_call = review_call
        self.sleep, self.clock = sleep, clock
        self.categories = [c for c in categories if c in CATEGORIES]
        for d in ("accepted", "rejected"):
            (self.out / d).mkdir(parents=True, exist_ok=True)
        self.state = self._load_state()
        self.ix: Dict[str, dedup.Index] = {}
        self.known_words = None
        self._last_call = 0.0

    # ------------------------------------------------------------------ state
    def _load_state(self) -> Dict[str, Any]:
        p = self.out / "state.json"
        if p.is_file():
            return json.loads(p.read_text())
        return {"run_ids": [], "calls": 0, "failed_calls": 0, "tokens": {"prompt": 0, "completion": 0, "total": 0,
                "estimated_total": 0}, "models": {}, "cells": {}, "seen": {}, "stopped": None}

    def _save(self) -> None:
        p = self.out / "state.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1, sort_keys=True))
        os.replace(tmp, p)

    def _append(self, sub: str, category: str, obj: Dict[str, Any]) -> None:
        with open(self.out / sub / f"{category}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False, sort_keys=True) + "\n")

    def _accepted_here(self, category: str) -> List[Dict[str, Any]]:
        p = self.out / "accepted" / f"{category}.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.is_file() else []

    def _index(self, category: str) -> dedup.Index:
        kind = CATEGORIES[category].kind
        if kind not in self.ix:
            ix = dataset.index(kind, root=self.root)
            for c in self.categories:
                if CATEGORIES[c].kind == kind:
                    for e in self._accepted_here(c):
                        ix.add(e["record"])
            self.ix[kind] = ix
        if kind == "word" and self.known_words is None:
            self.known_words = {nz.headword_key(w.get("headword")) for w in dataset.existing("word", root=self.root)}
        return self.ix[kind]

    def _words_of_type(self, entry_type: str) -> List[Dict[str, Any]]:
        if not hasattr(self, "_by_type"):
            self._by_type: Dict[str, List[Dict[str, Any]]] = {}
            words = dataset.existing("word", root=self.root) + [e["record"] for c in self.categories
                                                                  if CATEGORIES[c].kind == "word" for e in self._accepted_here(c)]
            for w in words:
                self._by_type.setdefault(w.get("entry_type") or "word", []).append(w)
        return self._by_type.get(entry_type, [])

    def _cell_key(self, row) -> str:
        return f"{row['category']}|{row['sub']}|{row['level']}"

    def _cell(self, row) -> Dict[str, Any]:
        return self.state["cells"].setdefault(self._cell_key(row), {"accepted": 0, "rejected": 0, "briefs": [],
                                                                      "empty_brainstorms": 0, "saturated": False})

    def _done_in_repo(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for c in self.categories:
            for e in dataset.load(c, self.root):
                m = e.get("meta", {})
                k = f"{c}|{m.get('sub')}|{e['record'].get('level') or e['record'].get('cefr')}"
                counts[k] = counts.get(k, 0) + 1
        return counts

    # ------------------------------------------------------------------ calls
    def _budget_left(self) -> Optional[str]:
        # caps apply to this run; the state's totals keep growing across resumed runs
        if self.state["calls"] - self._calls0 >= self.caps.max_calls:
            return "max_calls"
        t = self.state["tokens"]
        if t["total"] + t["estimated_total"] - self._tokens0 >= self.caps.max_tokens:
            return "max_tokens"
        if self.clock() - self._t0 >= self.caps.time_limit_s:
            return "time_limit"
        if self._consecutive_failures >= self.caps.max_consecutive_failures:
            return "provider_failures"
        return None

    async def _model(self, messages, *, max_tokens: int, temperature: float, stage: str, cell: str, review: bool = False):
        wait = self.caps.min_interval_s - (self.clock() - self._last_call)
        if wait > 0:
            await self.sleep(wait)
        self._last_call = self.clock()
        self.state["calls"] += 1
        rec = {"at": _now(), "stage": stage, "cell": cell, "ok": False}
        try:
            fn = self.review_call if review else self.call
            res = await fn(messages, max_tokens=max_tokens, temperature=temperature,
                           validate_text=None if review else _require_records)
        except Exception as e:  # noqa: BLE001  provider and budget errors: counted, never fatal by themselves
            self.state["failed_calls"] += 1
            self._consecutive_failures += 1
            rec["error"] = type(e).__name__
            for c in getattr(e, "calls", None) or []:
                self._account(c)
            rec["failed_models"] = [{"model": c.get("model"), "reason": str(c.get("reason") or "")[:60]}
                                    for c in getattr(e, "calls", None) or []]
            self._log(rec)
            retry_after = getattr(e, "retry_after", None)
            reasons = [str(f["reason"]) for f in rec["failed_models"]]
            if reasons and all(r in ("rate_limited", "model_degraded") for r in reasons):
                # the key's request budget, not the content: wait it out (doubling, at most 4 minutes)
                # instead of moving through the chain to weaker models and stopping the job
                self._consecutive_failures -= 1
                self._rate_waits += 1
                wait = min(self.caps.rate_limit_backoff_s * 2 ** min(self._rate_waits - 1, 3), 240.0)
                self.state["rate_limit_waits_s"] = self.state.get("rate_limit_waits_s", 0) + wait
                await self.sleep(max(wait, float(retry_after or 0)))
            elif retry_after:
                await self.sleep(min(float(retry_after), 120.0))
            return None
        for c in res.calls or []:
            self._account(c)
        self._consecutive_failures = 0
        self._rate_waits = 0
        rec.update(ok=True, model=res.model_key, provider=res.provider, fallback=res.fallback_used,
                   failed_models=[{"model": c.get("model"), "reason": str(c.get("reason") or "")[:60]}
                                  for c in res.calls or [] if not c.get("ok")])
        self._log(rec)
        return res

    def _account(self, c: Dict[str, Any]) -> None:
        u = c.get("usage") or {}
        t = self.state["tokens"]
        if u.get("estimated"):
            t["estimated_total"] += int(u.get("total") or 0)
        else:
            t["prompt"] += int(u.get("prompt") or 0)
            t["completion"] += int(u.get("completion") or 0)
            t["total"] += int(u.get("total") or 0)
        m = self.state["models"].setdefault(str(c.get("model") or "?"), {"calls": 0, "failures": 0, "tokens": 0})
        m["calls"] += 1
        m["failures"] += 0 if c.get("ok") else 1
        m["tokens"] += int(u.get("total") or 0)

    def _log(self, rec: Dict[str, Any]) -> None:
        with open(self.out / "calls.jsonl", "a") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")

    # ------------------------------------------------------------------ stages
    def _seen(self, kind: str) -> set:
        return set(self.state["seen"].setdefault(kind, []))

    def _mark_seen(self, kind: str, key: str) -> None:
        self.state["seen"].setdefault(kind, []).append(key)

    def _avoid(self, category: str, row) -> List[str]:
        kind = CATEGORIES[category].kind
        ix = self._index(category)
        labels = [k.split(":", 1)[1] for k in ix.keys]
        if kind == "word":
            # the model avoids what it is shown: show entries of the same type (all phrasal verbs, all idioms ...)
            store = CATEGORIES[category].sub(row["sub"]).store
            same = [nz.headword_key(w.get("headword")) for w in self._words_of_type(store)]
            return same[-200:] + [str(b.get("headword")) for b in self._cell(row)["briefs"]]
        pending = [str(b.get("title") or b.get("headword") or "/".join(b.get("headwords") or []))
                   for b in self._cell(row)["briefs"]]
        if kind == "comparison":
            labels = [k.replace("|", " / ") for k in labels]
        return labels[-70:] + pending

    async def _brainstorm(self, row) -> None:
        cat = CATEGORIES[row["category"]]
        sub = cat.sub(row["sub"])
        cell = self._cell(row)
        msgs = prompts.brainstorm(cat.kind, category_label=cat.label, sub_label=sub.label, sub_brief=sub.brief,
                                  level=row["level"], n=BRAINSTORM_N, avoid=self._avoid(row["category"], row),
                                  entry_type=sub.store if cat.kind == "word" else "")
        res = await self._model(msgs, max_tokens=MAX_TOKENS["brainstorm"], temperature=TEMPERATURE["brainstorm"],
                                stage="brainstorm", cell=self._cell_key(row))
        items = _items_of(res.data) if res else None
        new = 0
        ix, seen = self._index(row["category"]), self._seen(cat.kind)
        for b in items or []:
            if not isinstance(b, dict):
                continue
            try:
                key = dedup.brief_key(cat.kind, b)
            except (TypeError, ValueError, AttributeError):
                continue
            if key.endswith(":") or key in seen or key in ix.keys:
                continue
            probe = {"title": b.get("title"), "headwords": b.get("headwords"), "headword": b.get("headword")}
            if cat.kind in ("scenario", "listening") and ix.check(probe):
                continue
            if cat.kind == "word" and nz.headword_key(b.get("headword")) in (self.known_words or set()):
                continue
            if cat.kind == "word" and sub.store == "phrasal_verb":
                from expressions import PARTICLES
                words = nz.headword_key(b.get("headword")).split()
                if len(words) < 2 or not set(words[1:]) <= PARTICLES:
                    continue                                  # "close a deal" is a collocation, not a phrasal verb
            seen.add(key)
            self._mark_seen(cat.kind, key)
            cell["briefs"].append({k: b[k] for k in ("title", "situation", "headwords", "why", "headword", "meaning") if k in b})
            new += 1
        if res is not None:
            cell["empty_brainstorms"] = 0 if new else cell["empty_brainstorms"] + 1
            if cell["empty_brainstorms"] >= SATURATE_AFTER:
                cell["saturated"] = True

    def _rid(self, kind: str, r: Dict[str, Any], level: str, ix: dedup.Index) -> str:
        if kind == "scenario":
            base = "lib-" + nz.slug(r.get("title"), 60)
        elif kind == "listening":
            base = "ls-" + nz.slug(r.get("title"), 60)
        elif kind == "comparison":
            base = ("lib-" + "-vs-".join(nz.slug(h, 24) for h in r.get("headwords") or []))[:76].rstrip("-")
        else:
            base = "lr-" + nz.slug(r.get("text") or "-".join(r.get("pair") or []), 50)
        rid, n = base, 2
        if rid in ix.ids:
            rid = f"{base}-{level.lower()}"
        while rid in ix.ids:
            rid, n = f"{base}-{n}", n + 1
        return rid

    async def _precheck(self, kind: str, r: Dict[str, Any], cell: str) -> Optional[Dict[str, Any]]:
        """The existing editorial pre-review (ai/tasks/content_review.py, route content_review) as a
        second opinion before acceptance. Listening exercises are checked in article form (transcript
        as body); drills have no reviewer kind and stay flagged for expert pronunciation review."""
        if not self.caps.verify or self.review_call is None or kind == "drill":
            return None
        from ai.tasks import content_review as cr
        ck = "article" if kind == "listening" else kind
        item = r
        if kind == "listening":
            item = {"id": r["id"], "title": r["title"], "level": r["level"],
                    "body": "\n".join(f"{t['speaker']}: {t['text']}" for t in r["transcript"]),
                    "questions": [{"question": q["prompt"], "options": q["options"], "answer": q["answer"],
                                   "explanation": q["explanation"]} for q in r["questions"]]}
        msgs = cr.build_messages(ck, item)
        if kind == "word" and r.get("practice_items"):
            msgs[-1]["content"] += ("\nAlso check these practice exercises (answer = index of the right option): "
                                    + json.dumps(r["practice_items"], ensure_ascii=False)
                                    + "\nIf an exercise has more than one correct option, a wrong answer key, or an "
                                    "unnatural sentence, add an issue with field \"practice_items\" and severity \"high\".")
        res = await self._model(msgs, max_tokens=MAX_TOKENS["precheck"], temperature=0.1, stage="precheck",
                                cell=cell, review=True)
        if res is None:
            return {"outcome": "unavailable"}
        try:
            parsed = cr.parse_result(ck, item, res.data)
        except Exception:  # noqa: BLE001  an unusable review is "unavailable", never a pass
            return {"outcome": "unavailable", "model": res.model_key}
        checks = {**parsed["checks"], **cr.rule_checks(ck, item, ())}
        blocking = [] if kind == "listening" else cr.gate_blocking(ck, item)
        outcome = cr.decide(checks, parsed["issues"], blocking, parsed["uncertainties"], parsed["confidence"])
        return {"outcome": outcome, "model": res.model_key, "prompt_version": cr.PROMPT_VERSION,
                "confidence": parsed["confidence"], "failed_checks": sorted(c for c, v in checks.items() if v["status"] == "fail"),
                "issues": parsed["issues"][:5], "uncertainties": parsed["uncertainties"][:3]}

    async def _accept_or_reject(self, row, r: Dict[str, Any], res, brief: Optional[Dict[str, Any]]) -> None:
        cat = CATEGORIES[row["category"]]
        cell = self._cell(row)
        ix = self._index(row["category"])
        try:
            v = R.validate_word(r, known_headwords=self.known_words) if cat.kind == "word" else R.VALIDATORS[cat.kind](r)
        except Exception as e:  # noqa: BLE001  one malformed record never ends the run
            v = {"ok": False, "problems": [f"validator_error:{type(e).__name__}"], "flags": []}
        d = ix.check(r) if v["ok"] else None
        meta = {"sub": row["sub"], "level": row["level"], "model": res.model_key, "provider": res.provider,
                "served_model": getattr(res, "served_model", None), "fallback_used": res.fallback_used,
                "generated_at": _now(), "prompt_version": prompts.PROMPT_VERSION, "run_id": self.run_id,
                "brief": brief}
        if not v["ok"] or d:
            cell["rejected"] += 1
            self._append("rejected", row["category"], {"record": r, "meta": meta, "problems": v["problems"], "duplicate": d})
            return
        pre = await self._precheck(cat.kind, r, self._cell_key(row))
        flags = list(v["flags"])
        if pre:
            meta["precheck"] = pre
            if pre["outcome"] in PRECHECK_REJECT:
                cell["rejected"] += 1
                self._append("rejected", row["category"], {"record": r, "meta": meta, "problems": [f"ai_precheck:{pre['outcome']}"]})
                return
            if pre["outcome"] != "ready_for_human_review":
                flags.append(f"ai_precheck_{pre['outcome']}")
        ix.add(r)
        if cat.kind == "word":
            self.known_words.add(nz.headword_key(r.get("headword")))
            self._words_of_type(r.get("entry_type") or "word").append(r)
        cell["accepted"] += 1
        self._append("accepted", row["category"], {"record": r, "meta": {**meta, "validation": {"flags": sorted(set(flags))},
                                                                             "content_hash": nz.content_hash(r)}})

    async def _write(self, row) -> None:
        cat = CATEGORIES[row["category"]]
        sub = cat.sub(row["sub"])
        cell = self._cell(row)
        n = WRITE_BATCH[cat.kind]
        briefs, cell["briefs"] = cell["briefs"][:n], cell["briefs"][n:]
        msgs = prompts.write(cat.kind, briefs, level=row["level"], sub_label=sub.label,
                             entry_type=sub.store if cat.kind == "word" else "", genre=sub.store)
        res = await self._model(msgs, max_tokens=MAX_TOKENS[cat.kind], temperature=TEMPERATURE["write"],
                                stage="write", cell=self._cell_key(row))
        if res is None:
            cell["briefs"] = briefs + cell["briefs"]          # retry these briefs later
            return
        got = _items_of(res.data)
        ix = self._index(row["category"])
        for i, raw in enumerate(got or []):
            if not isinstance(raw, dict):
                continue
            brief = briefs[i] if i < len(briefs) else None
            try:
                if cat.kind == "scenario":
                    r = R.build_scenario(raw, rid=self._rid("scenario", raw, row["level"], ix), category=sub.store, level=row["level"])
                elif cat.kind == "comparison":
                    r = R.build_comparison(raw, rid=self._rid("comparison", raw, row["level"], ix), level=row["level"])
                elif cat.kind == "listening":
                    r = R.build_listening(raw, rid=self._rid("listening", raw, row["level"], ix), genre=sub.store, level=row["level"])
                else:
                    r = R.build_word(raw, entry_type=sub.store, level=row["level"], topic=WORD_TOPIC.get(sub.slug, "everyday"))
            except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
                cell["rejected"] += 1
                self._append("rejected", row["category"], {"raw": raw, "problems": [f"build:{type(e).__name__}"]})
                continue
            await self._accept_or_reject(row, r, res, brief)

    async def _drills(self, row) -> None:
        cat = CATEGORIES[row["category"]]
        sub = cat.sub(row["sub"])
        cell = self._cell(row)
        ix = self._index(row["category"])
        avoid = [k.split(":", 2)[-1] for k in ix.keys if k.startswith(f"d:{sub.store}:")]
        msgs = prompts.drills(sub.store, sub_label=sub.label, level=row["level"], n=DRILLS_PER_CALL, avoid=avoid)
        res = await self._model(msgs, max_tokens=MAX_TOKENS["drill"], temperature=TEMPERATURE["write"],
                                stage="write", cell=self._cell_key(row))
        if res is None:
            return
        before = cell["accepted"]
        for raw in _items_of(res.data):
            if not isinstance(raw, dict):
                continue
            pre = R.build_drill(raw, rid="tmp", focus=sub.store, level=row["level"])
            r = R.build_drill(raw, rid=self._rid("drill", pre, row["level"], ix), focus=sub.store, level=row["level"])
            await self._accept_or_reject(row, r, res, None)
        cell["empty_brainstorms"] = 0 if cell["accepted"] > before else cell["empty_brainstorms"] + 1
        if cell["empty_brainstorms"] >= SATURATE_AFTER:
            cell["saturated"] = True

    # ------------------------------------------------------------------ main loop
    async def run(self) -> Dict[str, Any]:
        self._t0 = self.clock()
        self._consecutive_failures = 0
        self._rate_waits = 0
        self._calls0 = self.state["calls"]
        self._tokens0 = self.state["tokens"]["total"] + self.state["tokens"]["estimated_total"]
        self.state["run_ids"].append(self.run_id)
        self.state["stopped"] = None
        if self.state.get("prompt_version") != prompts.PROMPT_VERSION:
            # new prompts may find what the old ones could not: saturation is re-tested
            for cell in self.state["cells"].values():
                cell["saturated"], cell["empty_brainstorms"] = False, 0
            self.state["prompt_version"] = prompts.PROMPT_VERSION
        rows = [r for r in plan_rows() if r["category"] in self.categories]
        repo = self._done_in_repo()
        # accepted counts always come from the files present: a restored checkpoint without its
        # accepted/ files (CI) starts from what the repository already holds, never double counts
        here: Dict[str, int] = {}
        for c in self.categories:
            for e in self._accepted_here(c):
                k = f"{c}|{e['meta'].get('sub')}|{e['meta'].get('level')}"
                here[k] = here.get(k, 0) + 1
        for k, cell in self.state["cells"].items():
            cell["accepted"] = here.get(k, 0)
        order = sorted(rows, key=lambda r: (r["level"], r["category"], r["sub"]))
        while True:
            open_rows = []
            for r in order:
                c = self._cell(r)
                if not c["saturated"] and repo.get(self._cell_key(r), 0) + c["accepted"] < r["target"]:
                    open_rows.append(r)
            if not open_rows:
                self.state["stopped"] = "all_targets_met_or_saturated"
                break
            stop = None
            for r in open_rows:                                   # one unit of work per cell, round-robin
                stop = self._budget_left()
                if stop:
                    break
                kind = CATEGORIES[r["category"]].kind
                if kind == "drill":
                    await self._drills(r)
                elif not self._cell(r)["briefs"]:
                    await self._brainstorm(r)
                else:
                    await self._write(r)
                self._save()
            if stop:
                self.state["stopped"] = stop
                break
        self._save()
        return self.report()

    def report(self) -> Dict[str, Any]:
        cats: Dict[str, Dict[str, int]] = {}
        for k, c in self.state["cells"].items():
            cat = k.split("|", 1)[0]
            agg = cats.setdefault(cat, {"accepted": 0, "rejected": 0, "saturated_cells": 0, "pending_briefs": 0})
            agg["accepted"] += c["accepted"]
            agg["rejected"] += c["rejected"]
            agg["saturated_cells"] += int(c["saturated"])
            agg["pending_briefs"] += len(c["briefs"])
        return {"stopped": self.state["stopped"], "calls": self.state["calls"], "failed_calls": self.state["failed_calls"],
                "tokens": self.state["tokens"], "models": self.state["models"], "categories": cats,
                "cost": {"currency": "unavailable", "reason": "NVIDIA hosted endpoints publish no per-token price (ai/pricing.py)"}}


def review_call():
    """The existing pre-review route: Task.CONTENT_REVIEW (default chain super-vl, lightning, bolt)."""
    from ai.gateway import gateway
    from ai.schemas import Task

    async def call(messages, *, max_tokens, temperature, validate_text=None):
        return await gateway.run_json(Task.CONTENT_REVIEW, messages, max_tokens=max_tokens, temperature=temperature,
                                      admin_id="script:content-pipeline")
    return call


def gateway_call(prefer_model: Optional[str] = None):
    """The production route: Task.PRACTICE_GENERATION through ai.gateway (fallback, retries, breaker, budgets)."""
    from ai.gateway import gateway
    from ai.schemas import Task

    async def call(messages, *, max_tokens, temperature, validate_text):
        return await gateway.run_json(Task.PRACTICE_GENERATION, messages, max_tokens=max_tokens, temperature=temperature,
                                      prefer_model=prefer_model, admin_id="script:content-pipeline", validate_text=validate_text)
    return call
