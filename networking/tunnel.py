"""
Optional ngrok tunnel for local testing.

Set NGROK_AUTHTOKEN (or NGROK_AUTH_TOKEN) and the app will open a public HTTPS
tunnel to the local server on startup, so the system behaves like a real
web-hosted deployment while testing.

On AWS (or any hosted environment) this is unnecessary: the platform already
gives you a public URL. Leave the token unset and no tunnel is started.
"""
import logging
import os
import threading
from typing import Optional

logger = logging.getLogger(__name__)

_tunnel = None
_public_url = None
_started = False


def _enabled() -> bool:
    return os.getenv("NGROK_ENABLED", "").lower() not in ("0", "false", "no", "off")


def _token() -> Optional[str]:
    return os.getenv("NGROK_AUTHTOKEN") or os.getenv("NGROK_AUTH_TOKEN")


def public_url() -> Optional[str]:
    return _public_url


def start_tunnel(port: Optional[int] = None) -> Optional[str]:
    """Open an ngrok tunnel. Safe to call multiple times (idempotent)."""
    global _tunnel, _public_url, _started

    if _started:
        return _public_url
    _started = True

    token = _token()
    if not token:
        return None
    if not _enabled():
        logger.info("ngrok disabled via NGROK_ENABLED; skipping tunnel.")
        return None

    try:
        from pyngrok import ngrok
    except Exception as e:
        logger.warning(
            "pyngrok is not installed; run: pip install pyngrok (%s)", e
        )
        return None

    try:
        port = port or int(os.getenv("PORT", "8000"))
        ngrok.set_auth_token(token)
        tunnel = ngrok.connect(port, bind_tls=True)
        _tunnel = tunnel
        _public_url = tunnel.public_url

        banner = (
            "\n"
            "============================================================\n"
            f"  AcmeBankCard public URL: {_public_url}\n"
            f"  (tunnel -> http://localhost:{port})\n"
            "============================================================\n"
        )
        print(banner)
        logger.info(banner)
        return _public_url
    except Exception as e:
        logger.warning("Failed to start ngrok tunnel: %s", e)
        return None


def start_tunnel_in_background(port: Optional[int] = None) -> None:
    """Start the tunnel without blocking server startup."""
    threading.Thread(target=start_tunnel, args=(port,), daemon=True).start()
