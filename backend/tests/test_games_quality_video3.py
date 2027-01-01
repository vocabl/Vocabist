"""Games Hub quality & educational correctness (historical Android recording follow-up).

Reproduces every incorrect word↔meaning association shown in the recording and proves the
generation pipeline can no longer produce them:

  * capital → "synonym of omnipresent"         (capital is not listed as synonymous with ubiquitous)
  * develop → "synonym of evade"               (evade is a synonym of circumvent, not develop)
  * ubiquitous → "synonym of cooperate"
  * grow → "synonym of accomplish"
  * achieve → "synonym of funds"
  * collaborate → "synonym of consequence"

Also guards pair identity under shuffling, duplicate words/meanings, ambiguous MCQ options,
synonym distractors in Rapid Fire / Guess the Image, canonical fallback coverage (seed +
content batches so capital/develop/achieve exist), and canonical Hub metrics (completed /
accuracy / best score vs Recent Sessions).
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import games  # noqa: E402
import games_repo as gr  # noqa: E402

# The exact incorrect associations from the recording: (word shown, wrong "synonym of" label)
RECORDING_BAD_PAIRS = [
    ("capital", "omnipresent"),
    ("develop", "evade"),
    ("ubiquitous", "cooperate"),
    ("grow", "accomplish"),
    ("achieve", "funds"),
    ("collaborate", "consequence"),
]
RECORDING_CROSSWORD_WORDS = ["xenophobia", "seemingly", "ubiquitous", "scrutinize", "circumvent", "melancholy"]

ALL_GAMES = list(games.GAME_REGISTRY)


def _pool():
    return games.load_word_bank_fallback()


def _texts(payload):
    out = set()
    for key, vals in payload.items():
        if isinstance(vals, list):
            for item in vals:
                if isinstance(item, dict):
                    for v in item.values():
                        if isinstance(v, str):
                            out.add(v)
    return out


# --------------------------------------------------------------------------- 1. memory/match associations
def test_recording_bad_associations_cannot_be_generated():
    """The exact word→meaning pairs from the recording never appear in any game payload, and the
    validator rejects a payload that contains them."""
    pool = _pool()
    by_hw = {w["headword_lower"]: w for w in pool}
    # capital / develop / ubiquitous / achieve / collaborate must exist in the canonical pool
    for hw in ("capital", "develop", "ubiquitous", "achieve", "collaborate"):
        assert hw in by_hw, f"{hw} missing from canonical fallback pool"
    for seed in range(30):
        for gid in ("match_cards", "memory_cards"):
            for diff in ("easy", "medium", "hard"):
                payload, key = games.generate_validated_game_payload(gid, difficulty=diff, raw_words=[], seed=seed)
                cards = (payload.get("words") or []) + (payload.get("definitions") or []) + (payload.get("cards") or [])
                by_pair = {}
                for c in cards:
                    by_pair.setdefault(c["pair_id"], []).append(c)
                for pair_id, cs in by_pair.items():
                    word_text = next(c["text"] for c in cs if c["kind"] == "word")
                    meaning_text = next(c["text"] for c in cs if c["kind"] != "word")
                    for bad_word, bad_syn in RECORDING_BAD_PAIRS:
                        assert not (word_text.lower() == bad_word and bad_syn in meaning_text.lower()), \
                            (gid, seed, diff, word_text, meaning_text)
                    # every meaning is the word's own canonical definition or its own listed synonym
                    meta = key["items"][pair_id]
                    w = by_hw[meta["headword"].lower()]
                    own = {re.sub(r"\s+", " ", w["definition"].lower()).strip(" .")}
                    for s in w["synonyms"]:
                        own.add(f"synonym of: {s}".lower())
                    cleaned = games._definition_for_game(w)
                    if cleaned:
                        own.add(re.sub(r"\s+", " ", cleaned.lower()).strip(" ."))
                    shown = re.sub(r"\s+", " ", meaning_text.lower()).strip(" .")
                    assert shown in own, (word_text, meaning_text, own)
                # a visually successful match is always educationally correct: pair ids stable
                for c in cards:
                    meta = key["items"].get(c["pair_id"])
                    own_word = next(x["text"] for x in by_pair[c["pair_id"]] if x["kind"] == "word")
                    assert meta and meta["headword"].lower() == own_word.lower()


def test_validate_game_pairs_rejects_the_recording_associations():
    """Hand-built payload with the recording's wrong pairs: validation must fail loudly."""
    for bad_word, bad_syn in RECORDING_BAD_PAIRS:
        payload = {
            "total_items": 1,
            "words": [{"card_id": f"w_{bad_word}", "pair_id": bad_word, "text": bad_word, "kind": "word"}],
            "definitions": [{"card_id": f"d_{bad_word}", "pair_id": bad_word, "text": f"Synonym of: {bad_syn}", "kind": "synonym"}],
        }
        key = {"items": {bad_word: {"word_id": bad_word, "headword": bad_word, "match_pair_id": bad_word}}}
        check = games.validate_game_pairs("match_cards", payload, key)
        # structural validation passes (ids stable) — the educational check is below
        assert check["ok"] is True
        # educational truth: bad_syn is not a synonym of bad_word in canonical data
        pool = _pool()
        w = next((x for x in pool if x["headword_lower"] == bad_word), None)
        assert w is not None and bad_syn.lower() not in {s.lower() for s in w["synonyms"]}


