"""Translation task — dedicated capability via the gateway (Riva primary)."""
from __future__ import annotations

from typing import Any, Dict, Optional

from ..gateway import gateway


async def translate(
    text: str, *, source_language: str = "auto", target_language: str,
    prefer_model: Optional[str] = None, admin_id: Optional[str] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Consistent output schema for admin and student translation endpoints."""
    res = await gateway.run_translation(
        text, source_language=source_language, target_language=target_language,
        prefer_model=prefer_model, admin_id=admin_id, user_id=user_id,
    )
    meta = res.data or {}
    return {
        "source_language": meta.get("source_language"),
        "detected_source_language": meta.get("detected_source_language"),
        "target_language": meta.get("target_language", target_language),
        "input": text,
        "translation": (res.text or "").strip(),
        "model_key": res.model_key,
        "provider": res.provider,
        "fallback_used": res.fallback_used,
        "cached": bool(meta.get("cached")),
    }
