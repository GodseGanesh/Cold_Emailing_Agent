"""LLM provider: Groq first, with NVIDIA constructed only after Groq fails."""
from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel

from app.core.config import get_settings

log = logging.getLogger(__name__)


class NoLLMConfigured(RuntimeError):
    pass


class _LazyFallbackChain:
    """Invoke the primary once; construct and invoke the fallback only on failure."""

    def __init__(self, primary: Any, fallback_builder):
        self.primary = primary
        self.fallback_builder = fallback_builder

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        primary_error: Exception | None = None
        try:
            result = self.primary.invoke(input, config=config, **kwargs)
            log.info("LLM provider groq succeeded")
            return result
        except Exception as exc:
            primary_error = exc
            log.warning(
                "LLM provider groq failed; attempting NVIDIA fallback (%s): %s",
                type(primary_error).__name__, primary_error,
                exc_info=True,
            )

        fallback = self.fallback_builder()
        if fallback is None:
            assert primary_error is not None
            raise primary_error
        result = fallback.invoke(input, config=config, **kwargs)
        log.info("LLM provider nvidia fallback succeeded")
        return result


def _build_groq():
    s = get_settings()
    if not s.groq_api_key:
        return None
    from langchain_groq import ChatGroq

    return ChatGroq(
        model=s.groq_model,
        api_key=s.groq_api_key,
        temperature=s.llm_temperature,
        timeout=s.llm_timeout_seconds,
        max_retries=1,
    )


def _build_nvidia():
    s = get_settings()
    if not s.nvidia_api_key:
        return None
    from langchain_nvidia_ai_endpoints import ChatNVIDIA

    return ChatNVIDIA(
        model=s.nvidia_model,
        api_key=s.nvidia_api_key,
        temperature=s.llm_temperature,
        timeout=s.llm_timeout_seconds,
    )


def structured_chain(schema: type[BaseModel]) -> Any:
    """Return an invoke-only chain, lazily creating NVIDIA after a Groq failure."""
    try:
        groq = _build_groq()
    except Exception:
        log.exception("Could not initialise LLM provider groq")
        groq = None

    if groq is not None:
        log.info("LLM primary provider: groq (NVIDIA fallback is lazy)")

        def build_fallback():
            try:
                model = _build_nvidia()
                return model.with_structured_output(schema) if model is not None else None
            except Exception:
                log.exception("Could not initialise NVIDIA fallback provider")
                raise

        return _LazyFallbackChain(groq.with_structured_output(schema), build_fallback)

    # If Groq is not configured or cannot initialise, NVIDIA is the only available provider.
    try:
        nvidia = _build_nvidia()
        if nvidia is not None:
            log.info("LLM primary provider: nvidia (Groq unavailable)")
            return nvidia.with_structured_output(schema)
    except Exception:
        log.exception("Could not initialise LLM provider nvidia")

    raise NoLLMConfigured("Set GROQ_API_KEY and/or NVIDIA_API_KEY in .env")


def configured_providers() -> list[str]:
    s = get_settings()
    return [n for n, k in (("groq", s.groq_api_key), ("nvidia", s.nvidia_api_key)) if k]