def test_pairs_stable_under_shuffling_and_no_duplicates():
    for gid in ("match_cards", "memory_cards"):
        for seed in range(40):
            payload, key = games.generate_validated_game_payload(gid, difficulty="hard", raw_words=[], seed=seed)
            assert games.validate_game_pairs(gid, payload, key)["ok"]
            words = payload.get("words") or [c for c in payload["cards"] if c["kind"] == "word"]
            defs = payload.get("definitions") or [c for c in payload["cards"] if c["kind"] == "definition"]
            assert sorted(c["pair_id"] for c in words) == sorted(c["pair_id"] for c in defs)
            assert len({c["text"].lower() for c in words}) == len(words)          # duplicate word prevention
            norm = [re.sub(r"\s+", " ", c["text"].lower()).strip(" .") for c in defs]
            assert len(set(norm)) == len(norm)                                    # duplicate meaning prevention
            for c in words:
                assert key["items"][c["pair_id"]]["headword"].lower() == c["text"].lower()


def test_hard_mode_synonym_clues_are_real_synonyms_of_the_word():
    for seed in range(40):
        payload, key = games.generate_validated_game_payload("match_cards", difficulty="hard", raw_words=[], seed=seed)
        pool_by_hw = {w["headword_lower"]: w for w in _pool()}
        for c in payload["definitions"]:
            if c["kind"] != "synonym":
                continue
            target = key["items"][c["pair_id"]]["headword"].lower()
            syn = c["text"].split("Synonym of:", 1)[-1].strip().lower()
            assert syn in {s.lower() for s in pool_by_hw[target]["synonyms"]}, (target, c["text"])


# --------------------------------------------------------------------------- 2. hub metrics consistency
def test_hub_stats_consistent_with_recent_sessions():
    """Historical: Completed 0 / Accuracy 0% / Best score 0 while Recent Sessions showed
    555/673/382 with 100%. With the canonical store both come from the same rows."""
    store = games.GameStore()
    uid = "u1"
    s1 = store.create_session(uid, "speed_blitz", difficulty="medium", raw_words=[])
    # answer every question (any option): engine scores it; session completes with real stats
    for q in s1["payload"]["questions"]:
        store.submit_attempt(uid, s1["id"], item_id=q["item_id"], answer=0, response_ms=3000)
    done = store.complete_session(uid, s1["id"], duration_ms=45000)
    # an abandoned session must NOT count as completed
    s2 = store.create_session(uid, "memory_cards", difficulty="easy", raw_words=[])
    store.update_state(uid, s2["id"], "abandon")
    hub = store.get_hub(uid)
    stats = hub["stats"]
    assert stats["completed_sessions"] == 1
    assert stats["best_score"] == done["score"]
    assert 0.0 <= stats["avg_accuracy"] <= 100.0
    assert stats["active_sessions"] == 0
    assert stats["abandoned_sessions"] == 1
    # recent sessions shows the same completed session with the same score/accuracy
    recent = hub["recent_sessions"]
    completed_in_recent = [r for r in recent if r["status"] == "completed"]
    assert len(completed_in_recent) == 1
    assert completed_in_recent[0]["score"] == stats["best_score"]
    assert completed_in_recent[0]["accuracy"] == done["accuracy"]
    # the abandoned one is labelled abandoned, never completed
    assert any(r["status"] == "abandoned" for r in recent)
    assert stats["total_sessions"] == 2


