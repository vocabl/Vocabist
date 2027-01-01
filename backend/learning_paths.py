"""Personal learning paths (pure, deterministic).

A path turns one learning goal into ordered stages built only from PUBLISHED content and
the learner's own progress:

  learn     new or unfinished words for the goal          done: every word answered correctly once
  partners  natural word partners (collocation questions)  done: every word used correctly in context
  scenario  a reviewed real-world scenario                 done: scenario_completed event
  read      a reviewed article                             done: article_completed event
  use       write your own sentences                       done: a sentence that uses each word
  review    recall and review all path words               done: every word RECALLING or MASTERED
  custom    words the learner added from connections       done: every word answered correctly once

Completion is always derived on the server from existing data (user_word_progress, analytics
events); the client never reports it, paths award no XP and nothing here schedules reviews
(FSRS-6 does). AI may only rewrite the title, description and per-stage "why" text; its
output is validated by ``validate_ai_texts`` and never adds or removes words.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Optional, Set

CEFR = ["A1", "A2", "B1", "B2", "C1", "C2"]
WORDS_PER_STAGE = 6
MAX_PATH_WORDS = 12
MAX_CUSTOM_WORDS = 12
MIN_PATH_WORDS = 3
ACTIVE_STATUSES = ("active", "paused")
FINAL_STATUSES = ("completed", "abandoned")

GOALS: Dict[str, Dict[str, Any]] = {
    "everyday": {"name": "Everyday English", "topics": ["everyday", "emotions"],
                 "article_topics": ["everyday"], "scenarios": ["everyday", "meeting_people", "shopping", "travel", "social",
                                                    "problem_solving"]},
    "speaking": {"name": "Conversational English", "topics": ["everyday", "emotions", "society"],
                 "article_topics": ["everyday", "society"], "scenarios": ["social", "meeting_people", "everyday", "meetings"]},
    "professional": {"name": "Professional English", "topics": ["business", "society"],
                     "article_topics": ["business"], "scenarios": ["workplace", "meetings", "correspondence",
                                                                   "presentations"]},
    "career": {"name": "English for your career", "topics": ["business", "society", "academic"],
               "article_topics": ["business"], "scenarios": ["workplace", "correspondence", "presentations"]},
    "study_abroad": {"name": "English for studying abroad", "topics": ["academic", "everyday"],
                     "article_topics": ["academic", "everyday"], "scenarios": ["education", "travel", "everyday"]},
    "academic": {"name": "Academic vocabulary", "topics": ["academic", "science"],
                 "article_topics": ["academic", "science"], "scenarios": ["education", "reading_writing"]},
    "reading": {"name": "Reading comprehension", "topics": [],
                "article_topics": [], "scenarios": ["reading_writing", "education"]},
    "writing": {"name": "Clearer writing", "topics": ["academic", "business"],
                "article_topics": ["academic", "business"], "scenarios": ["correspondence", "reading_writing"]},  # writing
    "proficiency_test": {"name": "English test preparation", "topics": ["academic"],
                         "article_topics": ["academic", "science"], "scenarios": ["education", "reading_writing"]},
}
# Goals that need active production get a sentence-writing stage.
PRODUCTION_GOALS = {"writing", "speaking", "professional", "career", "everyday", "study_abroad"}

STAGE_COPY = {
    "learn": ("Essential vocabulary", "Meet the core words for this goal and recognise them in context."),
    "learn2": ("More useful words", "A second set of words, once the first ones feel familiar."),
    "partners": ("Natural word partners", "Words sound natural with the right partners: “make a decision”, not “do a decision”."),
    "scenario": ("Use it in a real situation", "Practise the language of a realistic situation before you need it."),
    "read": ("Read in context", "Seeing words in a longer text helps you understand and remember them."),
    "use": ("Write your own sentences", "Producing a word yourself is the step from knowing it to using it."),
    "review": ("Recall and review", "Bring every word back from memory until you can recall it reliably."),
    "custom": ("Words you added", "Words you chose from connected words."),
    "expressions": ("Phrasal verbs and expressions",
                    "Everyday English is full of short expressions like “put off” or “keep in mind”: learn what they "
                    "mean and how they are used."),
}
EXPRESSION_TYPES = ("phrasal_verb", "idiom", "expression")
EXPRESSION_GOALS = {"everyday", "speaking", "professional", "career", "study_abroad", "writing"}
MAX_EXPRESSIONS = 4
MINUTES = {"learn": 2.0, "partners": 1.0, "use": 2.0, "review": 1.0, "custom": 2.0, "scenario": 8.0,
           "expressions": 2.0}


def _lvl(v: Any) -> Optional[int]:
    v = (v or "").upper() if isinstance(v, str) else None
    return CEFR.index(v) if v in CEFR else None


def _has_partner(w: Dict[str, Any]) -> bool:
    """Same rule as the collocation question: one stored phrase with the exact headword once."""
    hw = (w.get("headword") or "").lower()
    if not hw or " " in hw:
        return False
    for c in w.get("collocations") or []:
        if isinstance(c, str):
            toks = [t.strip(".,;:!?").lower() for t in c.split()]
            if len(toks) >= 2 and toks.count(hw) == 1:
                return True
    return False


def _closest(items: List[Dict[str, Any]], level: Optional[int], done: Set[str]) -> Optional[Dict[str, Any]]:
    """Unfinished first, then closest CEFR level (one level above is as good as equal)."""
    def key(x):
        lv = _lvl(x.get("level"))
        dist = 9 if lv is None or level is None else (abs(lv - level) if lv <= level else max(0, lv - level - 1))
        return (x.get("id") in done, dist, x.get("id") or "")
    return sorted(items, key=key)[0] if items else None


# --------------------------------------------------------------------------- building
def build_path(goal: str, profile: Dict[str, Any], published: Iterable[Dict[str, Any]],
               progresses: Iterable[Dict[str, Any]], saved_ids: Iterable[str],
               articles: Iterable[Dict[str, Any]], scenarios: Iterable[Dict[str, Any]],
               read_ids: Set[str], scenarios_done: Set[str]) -> Dict[str, Any]:
    """A path document (title, description, level, stages, personalisation) or raises
    ValueError when there is not enough published content for the goal."""
    if goal not in GOALS:
        raise ValueError("unknown goal")
    g = GOALS[goal]
    published = [w for w in published if w.get("id") and (w.get("status") or "PUBLISHED") == "PUBLISHED"]
    expressions = [w for w in published if (w.get("entry_type") or "word") in EXPRESSION_TYPES]
    published = [w for w in published if (w.get("entry_type") or "word") not in EXPRESSION_TYPES]
    prog = {p["word_id"]: p for p in progresses if p.get("word_id")}
    saved = [s for s in dict.fromkeys(saved_ids or [])]
    level = _lvl(profile.get("level"))
    exam = profile.get("exam_slug")

    def relevant(w):
        if goal == "proficiency_test" and exam and exam in (w.get("exam_relevance") or []):
            return True
        return not g["topics"] or w.get("topic") in g["topics"]

    pool = [w for w in published if relevant(w)]
    broadened = False
    if len([w for w in pool if (prog.get(w["id"]) or {}).get("status") != "MASTERED"]) < MIN_PATH_WORDS:
        pool, broadened = published, True
    mastered = [w for w in pool if (prog.get(w["id"]) or {}).get("status") == "MASTERED"]
    pool = [w for w in pool if (prog.get(w["id"]) or {}).get("status") != "MASTERED"]

    def started(w):
        return int((prog.get(w["id"]) or {}).get("times_seen") or 0) > 0

    def level_key(w):
        lv = _lvl(w.get("cefr"))
        if lv is None or level is None:
            dist = 3
        elif lv in (level, level + 1):
            dist = 0
        else:
            dist = abs(lv - level) + (1 if lv < level else 0)
        return (dist, -(w.get("academic_importance") or 0), -(w.get("frequency") or 0), w.get("headword") or "")

    in_progress = sorted((w for w in pool if started(w)),
                         key=lambda w: (float((prog.get(w["id"]) or {}).get("mastery_score") or 0), w["id"]))
    saved_set = set(saved)
    saved_new = [w for w in pool if not started(w) and w["id"] in saved_set]
    fresh = sorted((w for w in pool if not started(w) and w["id"] not in saved_set), key=level_key)
    chosen: List[Dict[str, Any]] = []
    for w in in_progress[:WORDS_PER_STAGE] + saved_new + fresh:
        if len(chosen) >= MAX_PATH_WORDS:
            break
        if w not in chosen:
            chosen.append(w)
    if len(chosen) < MIN_PATH_WORDS:
        raise ValueError("not enough published vocabulary for this goal yet")

    ids = [w["id"] for w in chosen]
    stages: List[Dict[str, Any]] = []

    def add(kind, copy_key=None, **extra):
        t, why = STAGE_COPY[copy_key or kind]
        stages.append({"key": f"s{len(stages) + 1}", "kind": kind, "title": t, "why": why, **extra})

    add("learn", word_ids=ids[:WORDS_PER_STAGE])
    if len(ids) > WORDS_PER_STAGE:
        add("learn", "learn2", word_ids=ids[WORDS_PER_STAGE:])
    partners = [w["id"] for w in chosen if _has_partner(w)]
    if len(partners) >= 2:
        add("partners", word_ids=partners[:WORDS_PER_STAGE], mode="collocation")
    if goal in EXPRESSION_GOALS and expressions:
        ex_pool = [w for w in expressions if (prog.get(w["id"]) or {}).get("status") != "MASTERED"]
        ex_pool.sort(key=lambda w: (not started(w), w.get("topic") not in g["topics"], level_key(w)))
        ex_ids = [w["id"] for w in ex_pool[:MAX_EXPRESSIONS]]
        if ex_ids:
            add("expressions", word_ids=ex_ids)
    scen = [s for s in scenarios if (s.get("status") or "") == "PUBLISHED" and s.get("category") in g["scenarios"]]
    sc = _closest(scen, level, scenarios_done)
    if sc:
        add("scenario", scenario_id=sc["id"], ref_title=sc.get("title"))
    arts = [a for a in articles if (a.get("status") or "PUBLISHED") == "PUBLISHED"
            and (not g["article_topics"] or a.get("topic") in g["article_topics"])]
    art = _closest(arts, level, read_ids)
    if art:
        add("read", article_id=art["id"], ref_title=art.get("title"), minutes=art.get("minutes"))
    if goal in PRODUCTION_GOALS:
        add("use", word_ids=ids[:3])
    add("review", word_ids=ids)

    levels = sorted(x for x in (_lvl(w.get("cefr")) for w in chosen) if x is not None)
    path_level = CEFR[levels[len(levels) // 2]] if levels else None
    why_you: List[str] = [f"Goal: {g['name']}."]
    if level is not None:
        why_you.append(f"Matched to your level ({CEFR[level]}): new words at or just above it come first.")
    if in_progress[:WORDS_PER_STAGE]:
        n = len([w for w in in_progress[:WORDS_PER_STAGE] if w["id"] in ids])
        why_you.append(f"Includes {n} {'word' if n == 1 else 'words'} you started but have not mastered.")
    if saved_new and any(w["id"] in ids for w in saved_new):
        n = len([w for w in saved_new if w["id"] in ids])
        why_you.append(f"Includes {n} saved {'word' if n == 1 else 'words'}.")
    if mastered:
        why_you.append(f"Leaves out {len(mastered)} {'word' if len(mastered) == 1 else 'words'} you have already mastered.")
    if broadened:
        why_you.append("There are few published words for this goal yet, so other topics are included.")
    return {
        "goal": goal, "title": g["name"],
        "description": f"A step-by-step path for {g['name'].lower()}: {len(ids)} words, practised in context.",
        "level": path_level, "stages": stages, "generator": "rules", "personalization": why_you,
    }


# --------------------------------------------------------------------------- evaluation
def _skills(p: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    sk = (p or {}).get("skills")
    return sk if isinstance(sk, dict) else {}


def _word_done(kind: str, p: Optional[Dict[str, Any]], sentence_ids: Set[str], wid: str) -> bool:
    p = p or {}
    if kind in ("learn", "custom"):
        return int(p.get("times_correct") or 0) > 0
    if kind in ("partners", "expressions"):
        return int(_skills(p).get("context") or 0) > 0 or p.get("status") == "MASTERED"
    if kind == "use":
        return wid in sentence_ids
    if kind == "review":
        return p.get("status") in ("RECALLING", "MASTERED")
    return False


def evaluate(path: Dict[str, Any], published_ids: Set[str], prog_by_id: Dict[str, Dict[str, Any]],
             read_ids: Set[str], scenarios_done: Set[str], sentence_ids: Set[str],
             published_articles: Set[str], published_scenarios: Set[str]) -> Dict[str, Any]:
    """Per-stage progress, the current stage and the next activity. Words or content that
    are no longer published are left out (a stage with nothing left is 'unavailable')."""
    pid = path.get("id")
    stages_out = []
    total = done_total = 0
    current = None
    for st in path.get("stages") or []:
        kind = st.get("kind")
        s = {k: st.get(k) for k in ("key", "kind", "title", "why", "mode", "article_id", "scenario_id",
                                    "ref_title", "minutes")}
        if kind in ("read", "scenario"):
            ref = st.get("article_id") if kind == "read" else st.get("scenario_id")
            ok_ref = ref in (published_articles if kind == "read" else published_scenarios)
            finished = ref in (read_ids if kind == "read" else scenarios_done)
            s.update({"word_ids": [], "done_items": int(finished), "total_items": 1 if ok_ref else 0})
            s["state"] = "unavailable" if not ok_ref else ("done" if finished else "todo")
        else:
            wids = [w for w in (st.get("word_ids") or []) if w in published_ids]
            done_w = [w for w in wids if _word_done(kind, prog_by_id.get(w), sentence_ids, w)]
            s.update({"word_ids": wids, "done_word_ids": done_w, "done_items": len(done_w), "total_items": len(wids)})
            s["state"] = "unavailable" if not wids else ("done" if len(done_w) == len(wids) else "todo")
        if s["state"] != "unavailable":
            total += s["total_items"]
            done_total += s["done_items"]
        if s["state"] == "todo" and current is None:
            current = s["key"]
            s["state"] = "current"
        s["href"] = activity_href(pid, s)
        stages_out.append(s)
    available = [s for s in stages_out if s["state"] != "unavailable"]
    complete = bool(available) and all(s["state"] == "done" for s in available)
    nxt = next((s for s in stages_out if s["key"] == current), None)
    return {
        "stages": stages_out, "current_stage": current, "complete": complete,
        "progress": {"done": done_total, "total": total,
                     "percent": round(100 * done_total / total) if total else 0},
        "next_activity": {"stage": nxt["key"], "title": nxt["title"], "href": nxt["href"],
                          "kind": nxt["kind"]} if nxt else None,
        "stages_done": sum(1 for s in available if s["state"] == "done"),
        "stages_total": len(available),
    }


def activity_href(path_id: Optional[str], s: Dict[str, Any]) -> Optional[str]:
    kind = s.get("kind")
    if kind == "read" and s.get("article_id"):
        return f"/read/{s['article_id']}"
    if kind == "scenario" and s.get("scenario_id"):
        return f"/scenarios/{s['scenario_id']}"
    if kind == "use":
        left = [w for w in s.get("word_ids") or [] if w not in set(s.get("done_word_ids") or [])]
        return f"/word/{(left or s.get('word_ids') or [''])[0]}" if s.get("word_ids") else None
    if path_id and s.get("word_ids"):
        return f"/session?source=path&ref={path_id}:{s['key']}"
    return None


def estimate_minutes(stages: List[Dict[str, Any]]) -> int:
    total = 0.0
    for s in stages:
        kind = s.get("kind")
        if kind == "read":
            total += float(s.get("minutes") or 5)
        elif kind == "scenario":
            total += MINUTES["scenario"]
        else:
            total += MINUTES.get(kind, 1.0) * len(s.get("word_ids") or [])
    return int(math.ceil(total))


def stage_practice_ids(path: Dict[str, Any], stage_key: Optional[str], published_ids: Set[str],
                       prog_by_id: Dict[str, Dict[str, Any]], sentence_ids: Set[str]) -> Dict[str, Any]:
    """Word ids (unfinished first) and question mode for a practice session on one stage
    (default: the current stage). Unknown stage or non-word stage -> empty."""
    stages = path.get("stages") or []
    st = None
    if stage_key:
        st = next((s for s in stages if s.get("key") == stage_key), None)
    else:
        for s in stages:
            wids = [w for w in (s.get("word_ids") or []) if w in published_ids]
            if wids and not all(_word_done(s.get("kind"), prog_by_id.get(w), sentence_ids, w) for w in wids):
                st = s
                break
    if not st or st.get("kind") in ("read", "scenario", "use"):
        return {"word_ids": [], "mode": None, "stage": None}
    wids = [w for w in (st.get("word_ids") or []) if w in published_ids]
    wids.sort(key=lambda w: _word_done(st.get("kind"), prog_by_id.get(w), sentence_ids, w))
    return {"word_ids": wids, "mode": st.get("mode"), "stage": st.get("key")}


def add_custom_word(stages: List[Dict[str, Any]], word_id: str) -> List[Dict[str, Any]]:
    """Stages with `word_id` added to the 'Words you added' stage (created before review).
    Raises ValueError when it is already in the path or the stage is full."""
    if any(word_id in (s.get("word_ids") or []) for s in stages):
        raise ValueError("This word is already in your path.")
    out = [dict(s) for s in stages]
    custom = next((s for s in out if s.get("kind") == "custom"), None)
    if custom is None:
        if len(out) >= 12:
            raise ValueError("This path has no room for more stages.")
        t, why = STAGE_COPY["custom"]
        keys = {s.get("key") for s in out}
        n = len(out) + 1
        while f"s{n}" in keys:
            n += 1
        custom = {"key": f"s{n}", "kind": "custom", "title": t, "why": why, "word_ids": []}
        idx = next((i for i, s in enumerate(out) if s.get("kind") == "review"), len(out))
        out.insert(idx, custom)
    if len(custom["word_ids"]) >= MAX_CUSTOM_WORDS:
        raise ValueError("You have added the maximum number of words to this path.")
    custom["word_ids"] = list(custom["word_ids"]) + [word_id]
    return out


# --------------------------------------------------------------------------- AI text
_CTRL = re.compile(r"[\x00-\x1f\x7f<>]")
AI_LIMITS = {"title": 80, "description": 300, "why": 220}


def ai_prompt(goal: str, level: Optional[str], stages: List[Dict[str, Any]],
              headwords: Dict[str, str]) -> List[Dict[str, str]]:
    lines = []
    for s in stages:
        words = ", ".join(headwords.get(w, "") for w in s.get("word_ids") or [] if headwords.get(w))
        extra = s.get("ref_title") or ""
        lines.append(f'- {s["key"]} ({s["kind"]}): {words or extra}')
    return [
        {"role": "system", "content": "You write short, warm, specific copy for an English vocabulary app. "
                                      "Return ONLY JSON. Plain text, no markdown, no emojis."},
        {"role": "user", "content": (
            f"Learning goal: {GOALS[goal]['name']}. Learner level: {level or 'not set'}.\n"
            "The stages below are fixed; do not add, remove or rename words.\n" + "\n".join(lines) + "\n"
            'Return JSON {"title": "max 60 characters", "description": "one or two sentences", '
            '"why": {"<stage key>": "one sentence: why this stage helps with the goal"}}')},
    ]


def _clean(v: Any, limit: int) -> Optional[str]:
    if not isinstance(v, str):
        return None
    v = " ".join(_CTRL.sub(" ", v).split())
    return v[:limit] if v else None


_TITLE_STOP = {"for", "your", "the", "and", "of", "to", "a", "an", "in", "on", "with", "english"}


def _title_words(text: str) -> Set[str]:
    """Content words of a path title (lowercased). "studying"/"studied" -> "study"."""
    out = set()
    for w in re.findall(r"[a-z]+", (text or "").lower()):
        if w in _TITLE_STOP or len(w) < 3:
            continue
        if w.endswith("ing") and len(w) > 5:
            w = w[:-3]
        elif w.endswith("ed") and len(w) > 4:
            w = w[:-2]
        out.add(w)
    return out


def title_matches_goal(title: str, goal: str) -> bool:
    """An AI-written title must still describe the goal the learner chose.

    A study-abroad path titled "Advanced Academic English" or a career path titled "Academic
    English" says the wrong thing, so its title is rejected (the rule-based title and the AI
    description/why texts are used instead)."""
    if goal not in GOALS:
        return False
    need = _title_words(GOALS[goal]["name"])
    if not need:
        return True
    have = _title_words(title)
    return need <= have or (len(need) == 1 and need <= have)


def validate_ai_texts(data: Any, stage_keys: List[str], goal: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Accept only {title, description, why{key: text}} for the given keys; anything else
    (extra keys, word lists, missing stages) is ignored. None when unusable. When `goal` is
    given, an AI title that doesn't describe that goal is rejected (the rest of the copy is kept
    by apply_ai_texts)."""
    if not isinstance(data, dict):
        return None
    title = _clean(data.get("title"), AI_LIMITS["title"])
    desc = _clean(data.get("description"), AI_LIMITS["description"])
    why_in = data.get("why") if isinstance(data.get("why"), dict) else {}
    why = {k: t for k in stage_keys if (t := _clean(why_in.get(k), AI_LIMITS["why"]))}
    if not title or not desc or len(why) < len(stage_keys):
        return None
    if goal and not title_matches_goal(title, goal):
        title = ""                      # rejected: apply_ai_texts keeps the deterministic title
    return {"title": title, "description": desc, "why": why}


def apply_ai_texts(doc: Dict[str, Any], ai: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(doc)
    # The title always names the learner's chosen goal (AI may only rewrite it when it keeps that
    # meaning); description and per-stage "why" are AI-written copy.
    out["title"] = ai["title"] or doc["title"]
    out["description"] = ai["description"]
    out["stages"] = [{**s, "why": ai["why"].get(s["key"], s["why"])} for s in doc["stages"]]
    out["generator"] = "rules+ai"
    return out
