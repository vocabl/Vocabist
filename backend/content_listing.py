"""Search, filters and pagination for situations and confused-word comparisons (pure).

Used by the learner lists (GET /api/scenarios, GET /api/comparisons) and the admin library
preview (GET /api/admin/library). No I/O: callers pass the rows.
"""
from __future__ import annotations

import unicodedata
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
MAX_LIMIT = 100
MAX_QUERY = 80


def _fold(text: str) -> str:
    t = unicodedata.normalize("NFKD", str(text or "")).lower().replace("\u2019", "'")
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def query_terms(q: Optional[str]) -> List[str]:
    """Words of a search query, lower case, accents removed, quotes stripped; at most 8."""
    q = _fold(q or "")[:MAX_QUERY]
    out = []
    for raw in q.split():
        w = raw.strip("\"'“”‘’.,;:!?()")
        if w:
            out.append(w)
    return out[:8]


def scenario_text(s: Dict[str, Any]) -> str:
    parts: List[str] = [s.get("title") or "", s.get("objective") or "", s.get("context") or ""]
    parts += [str(e) for e in s.get("key_expressions") or []]
    parts += [str((v or {}).get("headword") or "") for v in s.get("vocabulary") or [] if isinstance(v, dict)]
    return _fold(" ".join(parts))


def comparison_text(c: Dict[str, Any]) -> str:
    parts: List[str] = [c.get("title") or "", c.get("summary") or ""]
    parts += [str(h) for h in c.get("headwords") or []]
    return _fold(" ".join(parts))


def matches(text: str, terms: Sequence[str]) -> bool:
    """Every term appears in the text (as a substring, so "borrow" finds "borrowed")."""
    return all(t in text for t in terms)


def filter_rows(rows: Iterable[Dict[str, Any]], *, text: Callable[[Dict[str, Any]], str],
                category_of: Callable[[Dict[str, Any]], Optional[str]], q: Optional[str] = None,
                category: Optional[str] = None, level: Optional[str] = None) -> List[Dict[str, Any]]:
    terms = query_terms(q)
    lv = (level or "").upper() or None
    out = []
    for r in rows:
        if category and category_of(r) != category:
            continue
        if lv and (r.get("level") or "").upper() != lv:
            continue
        if terms and not matches(text(r), terms):
            continue
        out.append(r)
    return out


def clamp_page(offset: Any, limit: Any, default_limit: Optional[int] = None) -> Dict[str, Optional[int]]:
    """Safe offset/limit from query values. limit None means "everything" (older app versions)."""
    try:
        off = max(0, int(offset or 0))
    except (TypeError, ValueError):
        off = 0
    if limit in (None, ""):
        lim = default_limit
    else:
        try:
            lim = min(MAX_LIMIT, max(1, int(limit)))
        except (TypeError, ValueError):
            lim = default_limit
    return {"offset": off, "limit": lim}


def paginate(rows: List[Any], offset: int = 0, limit: Optional[int] = None) -> Dict[str, Any]:
    total = len(rows)
    page = rows[offset:] if limit is None else rows[offset:offset + limit]
    return {"items": page, "total": total, "offset": offset, "limit": limit,
            "has_more": offset + len(page) < total}


def facet(rows: Iterable[Dict[str, Any]], key: Callable[[Dict[str, Any]], Optional[str]]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in rows:
        k = key(r)
        if k:
            out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


def level_facet(rows: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    counts = facet(rows, lambda r: (r.get("level") or "").upper() or None)
    return {lv: counts[lv] for lv in LEVELS if lv in counts}