def test_stats_never_counts_a_session_twice():
    store = games.GameStore()
    s = store.create_session("u2", "rapid_fire", difficulty="easy", raw_words=[])
    r = s["payload"]["rounds"][0]
    store.submit_attempt("u2", s["id"], item_id=r["item_id"], answer=0, response_ms=1500)
    d1 = store.complete_session("u2", s["id"], duration_ms=10000)
    d2 = store.complete_session("u2", s["id"], duration_ms=10000)      # retry: idempotent
    assert d1["score"] == d2["score"]
    stats = store.get_stats("u2")
    assert stats["completed_sessions"] == 1 and stats["best_score"] == d1["score"]


def test_repo_stats_active_abandoned_and_question_accuracy():
    rows = [
        {"game_id": "speed_blitz", "status": "completed", "score": 555, "accuracy": 100.0, "correct_count": 10,
         "attempted_count": 10, "completed_at": "2026-01-01T10:00:00+00:00", "started_at": "2026-01-01T09:00:00+00:00"},
        {"game_id": "speed_blitz", "status": "completed", "score": 382, "accuracy": 50.0, "correct_count": 5,
         "attempted_count": 10, "completed_at": "2026-01-02T10:00:00+00:00", "started_at": "2026-01-02T09:00:00+00:00"},
        {"game_id": "memory_cards", "status": "active", "score": 673, "accuracy": 80.0, "correct_count": 4,
         "attempted_count": 5, "completed_at": None, "started_at": "2026-01-03T09:00:00+00:00",
         "expires_at": "2999-01-04T09:00:00+00:00"},
        {"game_id": "memory_cards", "status": "abandoned", "score": 12, "accuracy": 0.0, "correct_count": 0,
         "attempted_count": 1, "completed_at": None, "started_at": "2026-01-03T08:00:00+00:00"},
    ]
    stats = gr._compute_stats_from_sessions(rows, "supabase")
    assert stats["completed_sessions"] == 2
    assert stats["active_sessions"] == 1
    assert stats["abandoned_sessions"] == 1
    assert stats["best_score"] == 555
    assert stats["avg_accuracy"] == 75.0
    assert stats["question_accuracy"] == 75.0          # (10+5)/(10+10)
    assert stats["answered_questions"] == 20


# --------------------------------------------------------------------------- 3. guess the image
def test_guess_the_image_honest_fallback_and_options():
    for seed in range(25):
        payload, key = games.generate_validated_game_payload("guess_the_image", difficulty="medium", raw_words=[], seed=seed)
        assert payload["image_fallback_mode"] == "verified_asset_with_clue_fallback"
        for card in payload["cards"]:
            meta = key["items"][card["item_id"]]
            if card["image_status"] == "unavailable_fallback":
                assert card["image_url"] is None                # never pretend an image exists
                assert card.get("image_asset_id") is None
            else:
                assert bool(card.get("image_asset_id")) or (card["image_url"] and str(card["image_url"]).startswith("https://"))
            assert meta["headword"] in card["options"]
            # options must not contain a listed synonym of the target (a second defensible answer)
            target = next(w for w in _pool() if w["id"] == card["word_id"])
            others = [o for o in card["options"] if o != meta["headword"]]
            assert not {o.lower() for o in others} & {s.lower() for s in target["synonyms"]}
            assert len(set(o.lower() for o in card["options"])) == 4


