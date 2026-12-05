# DEPRECATED: unused. The model layer now lives in acme_ai/ai_client.py (LiteLLM).
# acme_ai/backends/vertex_backend.py
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from google.oauth2 import service_account
from vertexai import init as vertex_init
from vertexai.generative_models import GenerativeModel
from vertexai.language_models import TextEmbeddingModel


class VertexBackend:
    """Vertex AI backend. One object exposes chat, chat_with_tools, embed."""

    def __init__(self, cfg):
        credentials = None
        if cfg.google_application_credentials:
            credentials_path = Path(cfg.google_application_credentials)
            if not credentials_path.exists():
                raise RuntimeError(
                    f"Configured GOOGLE_APPLICATION_CREDENTIALS file not found: {credentials_path}"
                )
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(credentials_path)
            credentials = service_account.Credentials.from_service_account_file(
                str(credentials_path)
            )

        init_kwargs = {
            "project": cfg.vertex_project_id,
            "location": cfg.vertex_location,
        }
        if credentials is not None:
            init_kwargs["credentials"] = credentials

        vertex_init(**init_kwargs)

        self.chat_model_name = cfg.vertex_default_model
        self.embed_model_name = cfg.vertex_embedding_model

        try:
            self.chat_model = GenerativeModel(self.chat_model_name)
            self.embed_model = TextEmbeddingModel.from_pretrained(self.embed_model_name)
        except Exception as e:
            raise RuntimeError(f"Vertex backend init failed: {e}")

    def chat(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        timeout: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        prompt = "\n".join(f"{m['role']}: {m['content']}" for m in messages)

        try:
            response = self.chat_model.generate_content(prompt)
            return {"text": getattr(response, "text", str(response)), "raw": response}
        except Exception as e:
            print("VERTEX CHAT ERROR:", e)
            return {"text": "", "error": str(e)}

    def chat_with_tools(
        self,
        messages: List[Dict[str, str]],
        tools: List[Dict[str, Any]],
        model: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Tool calling via a strict JSON contract (no Vertex Tool protobufs)."""
        tool_names = [t["function"]["name"] for t in tools if (t.get("function") or {}).get("name")]

        tool_contract = (
            "You MUST respond with valid JSON only. No markdown.\n"
            "Schema:\n"
            "{\n"
            '  "tool_calls": [\n'
            '    {"name": "<tool_name>", "arguments": { ... }}\n'
            "  ],\n"
            '  "text": "<optional natural language response>"\n'
            "}\n"
            'If no tool is needed, return: {"tool_calls": [], "text": "<answer>"}\n'
            f"Allowed tool_names: {tool_names}\n"
        )

        augmented = messages + [{"role": "system", "content": tool_contract}]

        resp = self.chat(messages=augmented, model=model, timeout=timeout)
        if not resp or resp.get("error"):
            return {"text": "", "error": resp.get("error") if resp else "no response"}

        text = (resp.get("text") or "").strip()
        clean = text.strip()
        fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", clean, flags=re.DOTALL | re.IGNORECASE)
        if fenced:
            clean = fenced.group(1).strip()

        try:
            obj = json.loads(clean)
        except Exception:
            return {"text": text, "tool_calls": [], "raw": resp.get("raw")}

        tool_calls = obj.get("tool_calls", [])
        final_text = obj.get("text", "")

        for tc in tool_calls:
            args = tc.get("arguments") or {}
            if "categories" in args and "category" not in args:
                args["category"] = args.pop("categories")
            if "file_types" in args and "file_type" not in args:
                args["file_type"] = args.pop("file_types")
            tc["arguments"] = args

        return {"text": final_text, "tool_calls": tool_calls, "raw": resp.get("raw")}

    def embed(
        self,
        texts: List[str],
        model: Optional[str] = None,
        timeout: Optional[int] = None,
        **kwargs,
    ) -> List[List[float]]:
        try:
            embeddings = self.embed_model.get_embeddings(texts)
            return [e.values for e in embeddings]
        except Exception as e:
            print("VERTEX EMBED ERROR:", e)
            raise RuntimeError(f"Vertex embed failed: {e}")


