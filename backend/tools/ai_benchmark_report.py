"""Markdown report for tools/ai_model_benchmark.py results (pure; unit-tested)."""
from __future__ import annotations

from typing import Any, Dict, List


def _f(v, nd=1, pct=False):
    if v is None:
        return "-"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        return f"{v * 100:.{nd}f}%" if pct else (f"{v:.{nd}f}" if isinstance(v, float) else str(v))
    return str(v)


def _table(head: List[str], rows: List[List[Any]]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c).replace("|", "/") for c in r) + " |")
    return "\n".join(out)


def write_report(R: Dict[str, Any]) -> str:
    L: List[str] = []
    L.append("# Vocabist AI model benchmark (live, NVIDIA API Catalog)")
    L.append(f"Run {R.get('started')} - {R.get('finished')}; base {R.get('base_url')}; "
             f"{R.get('calls', {}).get('total')} outbound calls; limits {R.get('config')}.")
    d = R.get("discovery", {})
    L.append(f"\n`GET /v1/models`: HTTP {d.get('status')}, {d.get('count')} models listed.")

    L.append("\n## Inventory and endpoint availability\n")
    rows = []
    for r in R.get("inventory", []):
        p = r.get("probe") or {}
        rows.append([r["group"], r["label"], f"`{r['model_id']}`", r["publisher"], r["kind"],
                     _f(r.get("listed_in_v1_models")), p.get("status"), p.get("http") or "-", p.get("ms") or "-",
                     p.get("dims") or "", (p.get("detail") or "")[:90]])
    L.append(_table(["grp", "model", "id", "publisher", "kind", "in /v1/models", "probe", "HTTP", "ms", "dims",
                     "detail"], rows))

    voc = R.get("vocabulary", {})
    if voc:
        L.append("\n## Vocabulary generation\n")
        L.append("Weights: definition 25, example 20, difficulty 15, JSON 15, uniqueness 15, latency/reliability 10. "
                 "Definition and example blend deterministic checks (50%) with an LLM judge from a different "
                 "model (50%, first samples only); difficulty blends claimed CEFR, word frequency (wordfreq Zipf) "
                 "and part of speech.\n")
        rows = []
        for k, v in sorted(voc.items(), key=lambda kv: -(kv[1].get("stage2") or kv[1]["stage1"])["score"]):
            s = v.get("stage2") or v["stage1"]
            p = s["parts"]
            rows.append([f"`{v['model_id']}`", s["samples"], s["score"], _f(p["definition"], 2), _f(p["example"], 2),
                         _f(p["difficulty"], 2), _f(p["json"], 2), _f(p["uniqueness"], 2), _f(p["latency"], 2),
                         f"{s['new_unique']}/{s['expected']}", s["bank_duplicates"], s["self_duplicates"],
                         _f(s["median_s"], 1), _f(s["p95_s"], 1), s["tokens"], s["tokens_per_new_word"] or "-"])
        L.append(_table(["model", "samples", "score", "def", "ex", "diff", "json", "uniq", "lat", "new unique",
                         "bank dup", "self dup", "median s", "p95 s", "tokens", "tokens/new word"], rows))

    er = R.get("engine_runs") or {}
    if er:
        L.append("\n## Controlled 100-word runs (production engine, in memory, A1 / IELTS / noun)\n")
        rows = [[k, v.get("status"), v.get("stop_reason"), v.get("valid_count"), v.get("generated_count"),
                 v.get("duplicate_count"), v.get("invalid_count"), v.get("batches"), v.get("failed_batches"),
                 (v.get("tokens") or {}).get("total"), v.get("seconds")] for k, v in er.items()]
        L.append(_table(["model", "status", "stop", "new", "candidates", "dup", "rejected", "batches", "failed",
                         "tokens", "s"], rows))
    ol = R.get("old_loop_replay")
    if ol:
        L.append(f"\nOld loop replay ({ol.get('model')}): {ol.get('status')}, new {ol.get('new')} of "
                 f"{ol.get('requested')}, candidates {ol.get('generated')}, duplicates {ol.get('duplicates')}, "
                 f"batches {ol.get('batches')}.")

    wl = R.get("workloads") or {}
    if wl:
        L.append("\n## Other text workloads (0-100)\n")
        rows = [[k, _f((w.get("coach") or {}).get("score")), _f((w.get("quiz") or {}).get("score")),
                 _f((w.get("reasoning") or {}).get("score")), _f((w.get("flashcards") or {}).get("score")),
                 _f((w.get("vision_extract") or {}).get("recall"), 2)] for k, w in wl.items()]
        L.append(_table(["model", "AI coach", "quiz", "reasoning", "flashcards*", "vision recall"], rows))
        L.append("\n*flashcards: prospective workload (no Vocabist feature yet).")

    tr = R.get("translation") or {}
    if tr:
        L.append("\n## Translation (6 sentences x fr/es/de, chrF vs one reference)\n")
        L.append(_table(["model", "chrF", "target language ok", "median ms", "errors"],
                        [[k, v.get("chrf"), _f(v.get("lang_ok"), 1, pct=True), _f(v.get("median_ms"), 0),
                          len(v.get("errors") or [])] for k, v in tr.items()]))

    emb = R.get("embeddings") or {}
    if emb:
        L.append(f"\n## Embeddings ({R.get('retrieval_set')})\n")
        L.append(_table(["model", "dims", "recall@1", "recall@5", "MRR", "doc ms", "query ms"],
                        [[k, v.get("dims"), v.get("recall@1"), v.get("recall@5"), v.get("mrr"),
                          v.get("doc_median_ms"), v.get("query_median_ms")] for k, v in emb.items()]))
    rr = R.get("reranking") or {}
    if rr:
        L.append("\n## Reranking (top 20 from embed-1b)\n")
        L.append(_table(["model", "recall@1", "recall@5", "MRR", "median ms"],
                        [[k, v.get("recall@1"), v.get("recall@5"), v.get("mrr"), v.get("median_ms", "-")]
                         for k, v in rr.items()]))
    sp = R.get("specialists") or {}
    if sp:
        L.append("\n## Specialist endpoints\n")
        for k, v in sp.items():
            summary = {kk: vv for kk, vv in v.items() if kk not in ("rows", "endpoints", "output")}
            L.append(f"- `{k}`: {summary}")
            for t in v.get("endpoints") or []:
                L.append(f"  - tried {t.get('endpoint')}: HTTP {t.get('http')} {t.get('detail', '')[:100]}")
    if R.get("notes"):
        L.append("\n## Notes\n" + "\n".join(f"- {n}" for n in R["notes"]))
    return "\n".join(L) + "\n"