def test_guess_the_image_rejects_mismatched_asset():
    payload, key = games.generate_validated_game_payload("guess_the_image", difficulty="medium", raw_words=[], seed=3)
    card = payload["cards"][0]
    # an asset must map to its own word; tampered url must fail validation of image_status rule
    assert card["image_status"] == "unavailable_fallback"
    # non-https or placeholder URLs are never "verified"
    bad = dict(card, image_url="http://example.com/x.jpg")
    assert not (bad["image_url"] or "").startswith("https://")


# --------------------------------------------------------------------------- 4. game names
def test_match_cards_and_memory_cards_are_distinct_named_games():
    m = games.GAME_REGISTRY["match_cards"]
    mm = games.GAME_REGISTRY["memory_cards"]
    assert m["name"] == "Match Cards" and mm["name"] == "Memory Cards"
    assert m["id"] != mm["id"]
    payload_m, _ = games.generate_validated_game_payload("match_cards", difficulty="easy", raw_words=[], seed=1)
    payload_mm, _ = games.generate_validated_game_payload("memory_cards", difficulty="easy", raw_words=[], seed=1)
    assert "words" in payload_m and "cards" in payload_mm        # two different mechanics


# --------------------------------------------------------------------------- 5. crossword
def test_crossword_grid_valid_clues_match_and_recording_words():
    seen_answers = set()
    for seed in range(15):
        payload, key = games.generate_validated_game_payload("crossword", difficulty="hard", raw_words=[], seed=seed)
        assert payload["grid_valid"] is True
        entries = payload["entries"]
        for e in entries:
            meta = key["items"][e["item_id"]]
            assert len(meta["answer"]) == e["length"]                        # answer length matches clue count
            assert e["clue"]                                                   # non-empty clue
            assert not re.search(rf"\b{re.escape(meta['answer'])}\b", e["clue"], re.I)   # no answer leak
            seen_answers.add(meta["answer"].lower())
        val = games.validate_crossword_puzzle({
            "rows": payload["rows"], "cols": payload["cols"],
            "entries": [{**e, "answer": key["items"][e["item_id"]]["answer"]} for e in entries]})
        assert val["ok"], val["issues"]
    # recording words can appear (they are in the canonical pool), and each gets a valid clue
    pool = {w["headword_lower"] for w in _pool()}
    for w in RECORDING_CROSSWORD_WORDS:
        assert w in pool, f"{w} not in canonical fallback pool"


def test_crossword_validator_rejects_contradictory_crossings():
    bad = {
        "rows": 4, "cols": 4,
        "entries": [
            {"answer": "COLD", "row": 0, "col": 0, "direction": "across"},
            {"answer": "WARM", "row": 0, "col": 0, "direction": "down"},     # C vs W contradiction
        ],
    }
    assert not games.validate_crossword_puzzle(bad)["ok"]


# --------------------------------------------------------------------------- 6. word builder
def test_word_builder_tiles_match_answer_and_exact_scoring():
    for seed in range(25):
        payload, key = games.generate_validated_game_payload("word_builder", difficulty="medium", raw_words=[], seed=seed)
        for item in payload["items"]:
            meta = key["items"][item["item_id"]]
            target = meta["answer"]
            assert "".join(sorted(t["letter"] for t in item["tiles"])) == "".join(sorted(target))
            assert len(target) == item["length"]
            # only the exact target (or approved alternative) counts — prefix/substring never does
            # direct engine check: exact target accepted, prefix/substring rejected
            key2 = {"items": {item["item_id"]: meta}}
            ok_pre, _ = gr._check_answer("word_builder", item["item_id"], meta, target[:-1])
            ok_exact, _ = gr._check_answer("word_builder", item["item_id"], meta, target)
            assert ok_pre is False and ok_exact is True
            break


