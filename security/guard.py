"""
ASGI middleware that enforces cost controls before any route runs.

Pure ASGI (not BaseHTTPMiddleware) so streaming endpoints such as the MCP SSE
route are not buffered.

Checks, in order:
  1. Chat kill switch.
  2. Request body size (uploads vs JSON).
  3. Per-user and per-IP burst rate.
  4. Daily request quotas and the global token/request breaker.
  5. Security headers on every response.
"""
import json
import logging
from typing import Optional

from security.limits import LIMITS, check_and_record, trust_proxy_headers
from security.tokens import bearer_from_header, decode_optional

logger = logging.getLogger(__name__)

OPEN_PATHS = {
    "/",
    "/health",
    "/demo",
    "/favicon.ico",
    "/openapi.json",
    "/docs",
    "/redoc",
    "/docs/oauth2-redirect",
    "/auth/login",
    "/auth/key",
}

OPEN_PREFIXES = ("/static/",)

UPLOAD_PATHS = ("/upload", "/vision", "/voice/")


def _client_ip(scope) -> str:
    if trust_proxy_headers():
        headers = dict(scope.get("headers") or [])
        forwarded = headers.get(b"x-forwarded-for")
        if forwarded:
            try:
                first = forwarded.decode("latin-1").split(",")[0].strip()
                if first:
                    return first
            except Exception:
                pass
    client = scope.get("client")
    return client[0] if client else "unknown"


def _header(scope, name: bytes) -> Optional[str]:
    for key, value in scope.get("headers") or []:
        if key.lower() == name:
            return value.decode("latin-1")
    return None


def _is_open(path: str) -> bool:
    return path in OPEN_PATHS or path.startswith(OPEN_PREFIXES)


async def _reject(send, status: int, payload: dict, extra_headers=None) -> None:
    body = json.dumps(payload).encode("utf-8")
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
        (b"cache-control", b"no-store"),
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"no-referrer"),
    ]
    for key, value in (extra_headers or {}).items():
        headers.append((key.encode(), str(value).encode()))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def _with_security_headers(message):
    if message.get("type") != "http.response.start":
        return message
    headers = list(message.get("headers") or [])
    headers.extend(
        [
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"no-referrer"),
            (b"cache-control", b"no-store"),
        ]
    )
    return {**message, "headers": headers}


class CostGuardMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            await send(_with_security_headers(message))

        path = scope.get("path", "")
        method = scope.get("method", "GET")

        if method == "OPTIONS" or _is_open(path):
            await self.app(scope, receive, send_with_headers)
            return

        # 1. Size guard, based on declared Content-Length.
        declared = _header(scope, b"content-length")
        if declared:
            try:
                size = int(declared)
            except ValueError:
                size = 0
            is_upload = any(path.startswith(prefix) for prefix in UPLOAD_PATHS)
            max_bytes = (
                LIMITS.max_upload_mb * 1024 * 1024
                if is_upload
                else LIMITS.max_json_kb * 1024
            )
            if size > max_bytes:
                await _reject(
                    send,
                    413,
                    {
                        "detail": "Request body too large.",
                        "limit_bytes": max_bytes,
                    },
                )
                return

        # 2. Kill switch for the expensive chat surface.
        if not LIMITS.chat_enabled and path.startswith("/chat"):
            await _reject(send, 503, {"detail": "Chat is temporarily disabled."})
            return

        # 3. Rate and budget checks.
        auth = _header(scope, b"authorization")
        claims = decode_optional(bearer_from_header(auth))
        subject = claims.get("sub") if claims else None
        ip = _client_ip(scope)

        allowed, reason, retry_after = check_and_record(subject, ip, path)
        if not allowed:
            await _reject(
                send,
                429,
                {"detail": reason, "retry_after": retry_after},
                extra_headers={"retry-after": retry_after},
            )
            return

        await self.app(scope, receive, send_with_headers)
