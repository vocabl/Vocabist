"""A representative pre-012 database: rows as the API wrote them before migrations
012-019. CI inserts them after 001-011 (`python tests/pg_legacy_fixture.py`), then
applies 012-019, and tests/test_pg_upgrade_path.py checks that every row survived
and was backfilled as documented. Only fixed test ids (prefix user_legacy_ / lw_);
runs only against a local *_test database."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

T = datetime(2026, 10, 1, 22, 30, tzinfo=timezone.utc)        # 00:30 on 2 October in Berlin (CEST)
FREE, PRO = "user_legacy_free01", "user_legacy_pro001"
WORDS = ["lw_abate", "lw_candid", "lw_novice", "lw_prudent"]
PROGRESS = {
    # word: (status, review_interval, difficulty, times_seen, times_correct, next_review_at)
    "lw_abate": ("MASTERED", 30, 0.2, 9, 9, T + timedelta(days=30)),
    "lw_candid": ("LEARNING", 2, 0.6, 3, 2, T + timedelta(days=2)),
    "lw_novice": ("RECALLING", 0, 0.4, 4, 3, None),                     # never got a due date
    "lw_prudent": ("SEEN", 0, 0.5, 1, 0, T + timedelta(hours=1)),
}
ANSWERS = [("lw_abate", "spelling", True), ("lw_abate", "fill_blank", True), ("lw_abate", "multiple_choice", True),
           ("lw_candid", "multiple_choice", False), ("lw_candid", "spelling", True)]
TOKEN_HASH = "legacy-session-fixture-not-a-real-token"  # secret-check: allow


def insert(conn):
    with conn.cursor() as c:
        for wid in WORDS:
            c.execute("INSERT INTO public.words (id, headword, canonical_key) VALUES (%s, %s, %s) "
                      "ON CONFLICT (id) DO NOTHING", (wid, wid, wid))
        for uid, tier in ((FREE, "free"), (PRO, "pro")):
            c.execute("INSERT INTO public.users (user_id, email, tier, xp) VALUES (%s, %s, %s, 120)",
                      (uid, f"{uid}@example.test", tier))
            c.execute("INSERT INTO public.profiles (user_id, xp, streak, preferences) VALUES (%s, 120, 3, %s::jsonb)",
                      (uid, json.dumps({"timezone": "Europe/Berlin"})))
        c.execute("INSERT INTO public.user_sessions (session_token, user_id, expires_at) VALUES (%s, %s, %s)",
                  (TOKEN_HASH, FREE, T + timedelta(days=30)))
        c.execute("INSERT INTO public.subscriptions (user_id, plan, status) VALUES (%s, 'monthly', 'active')", (PRO,))
        for wid, (st, ivl, diff, seen, ok, nr) in PROGRESS.items():
            c.execute("""INSERT INTO public.user_word_progress (user_id, word_id, status, mastery_score,
                           confidence_score, difficulty, times_seen, times_correct, times_wrong, review_interval,
                           last_reviewed_at, next_review_at, recent_results, created_at, updated_at)
                         VALUES (%s, %s, %s, 50, 50, %s, %s, %s, %s, %s, %s, %s, '{1,1,1}', %s, %s)""",
                      (FREE, wid, st, diff, seen, ok, seen - ok, ivl, T, nr, T, T))
        for wid, mode, ok in ANSWERS:
            c.execute("INSERT INTO public.analytics_events (user_id, event, props, created_at) "
                      "VALUES (%s, 'answer_submitted', %s::jsonb, %s)",
                      (FREE, json.dumps({"word_id": wid, "mode": mode, "correct": ok}), T))
        c.execute("INSERT INTO public.study_sessions (user_id, answered, correct, duration_ms) "
                  "VALUES (%s, 5, 4, 60000)", (FREE,))


if __name__ == "__main__":
    from pg_allowance_worker import connect
    from test_pg_new_word_allowance import _safe_dsn
    conn = connect(_safe_dsn())
    insert(conn)
    conn.close()
    print("legacy fixture inserted")
