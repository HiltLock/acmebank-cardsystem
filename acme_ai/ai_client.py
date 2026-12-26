# acme_ai/ai_client.py
"""
Unified AI client backed by LiteLLM.

LiteLLM gives one OpenAI-compatible interface over OpenAI, Gemini, Vertex,
Claude, and Ollama. This module picks a LiteLLM-style model string, then routes
chat, tool-calling, and embeddings through `litellm.completion` and
`litellm.embedding`. Local fallback runs through Ollama.

Model selection (first match wins):

  1. ACME_AI_MODEL        explicit LiteLLM model, e.g. "openai/gpt-4.1-mini"
  2. ACME_AI_FORCE_LOCAL  -> LOCAL_MODEL (default ollama/qwen2.5:3b)
  3. ACME_AI_PROVIDER with credentials
  4. any provider with credentials
  5. LOCAL_MODEL (Ollama)
"""
import json
import os
import time
from typing import Any, Dict, List, Optional

from acme_ai.config import get_config

# Load .env into os.environ so the os.getenv calls below see it.
get_config()

_local_fallback_logged = False


def _force_local() -> bool:
    return os.getenv("ACME_AI_FORCE_LOCAL", "").lower() in ("1", "true", "yes", "on")


def _with_prefix(model: str, prefix: str) -> str:
    if not model:
        return model
    return model if "/" in model else f"{prefix}/{model}"


def _local_model() -> str:
    return _with_prefix(os.getenv("LOCAL_MODEL", "qwen2.5:3b"), "ollama")


def _has_openai_creds() -> bool:
    return bool(os.getenv("OPENAI_API_KEY"))


def _has_gemini_creds() -> bool:
    return bool(os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY"))


def _has_vertex_creds() -> bool:
    return bool(os.getenv("VERTEX_PROJECT_ID"))


def resolve_model() -> str:
    """Return the LiteLLM-style model string for the active provider."""
    explicit = os.getenv("ACME_AI_MODEL")
    if explicit:
        return explicit

    provider = (os.getenv("ACME_AI_PROVIDER", "") or "").lower()

    if _force_local() or provider in ("ollama", "local"):
        return _local_model()

    if provider == "openai" and _has_openai_creds():
        return _with_prefix(os.getenv("OPENAI_MODEL", "gpt-4.1-mini"), "openai")
    if provider == "gemini" and _has_gemini_creds():
        return _with_prefix(os.getenv("GEMINI_MODEL", "gemini-3.5-flash"), "gemini")
    if provider == "vertex" and _has_vertex_creds():
        return _with_prefix(os.getenv("VERTEX_MODEL", "gemini-3.5-flash"), "vertex_ai")

    if _has_openai_creds():
        return _with_prefix(os.getenv("OPENAI_MODEL", "gpt-4.1-mini"), "openai")
    if _has_gemini_creds():
        return _with_prefix(os.getenv("GEMINI_MODEL", "gemini-3.5-flash"), "gemini")
    if _has_vertex_creds():
        return _with_prefix(os.getenv("VERTEX_MODEL", "gemini-3.5-flash"), "vertex_ai")

    return _local_model()


def effective_provider() -> str:
    """Canonical provider name for the active model (used by RAG/vision)."""
    model = resolve_model()
    if _force_local() or model.startswith("ollama/"):
        return "local"
    if model.startswith("openai/"):
        return "openai"
    if model.startswith("gemini/"):
        return "gemini"
    if model.startswith("vertex_ai/"):
        return "vertex"
    if model.startswith("anthropic/"):
        return "anthropic"
    return "other"


def _ensure_litellm_env() -> None:
    # LiteLLM uses VERTEXAI_* names for Vertex; our .env uses VERTEX_*.
    if os.getenv("VERTEX_PROJECT_ID") and not os.getenv("VERTEXAI_PROJECT"):
        os.environ["VERTEXAI_PROJECT"] = os.getenv("VERTEX_PROJECT_ID")
    if os.getenv("VERTEX_LOCATION") and not os.getenv("VERTEXAI_LOCATION"):
        os.environ["VERTEXAI_LOCATION"] = os.getenv("VERTEX_LOCATION")


def _log_local_fallback() -> None:
    global _local_fallback_logged
    if _local_fallback_logged or effective_provider() != "local":
        return
    _local_fallback_logged = True
    print(
        f"[AcmeBankCard] No LLM API credentials detected. Using local model "
        f"'{resolve_model()}' via Ollama. Set ACME_AI_MODEL (or provider keys) "
        "to use a cloud LLM."
    )


def _normalize_tool_calls(message) -> List[Dict[str, Any]]:
    tool_calls = []
    for tc in getattr(message, "tool_calls", None) or []:
        args = tc.function.arguments
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {}
        tool_calls.append({"name": tc.function.name, "arguments": args})
    return tool_calls


def _completion(
    messages: List[Dict[str, str]],
    tools: Optional[List[Dict[str, Any]]],
    model: Optional[str],
    timeout: Optional[int],
    max_tokens: Optional[int] = None,
) -> Dict[str, Any]:
    _log_local_fallback()
    _ensure_litellm_env()

    try:
        import litellm
    except Exception as e:
        return {"error": f"litellm not installed: {e}"}

    effective_timeout = timeout or int(os.getenv("ACME_AI_TIMEOUT", "45"))

    kwargs: Dict[str, Any] = {
        "model": model or resolve_model(),
        "messages": messages,
        "timeout": effective_timeout,
    }
    if tools:
        kwargs["tools"] = tools
    if max_tokens:
        kwargs["max_tokens"] = max_tokens

    last_err: Optional[Exception] = None
    for attempt in range(3):
        try:
            resp = litellm.completion(**kwargs)
            break
        except Exception as e:
            last_err = e
            msg = str(e)
            transient = any(
                tok in msg
                for tok in ("503", "ServiceUnavailable", "high demand", "Read timed out", "Timeout")
            )
            if not transient or attempt == 2:
                return {"error": msg}
            time.sleep(1.5 * (attempt + 1))
    else:
        return {"error": str(last_err)}

    msg = resp.choices[0].message
    return {
        "text": msg.content or "",
        "tool_calls": _normalize_tool_calls(msg),
        "usage": _normalize_usage(resp, messages, msg.content or ""),
        "raw": resp,
    }


def _normalize_usage(resp, messages, text: str) -> Dict[str, int]:
    """Token usage from the provider, with a rough estimate as fallback."""
    usage = getattr(resp, "usage", None)
    prompt_tokens = getattr(usage, "prompt_tokens", None) if usage else None
    completion_tokens = getattr(usage, "completion_tokens", None) if usage else None

    if prompt_tokens is None:
        prompt_tokens = sum(len(str(m.get("content") or "")) for m in messages) // 4
    if completion_tokens is None:
        completion_tokens = len(text or "") // 4

    prompt_tokens = int(prompt_tokens or 0)
    completion_tokens = int(completion_tokens or 0)
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
    }


