"""Publish exactly the reviewed Listen & Repeat drills in the editorial ledger, with checks.

    # read-only: what would happen (default)
    VOCABIST_ADMIN_TOKEN=... python tools/editorial_drills_publish.py plan --api https://<api-host> --out report.json

    # writes: publish only the ledger ids that pass every check
    VOCABIST_ADMIN_TOKEN=... python tools/editorial_drills_publish.py publish --api https://<api-host> \\
        --confirm publish-reviewed-drills --expect-count 30 --out report.json

    # writes: reject (archive) the corrupt duplicate, separately approved
    VOCABIST_ADMIN_TOKEN=... python tools/editorial_drills_publish.py reject-duplicate --api https://<api-host> \\
        --confirm reject-lr-ship-sheap --out report.json

The token is an admin's own session token (sign in to the app as the admin). It is read from the
environment, never from the command line, and never printed or written to the report. The tool
talks only to the public admin API, so the server's own gate (reviewed=true, drill_readiness,
REVIEW-only transitions, audit log) stays authoritative.

Checks before each publish call, all required (otherwise the id is skipped and reported):
  * the id is in the ledger, with verdict "approved_for_publication";
  * the admin API returns the stored row, its status is REVIEW (PUBLISHED is reported as
    already published and left alone), it was not edited since import;
  * the stored text, tip, examples and pair equal the ledger (what the editor reviewed);
  * the server's readiness has no blocking problem other than AI_NOT_REVIEWED (which
    reviewed=true clears);
  * no other stored drill has the same focus and text (no duplicate learner-visible drill).
After publishing, the learner endpoint /api/drills is paged completely and checked: every ledger id
published and visible once, no duplicate id, and no REVIEW id visible.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
LEDGER = HERE.parent / "content_library" / "v2" / "editorial" / "listen_repeat_initial_review.json"
DUPLICATE_ID = "lr-ship-sheap"
DUPLICATE_REASON = "Corrupt duplicate of lr-ship-sheep ('sheap' is not a word); removed from the source dataset."
COMPARED = ("text", "tip", "examples", "pair", "focus", "level")
Call = Callable[[str, str, Optional[Dict[str, Any]]], Tuple[int, Any]]


def load_ledger(path: Path = LEDGER) -> List[Dict[str, Any]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    entries = doc["entries"]
    ids = [e["id"] for e in entries]
    if len(ids) != len(set(ids)):
        raise SystemExit("ledger has duplicate ids")
    return entries


def http_caller(api: str, token: str, timeout: float = 30.0) -> Call:
    base = api.rstrip("/")
    if not base.startswith("https://") and not base.startswith("http://127.0.0.1") and not base.startswith("http://localhost"):
        raise SystemExit("--api must be https:// (or a local http address)")

    def call(method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Tuple[int, Any]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=data, method=method,
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                                              "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return r.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, {"detail": raw[:300].decode(errors="replace")}
    return call


def _norm(v: Any) -> Any:
    return v if v not in ("", []) else None


def check_one(admin: Call, entry: Dict[str, Any]) -> Dict[str, Any]:
    rid = entry["id"]
    out: Dict[str, Any] = {"id": rid, "ok": False, "problems": []}
    if str(entry.get("verdict") or "") != "approved_for_publication":
        out["problems"].append(f"ledger verdict is {entry.get('verdict')!r}")
    code, body = admin("GET", f"/api/admin/content/drills/{urllib.parse.quote(rid)}", None)
    if code != 200:
        out["problems"].append(f"admin GET returned {code}")
        return out
    stored = body.get("stored") or {}
    status = stored.get("status") or (body.get("item") or {}).get("status")
    out["status"] = status
    if not stored:
        out["problems"].append("not stored in the database (not imported)")
        return out
    if status == "PUBLISHED":
        out["already_published"] = True
    elif status != "REVIEW":
        out["problems"].append(f"status is {status}, not REVIEW")
    if (body.get("item") or {}).get("edited_since_import"):
        out["problems"].append("edited since import: review the stored row again")
    diffs = [k for k in COMPARED if k in entry and _norm(stored.get(k)) != _norm(entry.get(k))]
    if diffs:
        out["problems"].append(f"stored row differs from the reviewed ledger entry: {diffs}")
    blocking = [b.get("code") for b in (body.get("readiness") or {}).get("blocking") or []]
    other = [c for c in blocking if c != "AI_NOT_REVIEWED"]
    if other:
        out["problems"].append(f"publish gate blocks: {other}")
    out["ok"] = not out["problems"]
    return out


def find_duplicates(admin: Call, entries: List[Dict[str, Any]], learner: Optional[Call] = None) -> Dict[str, List[str]]:
    """Other drills with the same focus and text as a ledger entry: in the dataset the admin API
    lists (REVIEW or PUBLISHED), or already visible to learners (published rows that are not in
    the dataset, e.g. older imports)."""
    dup: Dict[str, List[str]] = {}
    visible: List[Dict[str, Any]] = []
    if learner is not None:
        offset = 0
        while True:
            code, body = learner("GET", f"/api/drills?offset={offset}&limit=50", None)
            if code != 200:
                break
            page = body.get("items") or []
            visible += page
            if not body.get("has_more") or not page:
                break
            offset += len(page)
    for e in entries:
        code, body = admin("GET", "/api/admin/content/drills?" + urllib.parse.urlencode({"q": e["text"], "limit": 50}), None)
        if code != 200:
            dup[e["id"]] = [f"listing failed ({code})"]
            continue
        same = [i["id"] for i in body.get("items") or [] if i["id"] != e["id"]
                and str(i.get("title") or "").strip().lower() == str(e["text"]).strip().lower()
                and i.get("group") == e.get("focus") and i.get("status") in ("REVIEW", "PUBLISHED")]
        same += [i["id"] for i in visible if i.get("id") != e["id"] and i.get("id") not in same
                 and str(i.get("text") or "").strip().lower() == str(e["text"]).strip().lower()
                 and i.get("focus") == e.get("focus")]
        if same:
            dup[e["id"]] = same
    return dup


def learner_drills(learner: Call) -> Tuple[List[str], Dict[str, Any]]:
    ids: List[str] = []
    texts: List[str] = []
    offset, meta = 0, {}
    while True:
        code, body = learner("GET", f"/api/drills?offset={offset}&limit=50", None)
        if code != 200:
            raise RuntimeError(f"/api/drills returned {code}")
        meta = {"available": body.get("available"), "audio_available": body.get("audio_available"), "total": body.get("total")}
        items = body.get("items") or []
        page = [i["id"] for i in items]
        ids += page
        texts += [f"{i.get('focus')}:{str(i.get('text') or '').strip().lower()}" for i in items]
        meta["duplicate_texts"] = sorted({t for t in texts if texts.count(t) > 1})
        if not body.get("has_more") or not page:
            return ids, meta
        offset += len(page)


def verify(admin: Call, learner: Call, ledger_ids: List[str]) -> Dict[str, Any]:
    visible, meta = learner_drills(learner)
    vis = set(visible)
    statuses = {}
    for rid in ledger_ids:
        code, body = admin("GET", f"/api/admin/content/drills/{urllib.parse.quote(rid)}", None)
        statuses[rid] = ((body or {}).get("stored") or {}).get("status") if code == 200 else f"http {code}"
    code, lst = admin("GET", "/api/admin/content/drills?limit=1", None)
    by_status = (lst or {}).get("by_status") if code == 200 else None
    review_visible = []
    if code == 200:
        rc, rv = admin("GET", "/api/admin/content/drills?status=REVIEW&limit=1000", None)
        review_ids = {i["id"] for i in (rv or {}).get("items") or []} if rc == 200 else set()
        review_visible = sorted(review_ids & vis)
    return {
        "learner": meta,
        "learner_visible_count": len(visible),
        "learner_duplicate_ids": sorted({i for i in visible if visible.count(i) > 1}),
        "ledger_ids_visible": sum(1 for i in ledger_ids if i in vis),
        "ledger_ids_published": sum(1 for s in statuses.values() if s == "PUBLISHED"),
        "ledger_ids_not_published": {k: v for k, v in statuses.items() if v != "PUBLISHED"},
        "visible_outside_ledger": sorted(vis - set(ledger_ids)),
        "review_ids_visible": review_visible,
        "admin_by_status": by_status,
    }


def plan(admin: Call, entries: List[Dict[str, Any]], learner: Optional[Call] = None) -> Dict[str, Any]:
    checks = [check_one(admin, e) for e in entries]
    dups = find_duplicates(admin, entries, learner)
    for c in checks:
        if c["id"] in dups:
            c["problems"].append(f"duplicate stored drill(s): {dups[c['id']]}")
            c["ok"] = False
    return {"ledger_entries": len(entries),
            "publishable": [c["id"] for c in checks if c["ok"] and not c.get("already_published")],
            "already_published": [c["id"] for c in checks if c.get("already_published") and c["ok"]],
            "blocked": {c["id"]: c["problems"] for c in checks if not c["ok"]},
            "checks": checks}


def publish(admin: Call, learner: Call, entries: List[Dict[str, Any]], expect_count: int) -> Dict[str, Any]:
    p = plan(admin, entries, learner)
    report: Dict[str, Any] = {"plan": p, "published": [], "results": {}}
    if p["blocked"]:
        report["result"] = "stopped_checks_failed_nothing_written"
        return report
    if len(p["publishable"]) + len(p["already_published"]) != expect_count:
        report["result"] = "stopped_count_differs_nothing_written"
        return report
    ledger_ids = {e["id"] for e in entries}
    for rid in p["publishable"]:
        assert rid in ledger_ids
        code, body = admin("POST", f"/api/admin/content/drills/{urllib.parse.quote(rid)}/publish", {"reviewed": True})
        report["results"][rid] = {"http": code, "status": (body or {}).get("status") if isinstance(body, dict) else None,
                                  "detail": (body or {}).get("detail") if isinstance(body, dict) and code != 200 else None}
        if code != 200:
            report["result"] = f"stopped_at_{rid}_http_{code}"
            report["verification"] = verify(admin, learner, [e["id"] for e in entries])
            return report
        report["published"].append(rid)
    report["verification"] = verify(admin, learner, [e["id"] for e in entries])
    v = report["verification"]
    ok = (v["ledger_ids_published"] == len(entries) and v["ledger_ids_visible"] == len(entries)
          and not v["learner_duplicate_ids"] and not v["review_ids_visible"] and not v["learner"].get("duplicate_texts"))
    report["result"] = "published_and_verified" if ok else "published_verification_failed"
    return report


def reject_duplicate(admin: Call) -> Dict[str, Any]:
    code, body = admin("GET", f"/api/admin/content/drills/{DUPLICATE_ID}", None)
    stored = (body or {}).get("stored") if code == 200 else None
    if not stored:
        return {"result": "not_stored_nothing_written", "http": code}
    if stored.get("status") == "ARCHIVED":
        return {"result": "already_archived_nothing_written"}
    if stored.get("status") != "REVIEW":
        return {"result": f"stopped_status_{stored.get('status')}_nothing_written"}
    code, body = admin("POST", f"/api/admin/content/drills/{DUPLICATE_ID}/reject", {"reason": DUPLICATE_REASON})
    return {"result": "rejected" if code == 200 else f"failed_http_{code}", "http": code,
            "detail": (body or {}).get("detail") if isinstance(body, dict) and code != 200 else None}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=["plan", "publish", "reject-duplicate"])
    ap.add_argument("--api", required=True)
    ap.add_argument("--confirm", default="")
    ap.add_argument("--expect-count", type=int, default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    token = os.environ.get("VOCABIST_ADMIN_TOKEN", "").strip()
    if not token:
        print("VOCABIST_ADMIN_TOKEN is not set (an admin's own session token)", file=sys.stderr)
        return 2
    call = http_caller(a.api, token)
    entries = load_ledger()
    if a.mode == "plan":
        rep = plan(call, entries, call)
        rep["result"] = "plan_only_nothing_written"
    elif a.mode == "publish":
        if a.confirm != "publish-reviewed-drills" or a.expect_count != len(entries):
            print(f"publish needs --confirm publish-reviewed-drills and --expect-count {len(entries)}", file=sys.stderr)
            return 2
        rep = publish(call, call, entries, a.expect_count)
    else:
        if a.confirm != f"reject-{DUPLICATE_ID}":
            print(f"reject-duplicate needs --confirm reject-{DUPLICATE_ID}", file=sys.stderr)
            return 2
        rep = reject_duplicate(call)
    text = json.dumps(rep, indent=1, sort_keys=True)
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
    summary = {k: (v if not isinstance(v, (list, dict)) else len(v)) for k, v in rep.items() if k != "checks"}
    print(json.dumps(summary, sort_keys=True))
    return 0 if str(rep.get("result", "")).startswith(("plan_only", "published_and_verified", "rejected", "already", "not_stored")) else 1


if __name__ == "__main__":
    sys.exit(main())
