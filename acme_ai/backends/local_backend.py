"""
DEPRECATED: unused. Local LLM inference now runs through Ollama via LiteLLM
(see acme_ai/ai_client.py). Kept for reference only.

Local model backend (no API key required).

Runs a small instruct LLM locally on CPU (or GPU if available) so the whole
AcmeBankCard system can operate without any external AI provider. This is the
automatic fallback when no LLM credentials are configured.

The backend speaks the same normalized interface as the cloud backends:

    chat_with_tools(messages, tools, model=None, timeout=None)
        -> {"text": "...", "tool_calls": [{"name": ..., "arguments": {...}}]}

Tool calling is done by prompting the model to return a JSON contract, then
parsing it. This is intentionally provider-agnostic and mirrors the Vertex
backend approach, so it also works with models that have no native tool-call
API.

Model selection is controlled by these environment variables:

    LOCAL_MODEL           HuggingFace model id or local path
                          (default: Qwen/Qwen2.5-1.5B-Instruct)
    LOCAL_DEVICE          cpu (default) or cuda
    LOCAL_MAX_NEW_TOKENS  max generated tokens (default 512)
"""
import json
import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Process-wide cache so the model is loaded exactly once.
_MODEL_STATE = None
_LOAD_ERROR = None


class LocalBackend:
    def __init__(self, cfg):
        self.cfg = cfg
        self.model = None
        self.tokenizer = None
        self.model_id = cfg.local_default_model
        self.device = cfg.local_device
        self.max_new_tokens = cfg.local_max_new_tokens

    # ------------------------------------------------------------------
    # Lazy model loading
    # ------------------------------------------------------------------
    def _ensure_loaded(self) -> Optional[str]:
        """Load the model once. Returns an error string on failure, else None."""
        global _MODEL_STATE, _LOAD_ERROR

        if self.model is not None:
            return None
        if _MODEL_STATE is not None:
            self.model, self.tokenizer = _MODEL_STATE
            return None
        if _LOAD_ERROR:
            return _LOAD_ERROR

        try:
            import torch  # noqa: F401
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except Exception as e:
            _LOAD_ERROR = (
                "Local model dependencies are missing. "
                "Install them with: pip install transformers torch "
                f"(detail: {e})"
            )
            return _LOAD_ERROR

        try:
            logger.info(
                "Loading local model '%s' on device '%s' (first request).",
                self.model_id,
                self.device,
            )
            tokenizer = AutoTokenizer.from_pretrained(self.model_id)
            model = AutoModelForCausalLM.from_pretrained(
                self.model_id,
                low_cpu_mem_usage=True,
            )
            model.eval()

            if self.device != "cpu" and torch.cuda.is_available():
                model = model.to(self.device)
            elif self.device != "cpu":
                logger.warning(
                    "LOCAL_DEVICE=%s but CUDA is not available; using CPU.",
                    self.device,
                )
                self.device = "cpu"

            self.model = model
            self.tokenizer = tokenizer
            _MODEL_STATE = (model, tokenizer)
            return None
        except Exception as e:
            _LOAD_ERROR = f"Local model load failed: {e}"
            logger.error(_LOAD_ERROR)
            return _LOAD_ERROR

    # ------------------------------------------------------------------
    # Interface: chat (no tools)
    # ------------------------------------------------------------------
    def chat(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        timeout: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        err = self._ensure_loaded()
        if err:
            return {"text": "", "error": err}

        prompt = self._build_prompt(messages, tools=None)
        text = self._generate(prompt)
        return {"text": text, "raw": None}

    # ------------------------------------------------------------------
    # Interface: chat with tools
    # ------------------------------------------------------------------
    def chat_with_tools(
        self,
        messages: List[Dict[str, str]],
        tools: List[Dict[str, Any]],
        model: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        err = self._ensure_loaded()
        if err:
            return {"text": "", "error": err}

        prompt = self._build_prompt(messages, tools=tools)
        text = self._generate(prompt)
        return self._parse_response(text)

    # ------------------------------------------------------------------
    # Embeddings are not provided by the local backend.
    # ------------------------------------------------------------------
    def embed(self, texts, model=None, timeout=None, **kwargs):
        raise RuntimeError(
            "The local backend does not provide embeddings. "
            "Configure an LLM provider (OpenAI/Gemini/Vertex) for embedding workflows."
        )

    # ------------------------------------------------------------------
    # Prompt construction
    # ------------------------------------------------------------------
    def _build_prompt(self, messages, tools) -> str:
        parts = []

        system_lines = []
        for m in messages:
            if m.get("role") == "system":
                content = (m.get("content") or "").strip()
                if content:
                    system_lines.append(content)
        if system_lines:
            parts.append("\n\n".join(system_lines))

        if tools:
            parts.append(self._tool_contract(tools))

        for m in messages:
            role = m.get("role")
            content = m.get("content") or ""
            if role == "system":
                continue
            if role == "assistant":
                parts.append(f"Assistant: {content.strip()}")
            elif role == "tool":
                name = m.get("name")
                prefix = f"Tool result for {name}:\n" if name else "Tool result:\n"
                parts.append(prefix + str(content).strip())
            else:
                parts.append(f"User: {str(content).strip()}")

        parts.append("Assistant:")
        return "\n\n".join(parts)

    def _tool_contract(self, tools) -> str:
        lines = ["You can call tools. The available tools are:"]
        for t in tools:
            fn = t.get("function") or {}
            name = fn.get("name", "")
            desc = fn.get("description", "")
            params = fn.get("parameters") or {}
            lines.append(f"- {name}: {desc}")
            if params.get("properties"):
                lines.append(f"  Parameters: {json.dumps(params)}")

        lines.append("")
        lines.append("Respond with JSON only. Use exactly this form:")
        lines.append(
            '{"tool_calls": [{"name": "<tool_name>", "arguments": {<parameters>}}], "text": ""}'
        )
        lines.append("")
        lines.append(
            'If no tool is needed, respond with: {"tool_calls": [], "text": "your answer"}'
        )
        lines.append("")
        lines.append(
            "Use only the tools listed above. Put the final answer for the user in \"text\"."
        )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------
    def _generate(self, prompt: str) -> str:
        import torch

        inputs = self.tokenizer(prompt, return_tensors="pt")
        if self.device != "cpu" and torch.cuda.is_available():
            inputs = {k: v.to(self.device) for k, v in inputs.items()}

        with torch.no_grad():
            outputs = self.model.generate(
                **inputs,
                max_new_tokens=self.max_new_tokens,
                do_sample=False,
                pad_token_id=self.tokenizer.eos_token_id,
            )

        input_len = inputs["input_ids"].shape[1]
        generated = outputs[0][input_len:]
        return self.tokenizer.decode(generated, skip_special_tokens=True).strip()

    # ------------------------------------------------------------------
    # Response parsing
    # ------------------------------------------------------------------
    def _parse_response(self, text: str) -> Dict[str, Any]:
        if not text:
            return {"text": "", "tool_calls": []}

        clean = text.strip()
        fenced = re.search(
            r"```(?:json)?\s*(\{.*\})\s*```", clean, flags=re.DOTALL | re.IGNORECASE
        )
        if fenced:
            clean = fenced.group(1).strip()

        obj = None
        try:
            obj = json.loads(clean)
        except Exception:
            match = re.search(r"\{.*\}", clean, flags=re.DOTALL)
            if match:
                try:
                    obj = json.loads(match.group(0))
                except Exception:
                    obj = None

        if not isinstance(obj, dict):
            return {"text": text, "tool_calls": []}

        raw_calls = obj.get("tool_calls", [])
        normalized = []
        for tc in raw_calls or []:
            if not isinstance(tc, dict) or not tc.get("name"):
                continue
            args = tc.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            if not isinstance(args, dict):
                args = {}
            normalized.append({"name": tc.get("name"), "arguments": args})

        return {"text": obj.get("text", ""), "tool_calls": normalized}
