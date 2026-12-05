# DEPRECATED: unused. The model layer now lives in acme_ai/ai_client.py (LiteLLM).
# acme_ai/backends/openai_backend.py
import json
import os
from typing import Any, Dict, List, Optional


class OpenAIBackend:
    """OpenAI backend. One object exposes chat, chat_with_tools, and embed."""

    def __init__(self, cfg):
        api_key = cfg.openai_api_key or os.environ.get("OPENAI_API_KEY")
        if not api_key:
            print("WARNING: OPENAI_API_KEY not set (OpenAI backend will fail)")

        self.client = None
        if api_key:
            try:
                from openai import OpenAI

                self.client = OpenAI(api_key=api_key)
            except Exception as e:
                raise RuntimeError(
                    "OpenAI Python client missing. Install: pip install openai "
                    f"(detail: {e})"
                )

        self.default_model = cfg.openai_default_model
        self.embedding_model = cfg.openai_embedding_model
        self.default_timeout = cfg.default_timeout

    def chat(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        timeout: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        if not self.client:
            return {"text": "", "error": "OpenAI client not configured"}

        model = model or self.default_model
        timeout = timeout or self.default_timeout

        try:
            resp = self.client.chat.completions.create(
                model=model,
                messages=messages,
                timeout=timeout,
                **kwargs,
            )

            text = ""
            if resp.choices:
                msg = resp.choices[0].message
                content = getattr(msg, "content", None)
                if isinstance(content, str):
                    text = content
                elif isinstance(content, list):
                    try:
                        text = "".join(
                            part.get("text", "") if isinstance(part, dict) else str(part)
                            for part in content
                        )
                    except Exception:
                        text = str(content)
                else:
                    text = str(content or "")
            else:
                text = str(resp)

            return {"text": text, "raw": resp}
        except Exception as e:
            print("OpenAI BACKEND ERROR:", repr(e))
            return {"text": "", "error": str(e)}

    def chat_with_tools(
        self,
        messages: List[Dict[str, str]],
        tools: List[Dict[str, Any]],
        model: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not self.client:
            return {"text": "", "error": "OpenAI client not configured"}

        resp = self.client.chat.completions.create(
            model=model or self.default_model,
            messages=messages,
            tools=tools,
            tool_choice="auto",
            timeout=timeout or self.default_timeout,
        )

        msg = resp.choices[0].message
        tool_calls = []
        for tc in getattr(msg, "tool_calls", None) or []:
            args = tc.function.arguments
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    pass
            tool_calls.append({"name": tc.function.name, "arguments": args})

        return {"text": msg.content or "", "tool_calls": tool_calls, "raw": resp}

    def embed(
        self,
        texts: List[str],
        model: Optional[str] = None,
        timeout: Optional[int] = None,
        **kwargs,
    ) -> List[List[float]]:
        if not self.client:
            raise RuntimeError("OpenAI client not configured")

        model = model or self.embedding_model
        timeout = timeout or self.default_timeout

        resp = self.client.embeddings.create(model=model, input=texts, timeout=timeout)
        return [item.embedding for item in resp.data]