def ai_chat(
    messages: List[Dict[str, str]],
    model: Optional[str] = None,
    timeout: Optional[int] = None,
    max_tokens: Optional[int] = None,
) -> Dict[str, Any]:
    """Chat without tools. Returns {"text", "usage", "raw"} or {"error"}."""
    return _completion(
        messages=messages, tools=None, model=model, timeout=timeout, max_tokens=max_tokens
    )


def ai_chat_with_tools(
    messages: List[Dict[str, str]],
    tools: List[Dict[str, Any]],
    model: Optional[str] = None,
    timeout: Optional[int] = None,
    max_tokens: Optional[int] = None,
) -> Dict[str, Any]:
    """Chat with tool calling. Tool calls are normalized to
    {"name": "...", "arguments": {...}}."""
    return _completion(
        messages=messages, tools=tools, model=model, timeout=timeout, max_tokens=max_tokens
    )


def ai_embed(
    texts: List[str],
    model: Optional[str] = None,
    timeout: Optional[int] = None,
) -> List[List[float]]:
    """Embeddings via LiteLLM. Raises on failure."""
    _ensure_litellm_env()

    try:
        import litellm
    except Exception as e:
        raise RuntimeError(f"litellm not installed: {e}")

    model = model or os.getenv("EMBED_MODEL")
    if not model:
        p = effective_provider()
        if p == "openai":
            model = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
        elif p == "gemini":
            model = "gemini/text-embedding-004"
        elif p == "vertex":
            model = os.getenv("VERTEX_EMBEDDING_MODEL", "vertex_ai/text-embedding-004")
        else:
            raise RuntimeError("No cloud embedding model configured for local mode")

    resp = litellm.embedding(model=model, input=texts)

    out = []
    for item in resp.data:
        vec = getattr(item, "embedding", None)
        if vec is None and isinstance(item, dict):
            vec = item.get("embedding")
        out.append(vec)
    return out
