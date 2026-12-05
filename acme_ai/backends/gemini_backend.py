# DEPRECATED: unused. The model layer now lives in acme_ai/ai_client.py (LiteLLM).
# acme_ai/backends/gemini_backend.py
import os
from typing import Any, Dict, List, Optional

try:
    import google.generativeai as genai

    GENAI_AVAILABLE = True
except Exception:
    GENAI_AVAILABLE = False


def _to_gemini_contents(messages: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """Convert OpenAI-style messages to Gemini contents."""
    contents = []
    for m in messages:
        role = m.get("role", "user")
        if role == "system":
            contents.append(
                {"role": "user", "parts": [{"text": f"[SYSTEM]\n{m.get('content', '')}"}]}
            )
        else:
            contents.append(
                {
                    "role": "model" if role == "assistant" else "user",
                    "parts": [{"text": m.get("content", "")}],
                }
            )
    return contents


def _to_gemini_tools(tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Convert OpenAI function schemas to Gemini function declarations."""
    declarations = []
    for t in tools:
        fn = t.get("function") or {}
        if not fn.get("name"):
            continue
        declarations.append(
            {
                "name": fn.get("name"),
                "description": fn.get("description", ""),
                "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
            }
        )
    return [{"function_declarations": declarations}] if declarations else []


class GeminiBackend:
    """Gemini (public API) backend. One object exposes chat, chat_with_tools, embed."""

    def __init__(self, cfg):
        if not GENAI_AVAILABLE:
            print("No supported Google GenAI SDK found. Install: pip install google-generativeai")
            self.client_ready = False
            return

        api_key = cfg.google_api_key or os.environ.get("GOOGLE_API_KEY")
        if not api_key:
            print("WARNING: GOOGLE_API_KEY not set.")
            self.client_ready = False
            return

        genai.configure(api_key=api_key)
        self.default_model = cfg.gemini_default_model
        self.default_timeout = cfg.default_timeout
        self.client_ready = True

    def chat(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        timeout: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        if not self.client_ready:
            return {"text": "", "error": "Gemini client not configured (no SDK or key)"}

        model_name = model or self.default_model
        timeout = timeout or self.default_timeout

        prompt = "\n".join(
            f"{m.get('role', 'user')}: {m.get('content', '')}" for m in messages
        )

        try:
            llm = genai.GenerativeModel(model_name)
            resp = llm.generate_content(prompt, request_options={"timeout": timeout})
            text = getattr(resp, "text", None) or ""
            return {"text": text, "raw": resp}
        except Exception as e:
            import logging

            logging.error("GEMINI CHAT EXCEPTION: %s", str(e))
            return {"text": "", "error": str(e)}

    def chat_with_tools(
        self,
        messages: List[Dict[str, str]],
        tools: List[Dict[str, Any]],
        model: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not self.client_ready:
            return {"text": "", "error": "Gemini client not configured (no SDK or key)"}

        gm = genai.GenerativeModel(
            model_name=model or self.default_model,
            tools=_to_gemini_tools(tools),
        )

        resp = gm.generate_content(_to_gemini_contents(messages))

        tool_calls = []
        try:
            for p in resp.candidates[0].content.parts:
                fc = getattr(p, "function_call", None)
                if fc:
                    args = dict(fc.args) if hasattr(fc, "args") else {}
                    tool_calls.append({"name": fc.name, "arguments": args})
        except Exception:
            pass

        text = ""
        try:
            text = resp.text or ""
        except Exception:
            text = ""

        return {"text": text, "tool_calls": tool_calls, "raw": resp}

    def embed(
        self,
        texts: List[str],
        model: Optional[str] = None,
        timeout: Optional[int] = None,
        **kwargs,
    ) -> List[List[float]]:
        if not self.client_ready:
            raise RuntimeError("Gemini client not configured (no SDK or key)")

        model_name = model or "text-embedding-004"

        resp = genai.embed_content(model=model_name, content=texts)

        if "embeddings" in resp:
            return [item["embedding"] for item in resp["embeddings"]]
        if "embedding" in resp:
            return [resp["embedding"]]

        raise RuntimeError(f"Unexpected embed response shape: {resp}")

