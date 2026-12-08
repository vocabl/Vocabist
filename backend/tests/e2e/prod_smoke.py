"""Learner-only smoke test of a deployed Vocabist API (used by prod-db-migrations.yml).

    python tests/e2e/prod_smoke.py --api https://vocabist-api-staging.onrender.com --out DIR

It creates ONE throwaway account (vocabist-smoke-<random>@example.com, random password),
uses only learner endpoints with that account, and deletes the account at the end through
POST /api/account/delete, which removes its sessions, progress, events and profile. It
never signs in as anyone else, calls no admin endpoint and changes no content.
Passwords and tokens are masked in the GitHub log and never written to the results file.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import uuid
from pathlib import Path

import httpx

TIMEOUT = httpx.Timeout(90.0, connect=30.0)    # a sleeping Render instance takes a while to wake


def _mask(value: str) -> None:
    if value and os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::add-mask::{value}", flush=True)


def result(check: str, ok, detail="") -> dict:
    return {"check": check, "ok": bool(ok), "detail": str(detail)[:300]}


def health(api: str) -> dict:
    try:
        h = httpx.get(api + "/healthz", timeout=TIMEOUT)
        r = httpx.get(api + "/readyz", timeout=TIMEOUT)
        db_ok = r.status_code == 200 and r.json().get("checks", {}).get("database") is True
        return {"ok": h.status_code == 200 and db_ok, "healthz": h.status_code, "readyz": r.status_code}
    except httpx.HTTPError as e:
        return {"ok": False, "error": type(e).__name__}


class TestAccount:
    def __init__(self, api: str, say=print, mask=_mask):
        self.api = api.rstrip("/") + "/api"
        self.say, self.mask = say, mask
        self.email = f"vocabist-smoke-{uuid.uuid4().hex[:12]}@example.com"
        self.password = "Smoke-" + secrets.token_urlsafe(18)
        self.mask(self.password)
        self.token = None
        self.user_id = None
        self.c = httpx.Client(base_url=self.api, timeout=TIMEOUT)

    def h(self, token=None):
        t = token or self.token
        return {"Authorization": f"Bearer {t}"} if t else {}

    def _token(self, r):
        tok = r.json().get("token") if r.status_code == 200 else None
        if tok:
            self.mask(tok)
        return tok

    def register(self):
        r = self.c.post("/auth/register", json={"email": self.email, "password": self.password, "name": "Vocabist Smoke Test"})
        self.token = self._token(r)
        if self.token:
            self.user_id = (r.json().get("user") or {}).get("user_id")
        self.say(f"test account {'created' if self.token else 'NOT created (HTTP %s)' % r.status_code}")
        return self.user_id

    def login(self):
        return self._token(self.c.post("/auth/login", json={"email": self.email, "password": self.password}))

    def me(self, token=None) -> bool:
        r = self.c.get("/auth/me", headers=self.h(token))
        return r.status_code == 200 and (r.json().get("user") or {}).get("user_id") == self.user_id

    def get(self, p, token=None, **kw):
        return self.c.get(p, headers=self.h(token), **kw)

    def post(self, p, json=None, token=None, **kw):
        return self.c.post(p, headers=self.h(token), json=json, **kw)

    def patch(self, p, json=None):
        return self.c.patch(p, headers=self.h(), json=json)

    def delete(self) -> bool:
        """Delete the throwaway account. Never raises: retried once; a leftover account is reported."""
        if not self.user_id:
            return True
        for _ in range(2):
            try:
                tok = self.login() or self.token
                r = self.c.post("/account/delete", headers=self.h(tok), json={"password": self.password})
                gone = self.c.post("/auth/login", json={"email": self.email, "password": self.password}).status_code == 401
                if r.status_code == 200 and gone:
                    self.say("test account deleted")
                    self.user_id = None
                    return True
            except httpx.HTTPError:
                pass
        self.say(f"test account NOT deleted: remove {self.email} manually (Settings -> Delete account, or support)")
        return False


def _safe(results, name, fn):
    try:
        ok, detail = fn()
    except Exception as e:      # a crash in one check is a failed check, not a crashed run
        ok, detail = False, f"{type(e).__name__}: {str(e)[:200]}"
    results.append(result(name, ok, detail))
    return ok


def quick(api: str, say=print) -> list:
    """Service-role access through the API after migration 019."""
    res = []
    hz = health(api)
    res.append(result("healthz and readyz (database reachable)", hz["ok"], hz))
    a = TestAccount(api, say)
    try:
        _safe(res, "register a test account", lambda: (bool(a.register()), ""))
        _safe(res, "GET /api/auth/me", lambda: (a.me(), ""))
        _safe(res, "GET /api/profile", lambda: (a.get("/profile").status_code == 200, ""))
        def prefs():
            r = a.patch("/preferences", {"preferences": {"time_format": "24h"}})
            g = a.get("/preferences")
            return (r.status_code == 200 and g.status_code == 200 and g.json()["preferences"].get("time_format") == "24h",
                    f"PATCH {r.status_code}, GET {g.status_code}")
        _safe(res, "preferences save and read back", prefs)
    finally:
        res.append(result("test account deleted", a.delete()))
    return res


def full(api: str, say=print) -> list:
    res = []
    hz = health(api)
    res.append(result("1. health and readiness", hz["ok"], hz))
    a = TestAccount(api, say)
    st = {}
    try:
        _safe(res, "2. auth providers", lambda: (a.get("/auth/providers").status_code == 200, ""))
        _safe(res, "2. register (new account)", lambda: (bool(a.register()), ""))
        _safe(res, "2. GET /api/auth/me with the session", lambda: (a.me(), ""))
        _safe(res, "2. wrong password refused (401)", lambda: (
            a.c.post("/auth/login", json={"email": a.email, "password": "wrong-password-1"}).status_code == 401, ""))
        def second_login():
            st["t2"] = a.login()
            return bool(st["t2"]) and st["t2"] != a.token and a.me(st["t2"]), ""
        _safe(res, "2. sign in again (second session) and /auth/me", second_login)
        _safe(res, "14. capabilities without a session: 401 by design",
              lambda: (a.c.get("/capabilities").status_code == 401, ""))
        _safe(res, "14. capabilities with a session", lambda: (
            a.get("/capabilities").status_code == 200 and "capabilities" in a.get("/capabilities").json(), ""))

        def prefs():
            g = a.get("/preferences")
            r1 = a.patch("/preferences", {"preferences": {"time_format": "24h", "timezone_mode": "manual", "timezone": "Asia/Kolkata"}})
            r2 = a.patch("/preferences", {"daily_minutes": 15})
            return (g.status_code == 200 and r1.status_code == 200 and r2.status_code == 200
                    and r1.json()["preferences"]["time_format"] == "24h" and r2.json()["daily_minutes"] == 15,
                    f"GET {g.status_code}, PATCH {r1.status_code}/{r2.status_code} {r1.text[:120]}")
        _safe(res, "3. preferences read and save", prefs)

        def onboarding():
            r = a.post("/onboarding", {"reason": "work", "level": "B1", "daily_minutes": 10,
                                       "preferences": {"english_variant": "british"}})
            me = a.get("/auth/me").json()["user"]
            return r.status_code == 200 and me.get("onboarded") is True, f"HTTP {r.status_code} {r.text[:120]}"
        _safe(res, "4. onboarding with preferences", onboarding)

        def persisted():
            t3 = a.login()
            p = a.get("/preferences", token=t3).json()
            prefs_ = p["preferences"]
            return (prefs_.get("time_format") == "24h" and prefs_.get("english_variant") == "british"
                    and prefs_.get("timezone") == "Asia/Kolkata" and p.get("daily_minutes") == 10,
                    {k: prefs_.get(k) for k in ("time_format", "english_variant", "timezone")} | {"daily_minutes": p.get("daily_minutes")})
        _safe(res, "4. preferences persist across sign-in", persisted)

        _safe(res, "5. daily plan for today", lambda: (a.get("/plan/today").status_code == 200, a.get("/plan/today").text[:150]))
        _safe(res, "5. home summary", lambda: (a.get("/home/summary").status_code == 200, ""))

        def practice():
            st["xp0"] = a.get("/profile").json()["profile"].get("xp", 0)
            rid = "smoke" + uuid.uuid4().hex[:12]
            r = a.post(f"/practice/start?source=new&request_id={rid}&include_answers=true")
            if r.status_code != 200 or not r.json().get("count"):
                return False, f"start HTTP {r.status_code} {r.text[:150]}"
            s = r.json()
            st["sid"], st["questions"] = s["session_id"], s["questions"]
            answered = correct = 0
            for i, q in enumerate(s["questions"]):
                if q.get("mode") == "sentence_usage":
                    continue
                ar = a.post("/practice/answer", {"word_id": q["word_id"], "mode": q["mode"], "answer": str(q.get("answer")),
                                                 "session_id": s["session_id"], "attempt_id": f"{s['session_id']}:{i}",
                                                 "response_time_ms": 1500, "tz": "UTC", "tz_offset": 0})
                if ar.status_code != 200:
                    return False, f"answer HTTP {ar.status_code} {ar.text[:150]}"
                answered += 1
                correct += 1 if ar.json().get("correct") else 0
            st["answered"], st["correct"] = answered, correct
            return answered > 0 and correct == answered, f"{correct}/{answered} correct"
        _safe(res, "6. practice questions and answer submission", practice)

        def complete():
            r = a.post("/practice/complete", {"answered": st["answered"], "correct": st["correct"], "duration_ms": 60000,
                                              "source": "new", "session_id": st["sid"], "tz": "UTC", "tz_offset": 0})
            prof = a.get("/profile").json()["profile"]
            return (r.status_code == 200 and prof.get("xp", 0) > st["xp0"] and (prof.get("streak") or 0) >= 1,
                    f"HTTP {r.status_code}; xp {st['xp0']} -> {prof.get('xp')}; streak {prof.get('streak')}")
        _safe(res, "7. XP, streak and session completion", complete)
        _safe(res, "7. progress", lambda: (a.get("/progress").status_code == 200 and a.get("/progress/overview").status_code == 200, ""))

        def resume():
            rid = "smoke" + uuid.uuid4().hex[:12]
            s = {}
            for k, q in enumerate(("source=weak", "source=level&ref=B1", "source=level&ref=A2", "source=new")):
                s = a.post(f"/practice/start?{q}&request_id={rid}{k}&include_answers=true").json()
                if s.get("count"):
                    break
            if not s.get("count"):
                return False, f"no second session: {str(s)[:150]}"
            i, q = next((i, q) for i, q in enumerate(s["questions"]) if q.get("mode") != "sentence_usage")
            a.post("/practice/answer", {"word_id": q["word_id"], "mode": q["mode"], "answer": str(q.get("answer")),
                                        "session_id": s["session_id"], "attempt_id": f"{s['session_id']}:{i}", "tz": "UTC", "tz_offset": 0})
            act = a.get("/practice/sessions/active", token=st["t2"]).json()
            row = act.get("session") or {}
            rr = a.post(f"/practice/sessions/{s['session_id']}/resume", token=st["t2"])
            ok = (row.get("session_id", row.get("id")) == s["session_id"] and rr.status_code == 200
                  and (rr.json().get("session") or {}).get("answered_count", 0) >= 1)
            a.post(f"/practice/sessions/{s['session_id']}/abandon", token=st["t2"])
            return ok, f"active={row.get('session_id', row.get('id')) == s['session_id']} resume={rr.status_code}"
        _safe(res, "8. learning session created and resumed from another sign-in", resume)

        _safe(res, "9. Smart Review queue", lambda: (a.get("/review/queue").status_code == 200, a.get("/review/queue").text[:120]))

        def saved():
            wid = st["questions"][0]["word_id"]
            r = a.post(f"/words/{wid}/save")
            lst = [w["id"] for w in a.get("/saved").json()["words"]]
            a.c.delete(f"/words/{wid}/save", headers=a.h())
            return r.status_code == 200 and wid in lst, f"save HTTP {r.status_code}"
        _safe(res, "10. saved vocabulary", saved)

        def reading():
            r = a.get("/articles")
            arts = r.json().get("articles", []) if r.status_code == 200 else []
            if r.status_code != 200 or not arts:
                return False, f"HTTP {r.status_code}, {len(arts)} articles"
            d = a.get(f"/articles/{arts[0]['id']}")
            return d.status_code == 200, f"{len(arts)} articles; detail HTTP {d.status_code}"
        _safe(res, "11. reading list and article", reading)

        def paths():
            p = a.post("/paths", {"goal": "everyday", "request_id": "smoke" + uuid.uuid4().hex[:10], "use_ai": False})
            return p.status_code == 200 and a.get("/paths").status_code == 200, f"create HTTP {p.status_code} {p.text[:120]}"
        _safe(res, "12. learning paths", paths)

        def scenarios():
            r = a.get("/scenarios")
            return r.status_code == 200, f"HTTP {r.status_code}; {len(r.json().get('scenarios', [])) if r.status_code == 200 else '-'} published"
        _safe(res, "12. scenarios", scenarios)

        def expressions():
            e, c = a.get("/expressions"), a.get("/comparisons")
            return e.status_code == 200 and c.status_code == 200, f"expressions {e.status_code}, comparisons {c.status_code}"
        _safe(res, "13. expressions and comparisons", expressions)
    finally:
        res.append(result("cleanup: test account deleted (sign-in refused afterwards)", a.delete()))
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        res = full(args.api.rstrip("/"))
    except Exception as e:        # still write a result file
        res = [result("smoke test crashed", False, f"{type(e).__name__}: {str(e)[:200]}")]
    (args.out / "smoke-results.json").write_text(json.dumps(res, indent=2))
    for r in res:
        print(("PASS " if r["ok"] else "FAIL ") + r["check"] + ("" if r["ok"] else f" — {r['detail']}"))
    failed = sum(not r["ok"] for r in res)
    print(f"{len(res) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
