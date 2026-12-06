"""Phase D — adaptive learning API no-regression checks (needs a running backend).

The pure scheduler unit tests live in test_adaptive_learning_pure.py.
"""
import os
import sys
import uuid

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

BASE_URL = os.environ.get("VOCABIST_API_URL") or os.environ.get("EXPO_PUBLIC_BACKEND_URL") or "http://127.0.0.1:8001".rstrip("/")
API = f"{BASE_URL}/api"


# ---------------------------- API regression ----------------------------
def _headers():
    email = f"phased_{uuid.uuid4().hex[:10]}@vocabist.app"
    r = requests.post(f"{API}/auth/register", json={
        "email": email, "password": "TestPass123", "name": "PhaseD"}, timeout=30)
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['token']}", "Content-Type": "application/json"}
    requests.post(f"{API}/onboarding", json={"reason": "IELTS", "level": "B2",
                  "daily_minutes": 10, "exam_slug": "ielts"}, headers=h, timeout=30)
    return h


def test_api_answer_and_mission_and_progress():
    h = _headers()
    ps = requests.post(f"{API}/practice/start?source=mission", headers=h, timeout=30).json()
    assert ps["count"] >= 1
    wid = ps["questions"][0]["word_id"]
    a = requests.post(f"{API}/practice/answer", json={"word_id": wid, "mode": "multiple_choice",
                      "correct": True, "response_time_ms": 3000}, headers=h, timeout=30)
    assert a.status_code == 200
    body = a.json()
    assert body["xp_gain"] == 10
    assert body["status"] in ("SEEN", "LEARNING", "RECALLING", "MASTERED")
    assert "confidence_score" in body and "difficulty" in body and "reason_codes" in body
    assert "next_review_at" in body
    assert requests.get(f"{API}/mission", headers=h, timeout=30).status_code == 200
    assert requests.get(f"{API}/progress", headers=h, timeout=30).status_code == 200
    assert requests.get(f"{API}/review/slipping", headers=h, timeout=30).status_code == 200


def test_api_word_detail_saved_import_unaffected():
    h = _headers()
    assert requests.get(f"{API}/words/abate", headers=h, timeout=30).status_code == 200
    requests.post(f"{API}/words/abate/save", headers=h, timeout=30)
    assert any(w["id"] == "abate" for w in requests.get(f"{API}/saved", headers=h, timeout=30).json()["words"])
    assert requests.post(f"{API}/words/import", json={"headword": "Abate"}, headers=h, timeout=30).json()["id"] == "abate"