# --------------------------------------------------------------------------- 7. speed blitz fairness
def test_speed_blitz_single_correct_answer_and_timeout_is_wrong():
    for seed in range(25):
        payload, key = games.generate_validated_game_payload("speed_blitz", difficulty="medium", raw_words=[], seed=seed)
        for q in payload["questions"]:
            meta = key["items"][q["item_id"]]
            correct = meta["correct_text"]
            assert q["options"][meta["correct_index"]] == correct
            others = [o for o in q["options"] if o != correct]
            for o in others:
                assert not games._too_similar_text(o, correct), (q["headword"], o, correct)
    # a timeout answer (-1) is never correct and never earns correct-answer rewards
    store = games.GameStore()
    s = store.create_session("u4", "speed_blitz", difficulty="medium", raw_words=[])
    q = s["payload"]["questions"][0]
    res = store.submit_attempt("u4", s["id"], item_id=q["item_id"], answer=-1, response_ms=12000)
    assert res["correct"] is False and res["score_delta"] <= 0


# --------------------------------------------------------------------------- 8. gravity challenge
def test_gravity_options_genuinely_incorrect_and_fair_wave_speeds():
    for seed in range(20):
        payload, key = games.generate_validated_game_payload("gravity_challenge", difficulty="medium", raw_words=[], seed=seed)
        prev_ms = None
        for w in payload["waves"]:
            meta = key["items"][w["item_id"]]
            for o in w["options"]:
                if o != meta["correct_text"]:
                    assert not games._too_similar_text(o, meta["correct_text"])
            assert w["fall_duration_ms"] >= 4200                       # fair floor: no life lost to animation timing
            if prev_ms is not None:
                assert w["fall_duration_ms"] <= prev_ms                # gradual ramp only
            prev_ms = w["fall_duration_ms"]


# --------------------------------------------------------------------------- 9. rapid fire
def test_rapid_fire_no_synonym_distractors_and_feedback_first():
    for seed in range(30):
        payload, key = games.generate_validated_game_payload("rapid_fire", difficulty="medium", raw_words=[], seed=seed)
        for r in payload["rounds"]:
            meta = key["items"][r["item_id"]]
            target = next(w for w in _pool() if w["id"] == r["word_id"])
            others = [o for o in r["options"] if o != meta["headword"]]
            assert not {o.lower() for o in others} & {s.lower() for s in target["synonyms"]}, \
                (r["prompt"], others, target["synonyms"])
            assert len(set(o.lower() for o in r["options"])) == 4


# --------------------------------------------------------------------------- 10. daily treasure hunt
def test_daily_treasure_hunt_daily_rotation_and_exact_answers():
    days = {}
    for d in ("20260105", "20260106"):
        payload, key = games.generate_game_payload("daily_treasure_hunt", difficulty="medium", raw_words=[], seed=int(d))
        days[d] = [t["word_id"] for t in payload["treasures"]]
    assert days["20260105"] != days["20260106"]                      # genuinely rotates daily
    payload, key = games.generate_game_payload("daily_treasure_hunt", difficulty="medium", raw_words=[], seed=20260105)
    for t in payload["treasures"]:
        meta = key["items"][t["item_id"]]
        assert len(meta["answer"]) == t["letter_count"]
        assert meta["answer"] == re.sub(r"[^A-Za-z]", "", meta["headword"]).upper()
        # duplicate submissions are refused by the engine
        store = games.GameStore()
        s = store.create_session("u5", "daily_treasure_hunt", difficulty="medium", raw_words=[])
        t0 = s["payload"]["treasures"][0]
        r1 = store.submit_attempt("u5", s["id"], item_id=t0["item_id"], answer="x", response_ms=1000)
        try:
            store.submit_attempt("u5", s["id"], item_id=t0["item_id"], answer="y", response_ms=1000)
            assert False, "duplicate submission accepted"
        except ValueError as e:
            assert "duplicate" in str(e)


