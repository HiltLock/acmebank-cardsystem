# acme_ai/config.py
import os
from pathlib import Path
from dotenv import load_dotenv
from typing import Optional
from pydantic_settings import BaseSettings
from pydantic import Field
from pydantic import ConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"
load_dotenv(ENV_PATH, override=False)

_cached_cfg = None


class Config(BaseSettings):
    """
    Central configuration loader for all AI backends.
    Allows extra env vars (avoids validation errors).
    """

    # Allow any extra vars found in .env
    model_config = ConfigDict(extra="allow", env_file=".env", env_file_encoding="utf-8")

    # -------------------------
    # Provider selection
    # -------------------------
    provider: str = Field(default_factory=lambda: os.getenv("ACME_AI_PROVIDER", "openai").lower())

    # -------------------------
    # OpenAI
    # -------------------------
    openai_api_key: Optional[str] = Field(default_factory=lambda: os.getenv("OPENAI_API_KEY"))
    openai_default_model: str = Field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4.1-mini"))
    openai_embedding_model: str = Field("text-embedding-3-small", validation_alias="OPENAI_EMBEDDING_MODEL")

    # -------------------------
    # Gemini (public API)
    # -------------------------
    google_api_key: Optional[str] = Field(default_factory=lambda: os.getenv("GOOGLE_API_KEY"))
    gemini_default_model: str = Field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.5-flash"))

    # -------------------------
    # Vertex AI
    # -------------------------
    vertex_project_id: Optional[str] = Field(default_factory=lambda: os.getenv("VERTEX_PROJECT_ID"))
    vertex_location: str = Field(default_factory=lambda: os.getenv("VERTEX_LOCATION", "global"))
    vertex_default_model: str = Field(default_factory=lambda: os.getenv("VERTEX_MODEL", "models/gemini-3.5-flash")
    ) 
    vertex_embedding_model: str = Field(
        default_factory=lambda: os.getenv("VERTEX_EMBEDDING_MODEL", "models/text-embedding-004")
    )
   
    google_application_credentials: Optional[str] = Field(
        default_factory=lambda: os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    )

    # -------------------------
    # Local model (no API key needed)
    # -------------------------
    # Used as the automatic fallback when no LLM provider credentials are present,
    # or when ACME_AI_PROVIDER=local / ACME_AI_FORCE_LOCAL is set explicitly.
    # Pick a small instruct model that runs on a Windows laptop CPU.
    local_default_model: str = Field(
        default_factory=lambda: os.getenv("LOCAL_MODEL", "Qwen/Qwen2.5-1.5B-Instruct")
    )
    local_device: str = Field(
        default_factory=lambda: os.getenv("LOCAL_DEVICE", "cpu")
    )
    local_max_new_tokens: int = Field(
        default_factory=lambda: int(os.getenv("LOCAL_MAX_NEW_TOKENS", "512"))
    )

    # -------------------------
    # Timeout
    # -------------------------
    default_timeout: int = Field(
        default_factory=lambda: int(os.getenv("ACME_AI_TIMEOUT", os.getenv("TIMEOUT", "30")))
    )

    def model_post_init(self, __context):
        if self.google_application_credentials:
            credentials_path = Path(self.google_application_credentials)
            if not credentials_path.is_absolute():
                credentials_path = (BASE_DIR / credentials_path).resolve()
            self.google_application_credentials = str(credentials_path)


def get_config(force_reload: bool = False) -> Config:
    """
    Returns cached config to avoid reloading .env repeatedly.
    """
    global _cached_cfg
    if _cached_cfg is None or force_reload:
        _cached_cfg = Config()
    return _cached_cfg
