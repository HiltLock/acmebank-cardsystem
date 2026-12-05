import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from api.chat_api import router as chat_router
from api.auth_api import router as auth_router
from api.mcp_api import router as mcp_router
from api.mcp_server import router as mcp_server_router
from api.upload_api import router as upload_router
from api.voice_api import router as voice_router
from security.guard import CostGuardMiddleware

app = FastAPI(title="AcmeBank Card Support AI")

# CORS: lock this down on a deployment by setting
# CORS_ALLOW_ORIGINS=https://your-frontend.example
_origins = [
    origin.strip()
    for origin in (os.getenv("CORS_ALLOW_ORIGINS", "*") or "*").split(",")
    if origin.strip()
]

# Guard is added first so CORS wraps it (preflight never hits the limiter).
app.add_middleware(CostGuardMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["*"],
)

app.include_router(auth_router)
app.include_router(chat_router)
app.include_router(mcp_router)
app.include_router(mcp_server_router)
app.include_router(upload_router)
app.include_router(voice_router)

STATIC_DIR = Path(__file__).parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.on_event("startup")
def _startup():
    # Fail fast if a deployment is missing a real signing secret.
    from security.tokens import jwt_secret

    jwt_secret()

    # Create any tables that were added after the initial data generation
    # (for example uploaded_files, access_keys, usage_daily).
    from models import Base, engine

    Base.metadata.create_all(bind=engine)

    # Optionally expose the local server through ngrok (local testing only).
    from networking.tunnel import start_tunnel_in_background

    start_tunnel_in_background()


def _ollama_status() -> str:
    """Whether a local Ollama server is reachable (used when provider == local)."""
    base = (os.getenv("OLLAMA_API_BASE", "http://localhost:11434") or "").rstrip("/")
    try:
        import requests

        resp = requests.get(f"{base}/api/tags", timeout=2)
        if resp.status_code == 200:
            return "reachable"
        return f"unreachable (HTTP {resp.status_code})"
    except Exception as e:
        return f"unreachable ({type(e).__name__})"


@app.get("/health")
def health():
    from acme_ai.ai_client import effective_provider, resolve_model
    from security.limits import LIMITS

    provider = effective_provider()
    payload = {
        "status": "ok",
        "service": "AcmeBank Card Support AI",
        "provider": provider,
        "chat_enabled": LIMITS.chat_enabled,
        "guard_enabled": LIMITS.enabled,
    }

    # In local mode, surface the configured model and whether Ollama is actually
    # reachable, so an "offline" failure is visible at a glance.
    if provider == "local":
        payload["local_model"] = resolve_model()
        payload["ollama"] = _ollama_status()

    return payload


@app.get("/demo")
def demo_page():
    """Public tester page. Requires an access key to start a conversation."""
    page = STATIC_DIR / "demo.html"
    if not page.exists():
        return {"detail": "Demo page not installed", "login": "/auth/key"}
    return FileResponse(page, media_type="text/html")


@app.get("/")
def root():
    """Basic service info. Includes the ngrok public URL when a tunnel is up."""
    from networking.tunnel import public_url

    return {
        "service": "AcmeBank Card Support AI",
        "public_url": public_url(),
        "demo": "/demo",
        "docs": "/docs",
    }