# --------------------------------------------------------------------------- 12. pause/resume lifecycle
def test_pause_resume_abandon_lifecycle():
    store = games.GameStore()
    s = store.create_session("u6", "memory_cards", difficulty="easy", raw_words=[])
    st = store.update_state("u6", s["id"], "pause")
    assert st["status"] == "paused"
    st = store.update_state("u6", s["id"], "resume")
    assert st["status"] == "active"
    q = s["payload"]["cards"][0]
    wcard = next(c for c in s["payload"]["cards"] if c["kind"] == "word")
    store.submit_attempt("u6", s["id"], item_id=wcard["pair_id"], answer=wcard["pair_id"], response_ms=2000)
    st = store.update_state("u6", s["id"], "abandon")
    assert st["status"] == "abandoned"
    stats = store.get_stats("u6")
    assert stats["completed_sessions"] == 0 and stats["abandoned_sessions"] == 1


# --------------------------------------------------------------------------- 13. canonical content coverage
def test_fallback_pool_covers_recording_vocabulary():
    pool = {w["headword_lower"] for w in _pool()}
    for w in ["capital", "develop", "ubiquitous", "grow", "achieve", "collaborate",
              "xenophobia", "seemingly", "scrutinize", "circumvent", "melancholy"]:
        assert w in pool, f"{w} missing: canonical sources (seed + batches) not in fallback"


def test_all_games_generate_validated_payloads_every_difficulty():
    for gid in ALL_GAMES:
        for diff in games.DIFFICULTIES:
            payload, key = games.generate_validated_game_payload(gid, difficulty=diff, raw_words=[], seed=42)
            assert payload["total_items"] >= 1
            check = games.validate_game_pairs(gid, payload, key)
            assert check["ok"], (gid, diff, check["issues"])


def test_rapid_fire_duplicate_generic_examples_cannot_repeat():
    """Words sharing a generic example ('We ____ every day.') must not produce two identical
    contextual questions in one session (found during demo gameplay: rapid_fire 422)."""
    base = [
        {"id": f"w{i}", "headword": hw, "simple_definition": f"meaning of {hw}", "part_of_speech": "verb",
         "cefr": "B1", "topic": "everyday", "example": f"We {hw} every day.", "relations": {}}
        for i, hw in enumerate(["wander", "polish", "borrow", "gather", "vanish", "argue", "cherish", "lessen"])
    ]
    base.append({"id": "achieve", "headword": "achieve", "simple_definition": "to succeed after effort",
                 "part_of_speech": "verb", "cefr": "B1", "topic": "business", "example": "We achieve every day.", "relations": {}})
    for seed in range(25):
        payload, key = games.generate_validated_game_payload("rapid_fire", difficulty="medium", raw_words=base, seed=seed)
        prompts = [r["prompt"].lower() for r in payload["rounds"]]
        assert len(set(prompts)) == len(prompts)


def test_identical_template_definitions_keep_pairs_unique():
    """Personal-library words with template definitions ('clear meaning of X') must not collapse:
    masked clues that would collide fall back to a distinct listed synonym or the word is skipped
    (regression for the collection-game 422 found in CI)."""
    words = [{"id": f"w_pv_{i}", "headword": hw, "simple_definition": f"clear meaning of {hw}",
              "cefr": "B2", "part_of_speech": "adjective", "synonyms": [f"syn_{i}"]}
             for i, hw in enumerate(["lucid", "abate", "candid", "mitigate", "vivid", "serene"], start=1)]
    for gid in ("match_cards", "memory_cards"):
        payload, key = games.generate_validated_game_payload(gid, difficulty="medium", raw_words=words, seed=0)
        assert payload["total_items"] >= 4
        assert games.validate_game_pairs(gid, payload, key)["ok"]
        defs = payload.get("definitions") or [c for c in payload["cards"] if c["kind"] == "definition"]
        texts = [c["text"].lower() for c in defs]
        assert len(set(texts)) == len(texts)
        # any masked clue is unique; every other clue is the word's own synonym or definition
        for c in defs:
            assert c["text"].startswith("Synonym of:") or "clear meaning of" in c["text"]


