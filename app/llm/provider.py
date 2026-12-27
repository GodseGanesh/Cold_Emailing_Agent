"""LLM provider: Groq (primary) with NVIDIA fallback, both via LangChain.

`structured_chain(schema)` returns a Runnable that yields a `schema` instance.
Structured output is applied to EACH provider before adding fallbacks
(RunnableWithFallbacks itself has no with_structured_output).
"""
from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel

from app.core.config import get_settings

log = logging.getLogger(__name__)


class NoLLMConfigured(RuntimeError):
    pass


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
    """Groq -> NVIDIA fallback chain returning `schema`."""
    chains = []
    for name, builder in (("groq", _build_groq), ("nvidia", _build_nvidia)):
        try:
            model = builder()
        except Exception:  # bad key format, missing package, network on init...
            log.exception("Could not initialise LLM provider %s", name)
            continue
        if model is not None:
            chains.append((name, model.with_structured_output(schema)))

    if not chains:
        raise NoLLMConfigured("Set GROQ_API_KEY and/or NVIDIA_API_KEY in .env")

    log.info("LLM chain: %s", " -> ".join(n for n, _ in chains))
    primary = chains[0][1]
    fallbacks = [c for _, c in chains[1:]]
    return primary.with_fallbacks(fallbacks) if fallbacks else primary


def configured_providers() -> list[str]:
    s = get_settings()
    return [n for n, k in (("groq", s.groq_api_key), ("nvidia", s.nvidia_api_key)) if k]
