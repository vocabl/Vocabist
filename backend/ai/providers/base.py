"""Provider interface. Concrete provider: NvidiaProvider."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..registry import ModelSpec


class BaseProvider:
    name = "base"

    async def chat(
        self,
        spec: ModelSpec,
        messages: List[Dict[str, Any]],
        *,
        temperature: Optional[float] = None,
        max_tokens: int = 1500,
        expect_json: bool = False,
        images: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Return {text:str, usage:dict, raw:dict}. Raise ai.errors.AIError on failure."""
        raise NotImplementedError

    async def embed(
        self, spec: ModelSpec, inputs: List[str], input_type: str = "passage",
    ) -> Dict[str, Any]:
        """Return {vectors:List[List[float]], usage:dict}."""
        raise NotImplementedError

    async def speech(
        self, spec: ModelSpec, text: str, *, voice: Optional[str] = None,
        response_format: str = "wav", language_code: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return {audio: bytes, content_type: str}. Raise ai.errors.AIError on failure."""
        from ..errors import ModelUnavailable
        raise ModelUnavailable(f"provider '{self.name}' does not support speech synthesis")

    async def rerank(
        self, spec: ModelSpec, query: str, passages: List[str],
    ) -> Dict[str, Any]:
        """Return {rankings:[{index,logit}] best first, usage:dict}."""
        from ..errors import UnsupportedOperation
        raise UnsupportedOperation(f"provider '{self.name}' does not support reranking")