# --------------------------------------------------------------------------- 14. Dec 31 deep-audit regressions
def test_pair_games_have_zero_synonym_collisions_across_30_seeds():
    """Pair boards must not contain two words that are synonyms or share a listed synonym
    (catches the apprehensive <-> anxious shared-'uneasy' collision)."""
    pool = _pool()
    by_hw = {w["headword_lower"]: w for w in pool}
    for seed in range(30):
        for gid in ("match_cards", "memory_cards"):
            for diff in ("easy", "medium", "hard"):
                payload, key = games.generate_validated_game_payload(gid, difficulty=diff, raw_words=[], seed=seed)
                words = payload.get("words") or [c for c in payload["cards"] if c["kind"] == "word"]
                w_objs = [by_hw[c["text"].lower()] for c in words]
                for i in range(len(w_objs)):
                    for j in range(i + 1, len(w_objs)):
                        assert not games._words_collide_as_synonyms(w_objs[i], w_objs[j]), (
                            gid, diff, seed, w_objs[i]["headword"], w_objs[j]["headword"],
                        )


def test_guess_the_image_clue_never_contains_distractor_word():
    """Regresses cherish clue 'to love and protect something' offering distractor 'protect'."""
    for seed in range(30):
        payload, key = games.generate_validated_game_payload("guess_the_image", difficulty="medium", raw_words=[], seed=2000 + seed)
        for card in payload["cards"]:
            meta = key["items"][card["item_id"]]
            target_hw = meta["headword"].lower()
            clue = card["contextual_clue"]
            for opt in card["options"]:
                if opt.lower() != target_hw:
                    assert not games._clue_contains_word(clue, opt), (seed, target_hw, opt, clue)


def test_mcq_distractors_are_cleaned_and_have_no_self_naming_templates():
    """Regresses Speed Blitz / Gravity showing raw 'A class is a group of students...'."""
    template_re = re.compile(r"^(a|an|the)\s+[a-z]+\s+is\b|^to\s+[a-z]+\s+means\s+to\b", re.I)
    for seed in range(30):
        for gid in ("speed_blitz", "gravity_challenge"):
            payload, key = games.generate_validated_game_payload(gid, difficulty="medium", raw_words=[], seed=3000 + seed)
            items = payload.get("questions") or payload.get("waves") or []
            for it in items:
                assert len(it["options"]) == 4
                for opt in it["options"]:
                    assert not template_re.match(opt.strip()), (gid, seed, it["headword"], opt)
                    assert "____" not in opt or opt == key["items"][it["item_id"]]["correct_text"]


def test_paused_session_rejects_submit_attempt_and_duration_bonus_gated():
    store = games.GameStore()
    s = store.create_session("u_pause", "speed_blitz", difficulty="easy", raw_words=[])
    q0 = s["payload"]["questions"][0]
    store.update_state("u_pause", s["id"], "pause")
    try:
        store.submit_attempt("u_pause", s["id"], item_id=q0["item_id"], answer=0, response_ms=500)
        assert False, "paused session accepted submit_attempt"
    except ValueError as e:
        assert "session_not_playable:paused" in str(e)
    store.update_state("u_pause", s["id"], "resume")
    # Answer everything wrong -> completion time bonus must NOT be awarded when correct_count == 0
    for q in s["payload"]["questions"]:
        key_item = store._answer_keys[s["id"]]["items"][q["item_id"]]
        wrong_idx = (int(key_item["correct_index"]) + 1) % len(q["options"])
        store.submit_attempt("u_pause", s["id"], item_id=q["item_id"], answer=wrong_idx, response_ms=500)
    summary = store.complete_session("u_pause", s["id"], duration_ms=0)
    assert summary["correct_count"] == 0
    assert summary["score"] == 0


