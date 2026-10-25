"""Model factory.

create_react_agent needs a chat model that still exposes bind_tools, so we must NOT wrap the
model in Runnable combinators (.with_retry / .with_fallbacks both hide bind_tools). Transient
retries are configured on the model itself via max_retries.

Request shaping mirrors ScopeWeaver (which keeps a thinking model like DeepSeek-Flash cheap):
  - max_tokens caps each reply's output (ScopeWeaver default 8192) — the main token-bloat lever;
  - reasoning_effort (optional) controls how much a thinking model reasons.

DeepSeek (OpenAI-compatible):
    DREAM_MODEL=openai:deepseek-flash
    DREAM_LLM_BASE_URL=https://api.deepseek.com
    DREAM_LLM_API_KEY=sk-...
"""
from __future__ import annotations

from langchain.chat_models import init_chat_model

from .config import CONFIG

_model = None


def get_model():
    global _model
    if _model is None:
        kw: dict = {"max_retries": CONFIG.model_retries}
        if CONFIG.llm_base_url:
            kw["base_url"] = CONFIG.llm_base_url
        if CONFIG.llm_api_key:
            kw["api_key"] = CONFIG.llm_api_key
        if CONFIG.max_output_tokens > 0:
            kw["max_tokens"] = CONFIG.max_output_tokens
        if CONFIG.reasoning_effort:
            # raw passthrough in the request body (works for DeepSeek/OpenAI-compatible)
            kw["model_kwargs"] = {"reasoning_effort": CONFIG.reasoning_effort}
        _model = init_chat_model(CONFIG.model, **kw)
    return _model
