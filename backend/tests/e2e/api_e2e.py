"""End-to-end API checks against a real running stack (CI only: .github/scripts/e2e-stack.sh).

The API runs with DB_BACKEND=supabase against PostgreSQL + PostgREST with every migration
applied, so this exercises the production code path, SQL functions and RLS-protected
tables. Accounts are created here and exist only in the throwaway database.

    python tests/e2e/api_e2e.py --phase base     # no NVIDIA, no Azure
    python tests/e2e/api_e2e.py --phase nvidia   # API restarted with the local NVIDIA stub

Writes results to $E2E_WORK/api-results.json; exits non-zero when a check fails.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import uuid

import httpx

API = os.environ.get("E2E_API", "http://127.0.0.1:8000") + "/api"
WORK = os.environ.get("E2E_WORK", "e2e-work")
STATE = os.path.join(WORK, "api-state.json")
RESULTS = os.path.join(WORK, "api-results.json")
LEARNER = {"email": "e2e-learner@example.com", "password": "e2e-learner-pass-1", "name": "E2E Learner"}
ADMIN = {"email": "e2e-admin@example.com", "password": "e2e-admin-pass-1", "name": "E2E Admin"}
NEWBIE = {"email": "e2e-new@example.com", "password": "e2e-new-pass-1", "name": "E2E New"}

results: list = []


def check(name, ok, detail=""):
    results.append({"check": name, "ok": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""))
    return ok


class C:
    def __init__(self, token=None):
        self.h = {"Authorization": f"Bearer {token}"} if token else {}
        self.c = httpx.Client(base_url=API, timeout=120)

    def get(self, p, **kw):
        return self.c.get(p, headers=self.h, **kw)

    def post(self, p, json=None, **kw):
        return self.c.post(p, headers=self.h, json=json, **kw)

    def patch(self, p, json=None):
        return self.c.patch(p, headers=self.h, json=json)


def login(acct, register=False):
    c = C()
    if register:
        r = c.post("/auth/register", acct)
        assert r.status_code in (200, 409), r.text
    r = c.post("/auth/login", {"email": acct["email"], "password": acct["password"]})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def tiny_pdf(text: str) -> bytes:
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"]
    stream = f"BT /F1 14 Tf 72 720 Td ({text}) Tj ET"
    objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    return out


def learner_snapshot(lc: C) -> dict:
    prof = lc.get("/profile").json()["profile"]
    prog = lc.get("/progress").json()
    rq = lc.get("/review/queue").json()
    saved = sorted(w["id"] for w in lc.get("/saved").json()["words"])
    return {"xp": prof.get("xp"), "streak": prof.get("streak"), "progress": prog.get("mastery") or prog.get("distribution") or prog,
            "review_ids": sorted(x.get("word_id") or x.get("id") for x in (rq.get("items") or rq.get("words") or [])),
            "saved": saved, "preferences": prof.get("preferences")}


def phase_base():
    # --- accounts ------------------------------------------------------------
    c0 = C()
    check("health: /readyz database ok", httpx.get(API[:-4] + "/readyz").json()["checks"]["database"] is True)
    check("auth providers listed", c0.get("/auth/providers").status_code == 200)
    r = c0.post("/auth/register", NEWBIE)
    check("new-user registration", r.status_code == 200 and r.json().get("token"), r.text)
    nc = C(r.json()["token"])
    me = nc.get("/auth/me").json()
    check("new user starts not onboarded", me.get("onboarded") is False or me.get("user", {}).get("onboarded") is False, me)
    ob = nc.post("/onboarding", {"reason": "work", "level": "B1", "daily_minutes": 10,
                                 "preferences": {"english_variant": "international"}})
    check("onboarding completes", ob.status_code == 200, ob.text)
    check("onboarded afterwards", (nc.get("/auth/me").json().get("onboarded") or
                                   nc.get("/auth/me").json().get("user", {}).get("onboarded")) is True)
    check("wrong password refused", c0.post("/auth/login", {"email": NEWBIE["email"], "password": "nope-nope-1"}).status_code == 401)

    lt = login(LEARNER, register=True)
    lc = C(lt)
    lc.post("/onboarding", {"reason": "work", "level": "B1", "daily_minutes": 10})
    lt2 = login(LEARNER)
    check("returning-user login (second session)", lt2 and lt2 != lt)
    lc = C(lt2)
    at = login(ADMIN, register=True)
    ac = C(at)
    check("unverified admin rejected (403)", ac.get("/admin/ai/budgets").status_code == 403)
    check("normal user cannot obtain admin privileges (403)", lc.get("/admin/ai/budgets").status_code == 403)
    env_path = os.path.join(WORK, "env")
    service_jwt = ""
    if os.path.exists(env_path):
        for line in open(env_path, encoding="utf-8"):
            if line.startswith("E2E_SERVICE_JWT="):
                service_jwt = line.split("=", 1)[1].strip()
    if service_jwt:
        pgrst = os.environ.get("E2E_POSTGREST_URL", "http://127.0.0.1:54321/rest/v1")
        vr = httpx.patch(
            f"{pgrst}/users",
            params={"email": f"eq.{ADMIN['email']}"},
            headers={"Authorization": f"Bearer {service_jwt}", "apikey": service_jwt, "Content-Type": "application/json"},
            json={"email_verified": True},
            timeout=10.0,
        )
        check("e2e admin verified in disposable stack", vr.status_code in (200, 204), vr.text[:200])
    me = ac.get("/admin/me").json()
    check("verified admin access succeeds", me.get("is_admin") is True)
    # Admin 2.0: roles fail closed (ADMIN_ROLES names this account), and protected-model changes need step-up
    check("admin 2.0: the e2e admin holds the super_admin role", "super_admin" in (me.get("roles") or []), me)
    check("admin 2.0: a learner cannot re-authenticate as an admin",
          lc.c.post("/admin/step-up", headers=lc.h, json={"method": "password", "password": LEARNER["password"]}).status_code == 403)
    su = ac.c.post("/admin/step-up", headers=ac.h, json={"method": "password", "password": ADMIN["password"]})
    check("admin 2.0: password step-up issues a session-bound grant", su.status_code == 200 and su.json().get("step_up_until"), su.text[:200])
    ac.post("/onboarding", {"reason": "work", "level": "C1", "daily_minutes": 10})

    # --- H-1 durable AI state through the real PostgREST (migration 029 applied by e2e-stack.sh)
    rz = httpx.get(API[:-4] + "/readyz").json()["checks"]
    check("ai state: database mode and ready", rz.get("ai_state") is True and rz.get("ai_state_mode") == "database", rz)
    rt = ac.c.put("/admin/ai/routing", headers=ac.h, json={"task": "content_review",
                                                          "chain": ["nemotron-bolt", "nemotron-lightning"], "enabled": True,
                                                          "reason": "e2e: protected model routing"})
    row = next((x for x in (rt.json().get("routing") or []) if x.get("task") == "content_review"), {}) if rt.status_code == 200 else {}
    check("ai state: routing override saved with a version and the admin as editor",
          rt.status_code == 200 and row.get("is_override") and row.get("version", 0) >= 1 and row.get("updated_by"), rt.text[:300])
    stale = ac.c.put("/admin/ai/routing", headers=ac.h, json={"task": "content_review", "chain": ["nemotron-bolt"],
                                                             "enabled": True, "expected_version": 0,
                                                             "reason": "e2e: stale protected change"})
    check("ai state: a stale write is a 409", stale.status_code == 409, stale.text[:200])
    aud = ac.get("/admin/ai/settings/audit", params={"key": "routing:content_review"}).json().get("audit") or []
    check("ai state: change audited with the session admin", aud and aud[0].get("actor") == row.get("updated_by"), aud[:1])
    bud = ac.c.put("/admin/ai/budgets", headers=ac.h, json={"task": "content_review", "daily_tokens": 123456})
    bs = {b["task"]: b for b in (ac.get("/admin/ai/budgets").json().get("budgets") or [])}
    check("ai state: budget saved and read back from the ledger",
          bud.status_code == 200 and (bs.get("content_review") or {}).get("daily_limit") == 123456, bud.text[:200])
    check("ai state: shared scope reported", "Shared" in ac.get("/admin/ai/budgets").json().get("scope", ""))
    ac.c.put("/admin/ai/budgets", headers=ac.h, json={"task": "content_review", "daily_tokens": 0})
    ac.c.put("/admin/ai/routing", headers=ac.h, json={"task": "content_review", "chain": [], "enabled": False,
                                                      "reason": "e2e: restore the default chain"})
    check("ai state: usage aggregated in the database", ac.get("/admin/ai/usage").json().get("source") == "database")

    # --- Admin 2.0 completion through the real PostgREST (045, 046 and 047 applied by e2e-stack.sh)
    def stepup():
        return ac.c.post("/admin/step-up", headers=ac.h, json={"method": "password", "password": ADMIN["password"]}).status_code
    check("admin 2.0: flags stored in the database (046)", ac.get("/admin/flags").json().get("store_available") is True)
    page = ac.get("/admin/admins").json()
    mg = page.get("management") or {}
    check("admin 2.0: in-app roles on and stored (047)", mg.get("enabled") is True and mg.get("store") == "ok", mg)
    t2 = "/admin/admins/user_e2eadmin0002/roles"
    check("admin 2.0: step-up before a role change", stepup() == 200)
    r = ac.c.put(t2, headers=ac.h, json={"roles": ["analyst"], "reason": "e2e: in-app role", "expected_version": 0})
    check("admin 2.0: a super_admin assigns an in-app role", r.status_code == 200 and r.json().get("version") == 1, r.text[:200])
    r = ac.c.put(t2, headers=ac.h, json={"roles": ["support"], "reason": "e2e: again", "expected_version": 1})
    check("admin 2.0: the role change ended every step-up grant", r.status_code == 403
          and (r.json().get("detail") or {}).get("code") == "step_up_required", r.text[:200])
    stepup()
    r = ac.c.put(t2, headers=ac.h, json={"roles": ["support"], "reason": "e2e: stale", "expected_version": 0})
    check("admin 2.0: a stale role version is a 409", r.status_code == 409, r.text[:200])
    r = ac.c.put(t2, headers=ac.h, json={"roles": ["super_admin"], "reason": "e2e: escalate", "expected_version": 1})
    check("admin 2.0: super_admin is never assignable in the app", r.status_code == 422, r.text[:200])
    r = ac.c.put("/admin/admins/user_e2eadmin0001/roles", headers=ac.h,
                 json={"roles": ["analyst"], "reason": "e2e: self", "expected_version": 0})
    check("admin 2.0: nobody changes their own roles", r.status_code == 403, r.text[:200])
    rows = {a["user_id"]: a for a in ac.get("/admin/admins").json().get("admins") or []}
    check("admin 2.0: the stored role is read back", (rows.get("user_e2eadmin0002") or {}).get("app_roles") == ["analyst"], rows.get("user_e2eadmin0002"))
    r = ac.c.put(t2, headers=ac.h, json={"roles": [], "reason": "e2e: remove", "expected_version": 1})
    check("admin 2.0: the in-app role is removed", r.status_code == 200 and r.json().get("version") == 0, r.text[:200])
    aud = ac.get("/admin/audit", params={"action": "admins.roles"}).json().get("entries") or []
    check("admin 2.0: role changes are in the unified audit log", len([e for e in aud if e.get("result") == "succeeded"]) >= 2, aud[:2])
    items = ac.get("/admin/exams/review/items", params={"exam_slug": "ssc_cgl", "q": "mitigate"}).json()
    check("exam review: persisted store available (047)", items.get("persisted") is True and items.get("store") == "database", items.get("note"))
    fp = (items.get("items") or [{}])[0].get("fingerprint")
    d = ac.post(f"/admin/exams/review/items/{fp}/decision",
                {"to_status": "approved", "reason": "e2e: checked", "expected_version": 0, "license_status": "owned"})
    check("exam review: an approvable item is approved and persisted", d.status_code == 200 and d.json().get("persisted") is True, d.text[:200])
    det = ac.get(f"/admin/exams/review/items/{fp}").json()
    check("exam review: decision and history read back", (det.get("item") or {}).get("status") == "approved"
          and (det.get("events") or [{}])[0].get("to_status") == "approved", det.get("item"))
    again = ac.post(f"/admin/exams/review/items/{fp}/decision", {"to_status": "archived", "reason": "e2e: stale", "expected_version": 0})
    check("exam review: a stale version is a 409", again.status_code == 409, again.text[:200])
    back = ac.post(f"/admin/exams/review/items/{fp}/decision", {"to_status": "needs_correction", "reason": "e2e: undo", "expected_version": 1})
    check("exam review: a later decision is stored on top", back.status_code == 200, back.text[:200])
    lx = lc.get("/exams/ssc_cgl/content").json()
    check("exam review: learners still see only dataset-approved items",
          not any(i.get("word_id") == "mitigate" for i in lx.get("approved_vocabulary") or []), lx.get("note"))

    # --- preferences (Phase 7.2): each saves on the server and survives sign-out / sign-in
    PREFS = {"country_code": "IN", "interface_locale": "en", "explanation_language": "hi",
             "english_variant": "british", "timezone": "Asia/Kolkata", "timezone_mode": "manual",
             "time_format": "24h", "date_format": "dmy", "appearance": "light", "week_start": "monday",
             "learning_goals": ["speaking", "career"], "difficulty": "balanced"}
    for k, v in PREFS.items():
        r = lc.patch("/preferences", {"preferences": {k: v}})
        check(f"preference saves on the server: {k}", r.status_code == 200 and r.json()["preferences"][k] == v, r.text[:200])
    r = lc.patch("/preferences", {"daily_minutes": 15})
    check("preference saves on the server: daily goal", r.status_code == 200 and r.json()["daily_minutes"] == 15, r.text[:200])
    bad = lc.patch("/preferences", {"preferences": {"timezone": "Not/AZone"}})
    check("an invalid time zone is refused (422) and nothing changes",
          bad.status_code == 422 and lc.get("/preferences").json()["preferences"]["timezone"] == "Asia/Kolkata")
    lc.post("/auth/logout")
    lc = C(login(LEARNER))
    p2 = lc.get("/preferences").json()
    check("preferences survive sign-out and sign-in",
          all(p2["preferences"][k] == v for k, v in PREFS.items()) and p2["daily_minutes"] == 15,
          {k: p2["preferences"][k] for k in PREFS})
    n = p2["preferences"]["notifications"]
    check("reminders stay off", not (n["daily_reminder"] or n["review_reminder"] or n["streak_reminder"]))
    lc.patch("/preferences", {"preferences": {"timezone_mode": "device", "explanation_language": "en",
                                              "english_variant": "international", "time_format": "auto"},
                              "daily_minutes": 10})
    lt2 = lc.h["Authorization"].split(" ", 1)[1]

    # --- home and daily plan -------------------------------------------------
    check("home summary", lc.get("/home/summary").status_code == 200)
    plan = lc.get("/plan/today")
    check("daily plan for today", plan.status_code == 200, plan.text)
    check("home next steps", lc.get("/home/next").status_code == 200)
    check("mission", lc.get("/mission").status_code == 200)

    # --- vocabulary ----------------------------------------------------------
    s = lc.get("/words", params={"search": "resil"}).json()
    check("vocabulary search", any(w["id"] == "resilient" for w in s.get("words", [])), s)
    wd = lc.get("/words/resilient")
    check("word details", wd.status_code == 200 and wd.json()["word"]["headword"] == "resilient")
    check("word connections", lc.get("/words/resilient/connections").status_code == 200)
    check("save a word", lc.post("/words/resilient/save").status_code == 200)
    check("saved words list", "resilient" in [w["id"] for w in lc.get("/saved").json()["words"]])

    # --- practice, FSRS, XP, session recovery --------------------------------
    before = lc.get("/profile").json()["profile"].get("xp", 0)
    rid = "e2e" + uuid.uuid4().hex[:12]
    st = lc.post(f"/practice/start?source=new&request_id={rid}&include_answers=true")
    check("practice session starts", st.status_code == 200 and st.json().get("count", 0) > 0, st.text[:200])
    sess = st.json()
    sid = sess.get("session_id")
    again = lc.post(f"/practice/start?source=new&request_id={rid}&include_answers=true").json()
    check("start is idempotent (same request id, same session)", again.get("session_id") == sid)
    answered = correct = 0
    for i, q in enumerate(sess["questions"]):
        if q.get("mode") == "sentence_usage":
            continue
        a = lc.post("/practice/answer", {"word_id": q["word_id"], "mode": q["mode"], "answer": str(q.get("answer")),
                                         "session_id": sid, "attempt_id": f"{sid}:{i}", "response_time_ms": 1500,
                                         "tz": "UTC", "tz_offset": 0})
        if a.status_code != 200:
            check("answer accepted", False, a.text[:200])
            break
        answered += 1
        correct += 1 if a.json().get("correct") else 0
    check("answers scored by the server", answered > 0 and correct == answered, f"{correct}/{answered}")
    i0, q0 = next((i, q) for i, q in enumerate(sess["questions"]) if q.get("mode") != "sentence_usage")
    aid = f"{sid}:{i0}"
    dup1 = lc.post("/practice/answer", {"word_id": q0["word_id"], "mode": q0["mode"], "answer": str(q0.get("answer")),
                                        "session_id": sid, "attempt_id": aid, "tz": "UTC", "tz_offset": 0})
    xp_mid = lc.get("/profile").json()["profile"].get("xp", 0)
    dup2 = lc.post("/practice/answer", {"word_id": q0["word_id"], "mode": q0["mode"], "answer": str(q0.get("answer")),
                                        "session_id": sid, "attempt_id": aid, "tz": "UTC", "tz_offset": 0})
    check("a repeated attempt id is not applied twice (no double XP)",
          dup1.status_code == dup2.status_code and lc.get("/profile").json()["profile"].get("xp", 0) == xp_mid)
    comp = lc.post("/practice/complete", {"answered": answered, "correct": correct, "duration_ms": 60000, "source": "new",
                                          "session_id": sid, "tz": "UTC", "tz_offset": 0})
    check("session completes", comp.status_code == 200, comp.text[:200])
    after = lc.get("/profile").json()["profile"]
    check("XP earned from real answers", after.get("xp", 0) > before, f"{before} -> {after.get('xp')}")
    check("streak recorded", (after.get("streak") or 0) >= 1, after.get("streak"))
    prog = lc.get("/progress")
    check("progress reflects practice", prog.status_code == 200)
    check("progress overview", lc.get("/progress/overview").status_code == 200)
    rq = lc.get("/review/queue")
    check("Smart Review queue (FSRS-6)", rq.status_code == 200, rq.text[:200])
    check("slipping words", lc.get("/review/slipping").status_code == 200)

    rid2 = "e2e" + uuid.uuid4().hex[:12]
    s2 = lc.post(f"/practice/start?source=weak&request_id={rid2}&include_answers=true").json()
    if not s2.get("count"):
        s2 = lc.post(f"/practice/start?source=level&ref=B2&request_id={rid2}x&include_answers=true").json()
    i2, q = next(((i, q) for i, q in enumerate(s2.get("questions", [])) if q.get("mode") != "sentence_usage"), (0, None))
    check("second session started for the resume test", bool(q and s2.get("session_id")), {k: s2.get(k) for k in ("count", "session_id")})
    if q:
        a2 = lc.post("/practice/answer", {"word_id": q["word_id"], "mode": q["mode"], "answer": str(q.get("answer")),
                                          "session_id": s2["session_id"], "attempt_id": f"{s2['session_id']}:{i2}", "tz": "UTC", "tz_offset": 0})
        check("one answer in the unfinished session", a2.status_code == 200, a2.text[:200])
    lc_other_device = C(login(LEARNER))
    act = lc_other_device.get("/practice/sessions/active").json()
    sess_row = act.get("session") or {}
    check("unfinished session visible from another sign-in (cross-device resume)",
          act.get("stored_sessions") is True and sess_row.get("session_id", sess_row.get("id")) == s2.get("session_id"), act)
    res = lc_other_device.post(f"/practice/sessions/{s2.get('session_id')}/resume")
    body = res.json() if res.status_code == 200 else {}
    check("session resumes with its answered item", res.status_code == 200 and (body.get("session") or {}).get("answered_count", 0) >= 1,
          res.text[:300])
    lc_other_device.post(f"/practice/sessions/{s2.get('session_id')}/abandon")

    # --- learning paths, reading, scenarios, expressions ----------------------
    p = lc.post("/paths", {"goal": "everyday", "request_id": "e2e" + uuid.uuid4().hex[:10]})
    check("learning path created", p.status_code == 200, p.text[:200])
    check("learning paths listed", lc.get("/paths").status_code == 200)
    arts = lc.get("/articles").json()["articles"]
    check("reading articles listed", len(arts) >= 11, len(arts))
    art = lc.get(f"/articles/{arts[0]['id']}").json()["article"]
    chk = lc.post(f"/articles/{art['id']}/check", {"answers": [0] * len(art["questions"])})
    check("reading comprehension checked", chk.status_code == 200 and chk.json().get("total") == len(art["questions"]), chk.text[:200])
    check("article vocabulary", lc.get(f"/articles/{art['id']}/words").status_code == 200)

    lk = lc.get("/lookup", params={"word": "Resilient,"})
    check("word lookup: a published word is found with its lesson", lk.status_code == 200 and lk.json().get("source") == "vocabist"
          and lk.json().get("in_bank") is True, lk.text[:200])
    t0 = time.monotonic()
    lk2 = lc.get("/lookup", params={"word": "zqxjvb"})
    check("word lookup: unknown word answers 'not found' quickly (no endless wait)",
          lk2.status_code == 200 and lk2.json().get("found") is False and time.monotonic() - t0 < 25, lk2.text[:200])

    imp = ac.post("/admin/scenarios/import-curated").json()
    check("admin imports scenarios as REVIEW", len(imp["added"]) >= 12, imp)
    check("unreviewed scenarios hidden from learners", lc.get("/scenarios").json()["scenarios"] == [])
    sid0 = imp["added"][0]
    check("AI-drafted scenario cannot publish without review",
          ac.post(f"/admin/scenarios/{sid0}/publish", {}).status_code == 400)
    check("scenario publishes after review", ac.post(f"/admin/scenarios/{sid0}/publish", {"reviewed": True}).status_code == 200)
    sc = lc.get(f"/scenarios/{sid0}").json()["scenario"]
    check("scenario practice", bool(sc.get("questions")))
    sc_chk = lc.post(f"/scenarios/{sid0}/check", {"answers": [0] * len(sc["questions"])})
    check("scenario answers checked", sc_chk.status_code == 200, sc_chk.text[:200])
    if sc.get("response_tasks"):
        rep = lc.post(f"/scenarios/{sid0}/respond", {"task": 0, "text": "I would like to return this, please. It does not work."})
        check("conversation reply checked without NVIDIA (verified checks only)",
              rep.status_code == 200 and rep.json().get("ai_unavailable_reason"), rep.text[:300])
    ex = ac.post("/admin/vocabulary/import-expressions").json()
    check("admin imports expressions as REVIEW", len(ex["created"]) >= 20 and not ex["rejected"], ex)
    pub = ac.post("/admin/vocabulary/put-off/publish", {"reviewed": True})
    check("phrasal verb publishes after review", pub.status_code == 200, pub.text[:300])
    exl = []
    for _ in range(25):                        # published words are cached for up to 60 s
        exl = lc.get("/expressions").json()["expressions"]
        if exl:
            break
        time.sleep(3)
    check("phrasal verbs and idioms list (published only, within the 60 s cache)", [e["headword"] for e in exl] == ["put off"],
          [e["headword"] for e in exl] or "empty")

    # --- speaking, import, photo, AI coach without providers -----------------
    sp = lc.get("/speaking/status").json()
    check("speaking: listen-and-repeat (assessment unavailable without Azure)", sp["available"] is False and sp["metrics"] == [])
    caps = lc.get("/capabilities").json()["capabilities"]
    check("capabilities without NVIDIA/Azure are all off", not any(caps[k] for k in ("ai_coach", "translation", "speaking_assessment", "visual_capture_ai")), caps)
    ext = lc.post("/extract", {"text": "Being resilient and meticulous helps when things are ambiguous."})
    check("Learn From Anything: text import", ext.status_code == 200 and ext.json().get("counts") is not None, ext.text[:200])
    pdf = lc.c.post("/extract-pdf", headers=lc.h, files={"file": ("e2e.pdf", tiny_pdf("A resilient and diligent learner"), "application/pdf")})
    check("Learn From Anything: PDF import", pdf.status_code == 200, pdf.text[:200])
    img = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 64).decode()
    vc = lc.post("/visual-capture/extract", {"image": img, "max_words": 5})
    check("photo capture without NVIDIA: honest 503 'not configured', no provider call",
          vc.status_code == 503 and "not configured" in vc.text, f"{vc.status_code} {vc.text[:200]}")
    co = lc.post("/words/resilient/ai-coach")
    check("AI Coach without NVIDIA: 503 'not configured'", co.status_code == 503 and "not configured" in co.text, co.text)
    tr = lc.post("/translate", {"text": "hello", "target_language": "es"})
    check("translation without NVIDIA: honest error", tr.status_code in (502, 503), f"{tr.status_code}")

    # --- authorization -------------------------------------------------------
    for path, method in (("/admin/dashboard", "get"), ("/admin/providers/readiness", "get"), ("/admin/prereview/status", "get"),
                         ("/admin/vocabulary/import-batch", "post"), ("/admin/prereview/run", "post"),
                         ("/admin/vocabulary/put-off/publish", "post")):
        r = getattr(lc, method)(path) if method == "get" else lc.post(path, {"batch": "p7-words-b1", "kind": "word"})
        check(f"learner refused: {method.upper()} {path}", r.status_code == 403, r.status_code)
        r = getattr(C(), method)(path) if method == "get" else C().post(path, {})
        check(f"anonymous refused: {method.upper()} {path}", r.status_code == 401, r.status_code)
    check("learner is not admin", lc.get("/admin/me").json()["is_admin"] is False)
    check("admin is admin", ac.get("/admin/me").json()["is_admin"] is True)
    rd = ac.get("/admin/providers/readiness")
    check("provider readiness lists missing settings, no values", rd.status_code == 200 and "NVIDIA_API_KEY" in rd.text
          and "e2e-stub-key" not in rd.text, rd.text[:200])

    # --- Phase 7 imports + learner integrity ----------------------------------
    snap = learner_snapshot(lc)
    total = 0
    for b in ac.get("/admin/content-batches").json()["batches"]:
        if b["kind"] == "words":
            r = ac.post("/admin/vocabulary/import-batch", {"batch": b["name"]}).json()
            total += len(r["created"])
            check(f"batch {b['name']} imported with no rejections", not r["rejected"], r["rejected"][:5])
    check("Phase 7 words imported as REVIEW", total >= 270, total)
    again = ac.post("/admin/vocabulary/import-batch", {"batch": "p7-words-b1"}).json()
    check("re-import creates nothing (idempotent)", again["created"] == [])
    a7 = ac.post("/admin/articles/import-batch").json()
    s7 = ac.post("/admin/scenarios/import-batch").json()
    check("Phase 7 articles and scenarios imported", len(a7["added"]) == 6 and len(s7["added"]) == 8, (a7, s7))
    check("review words hidden from learners", lc.get("/words/address").status_code == 404)
    lk3 = lc.get("/lookup", params={"word": "address"}).json()
    check("word lookup never shows an unreviewed AI draft", lk3.get("source") != "vocabist" and not lk3.get("in_bank"), lk3)
    check("review articles hidden from learners", lc.get("/articles/a-new-phone").status_code == 404)
    q = ac.get("/admin/vocabulary/review", params={"quality": "AI_NOT_REVIEWED", "limit": 5}).json()
    check("review queue quality filter", q["total"] >= 270 and len(q["words"]) == 5, q.get("total"))
    st = ac.get("/admin/prereview/status").json()
    check("pre-review storage present (migration 024), NVIDIA off", st["storage_available"] and not st["nvidia_configured"], st)
    pr = ac.post("/admin/prereview/run", {"kind": "word", "limit": 2})
    check("pre-review without NVIDIA: 503, nothing runs", pr.status_code == 503, pr.status_code)
    check("learner data unchanged by imports", learner_snapshot(lc) == snap)

    with open(STATE, "w") as f:
        json.dump({"learner": lt2, "admin": at, "snapshot": snap}, f)


def phase_nvidia():
    with open(STATE) as f:
        state = json.load(f)
    lc, ac = C(state["learner"]), C(state["admin"])
    caps = lc.get("/capabilities").json()["capabilities"]
    check("capabilities follow configuration (NVIDIA on)", caps["ai_coach"] and caps["translation"] and not caps["speaking_assessment"], caps)
    co = lc.post("/words/meticulous/ai-coach")
    check("AI Coach with NVIDIA configured answers", co.status_code == 200 and co.json()["content"]["explanation"], co.text[:200])
    check("AI Coach answer is cached", lc.post("/words/meticulous/ai-coach").json().get("cached") is True)
    snap = learner_snapshot(lc)
    review_before = ac.get("/admin/vocabulary/review", params={"limit": 200}).json()["total"]
    r = ac.post("/admin/prereview/run", {"kind": "word", "limit": 3}).json()
    check("NVIDIA pre-review runs through the gateway", len(r.get("reviewed", [])) == 3 and not r.get("failed"), r)
    r2 = ac.post("/admin/prereview/run", {"kind": "word", "limit": 3}).json()
    check("next run continues with other items (resumable)",
          not ({x["id"] for x in r2["reviewed"]} & {x["id"] for x in r["reviewed"]}), (r, r2))
    lst = ac.get("/admin/prereview", params={"kind": "word"}).json()
    check("pre-reviews stored apart from content", lst["total"] == 6, lst.get("total"))
    wid = r["reviewed"][0]["id"]
    d = ac.get(f"/admin/prereview/word/{wid}").json()
    check("compare view: original + suggestion", d["review"] and d["review"]["suggestions"] and d["original"].get("headword"), d)
    check("pre-review leaves the item in REVIEW", d["status"] == "REVIEW" and d["provenance"] == "AI_GENERATED")
    acc = ac.post(f"/admin/prereview/word/{wid}/accept", {"fields": ["usage_notes"], "content_hash": d["content_hash"]})
    check("accepting a suggestion is an audited edit", acc.status_code == 200, acc.text[:300])
    w = ac.get(f"/admin/vocabulary/{wid}").json()["word"]
    check("accepted suggestion does not approve or publish", w["status"] == "REVIEW" and not w.get("human_reviewed"))
    check("publishing still needs a person", ac.post(f"/admin/vocabulary/{wid}/publish", {}).status_code == 400)
    check("review queue size unchanged by pre-review", ac.get("/admin/vocabulary/review", params={"limit": 200}).json()["total"] == review_before)
    for kind in ("article", "scenario", "comparison"):
        if kind == "comparison":
            ac.post("/admin/comparisons/import-curated")
        rr = ac.post("/admin/prereview/run", {"kind": kind, "limit": 1}).json()
        check(f"pre-review of {kind}s", len(rr.get("reviewed", [])) == 1, rr)
    check("learner progress, XP, streak, saved words unchanged by pre-review", learner_snapshot(lc) == snap)
    stub = httpx.get("http://127.0.0.1:9911/").json()
    check("every provider call carried the key in the header only", stub["calls"] > 0 and stub["authenticated"], stub)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["base", "nvidia"], required=True)
    a = ap.parse_args()
    os.makedirs(WORK, exist_ok=True)
    t0 = time.monotonic()
    try:
        phase_base() if a.phase == "base" else phase_nvidia()
    except Exception as e:  # an unexpected exception is a failed check, with its message
        check(f"{a.phase}: unexpected error", False, f"{type(e).__name__}: {e}")
    prev = []
    if os.path.exists(RESULTS):
        with open(RESULTS) as f:
            prev = json.load(f)
    with open(RESULTS, "w") as f:
        json.dump(prev + [{**r, "phase": a.phase} for r in results], f, indent=1)
    failed = [r for r in results if not r["ok"]]
    print(f"{a.phase}: {len(results) - len(failed)} passed, {len(failed)} failed in {time.monotonic() - t0:.0f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