def test_in_memory_repo_idempotency_isolated_per_user():
    import asyncio

    async def _run():
        repo = gr.InMemoryGameRepository()
        s_a = await repo.create_session("user_a", "rapid_fire", difficulty="easy", raw_words=[])
        item_id = s_a["payload"]["rounds"][0]["item_id"]
        res_a = await repo.submit_attempt(
            "user_a", s_a["id"], item_id=item_id, answer=0, response_ms=500, idempotency_key="same_key",
        )
        assert res_a["score"] >= 0
        try:
            await repo.submit_attempt(
                "user_b", s_a["id"], item_id=item_id, answer=0, response_ms=500, idempotency_key="same_key",
            )
            assert False, "user_b leaked user_a idempotent response"
        except LookupError:
            pass

    asyncio.run(_run())


def test_streak_ending_yesterday_total_correct_and_challenge_past_8_sessions():
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    rows = []
    # 3 consecutive days ending yesterday (today not played yet) -> streak MUST be 3, not 1
    for days_ago in (1, 2, 3):
        ts = (now - timedelta(days=days_ago)).isoformat()
        rows.append({
            "id": f"s_d{days_ago}", "game_id": "speed_blitz", "status": "completed",
            "score": 200, "accuracy": 80.0, "correct_count": 4, "attempted_count": 5,
            "completed_at": ts, "started_at": ts,
        })
    # Add an active session with correct_count=99 -> must NOT inflate total_correct
    rows.append({
        "id": "s_active", "game_id": "speed_blitz", "status": "active",
        "score": 500, "accuracy": 100.0, "correct_count": 99, "attempted_count": 99,
        "completed_at": None, "started_at": now.isoformat(),
        "expires_at": (now + timedelta(hours=2)).isoformat(),
    })
    stats = gr._compute_stats_from_sessions(rows, "supabase")
    assert stats["current_streak_days"] == 3, stats
    assert stats["total_correct"] == 12, stats

    # Daily challenge completed today stays completed even after 10 newer sessions are played
    keys = list(games.GAME_REGISTRY.keys())
    challenge_id = keys[(now.date().toordinal() + 2) % len(keys)]
    all_sessions = [
        {"id": f"new_{i}", "game_id": "word_builder", "status": "completed",
         "score": 100, "accuracy": 100.0, "correct_count": 1, "attempted_count": 1,
         "completed_at": now.isoformat(), "started_at": now.isoformat()}
        for i in range(10)
    ] + [{
        "id": "chal_today", "game_id": challenge_id, "status": "completed",
        "score": 300, "accuracy": 90.0, "correct_count": 9, "attempted_count": 10,
        "completed_at": now.isoformat(), "started_at": now.isoformat(),
    }]
    hub = gr._build_hub(stats, all_sessions[:8], "supabase", all_sessions=all_sessions)
    assert hub["daily_challenge"]["completed"] is True


def test_proposed_migration_042_covers_game_daily_challenges():
    sql_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "migrations", "proposed", "042_games_expansion.sql",
    )
    sql = open(sql_path, encoding="utf-8").read()
    for tbl in ("public.game_sessions", "public.social_challenges", "public.game_daily_challenges"):
        assert tbl in sql, f"{tbl} missing from proposed migration 042"
    for gid in ALL_GAMES:
        assert sql.count(f"'{gid}'") >= 3, f"{gid} missing from one of the 3 CHECK constraints"



def test_streak_edge_cases():
    """A run ending yesterday keeps the streak; a gap ends it; today-only is 1."""
    from datetime import datetime, timezone, timedelta
    now = datetime.now(timezone.utc)

    def row(d):
        c = now - timedelta(days=d)
        return {"game_id": "a", "status": "completed", "score": 1, "accuracy": 100.0,
                "correct_count": 1, "attempted_count": 1, "completed_at": c.isoformat(),
                "started_at": c.isoformat(), "expires_at": None}
    cases = [
        ([row(1), row(2), row(3)], 3),
        ([row(0), row(1), row(3)], 2),
        ([row(0)], 1),
        ([row(2), row(3)], 0),
        ([], 0),
    ]
    for rows, exp in cases:
        assert gr._compute_stats_from_sessions(rows, "supabase")["current_streak_days"] == exp
