"""
JWT issuing and validation with expiry and revocation-friendly claims.

Every token now carries:

    sub   username
    role  role at issue time
    iat   issued-at
    exp   expiry (required on decode)
    jti   unique token id (useful for audit / future denylist)

The secret is read from JWT_SECRET. When ACME_ENV is prod/production/aws the
app refuses to start without it, so a deployment can never fall back to the
public "dev-secret" default used for local development.
"""
import os
import time
import uuid
from typing import Any, Dict, Optional

from jose import JWTError, jwt

JWT_ALGORITHM = "HS256"
DEFAULT_TTL_MINUTES = 60

_PLACEHOLDER_SECRETS = {"dev-secret", "changeme", "secret", ""}


class TokenConfigError(RuntimeError):
    pass


def _is_prod() -> bool:
    return (os.getenv("ACME_ENV", "local") or "").strip().lower() in (
        "prod",
        "production",
        "aws",
        "deployed",
    )


def jwt_secret() -> str:
    """Return the signing secret, refusing insecure defaults in prod."""
    secret = os.getenv("JWT_SECRET")
    if secret and secret not in _PLACEHOLDER_SECRETS:
        return secret

    if _is_prod():
        raise TokenConfigError(
            "JWT_SECRET must be set to a strong random value when ACME_ENV=prod."
        )
    return secret or "dev-secret"


def token_ttl_minutes() -> int:
    raw = os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", str(DEFAULT_TTL_MINUTES))
    try:
        ttl = int(raw)
    except (TypeError, ValueError):
        ttl = DEFAULT_TTL_MINUTES
    return max(1, min(ttl, 24 * 60))


def create_access_token(
    username: str,
    role: str,
    ttl_minutes: Optional[int] = None,
) -> Dict[str, Any]:
    """Mint a signed token. Returns the payload plus the encoded string."""
    ttl = ttl_minutes or token_ttl_minutes()
    now = int(time.time())
    payload = {
        "sub": username,
        "role": role,
        "iat": now,
        "exp": now + ttl * 60,
        "jti": uuid.uuid4().hex,
    }
    return {
        "access_token": jwt.encode(payload, jwt_secret(), algorithm=JWT_ALGORITHM),
        "token_type": "bearer",
        "expires_in": ttl * 60,
        "expires_at": payload["exp"],
        "role": role,
    }


def decode_token(token: str) -> Dict[str, Any]:
    """Decode and validate a token. Raises JWTError on any problem."""
    return jwt.decode(
        token,
        jwt_secret(),
        algorithms=[JWT_ALGORITHM],
        options={"require_exp": True, "require_sub": True, "verify_exp": True},
    )


def decode_optional(token: Optional[str]) -> Optional[Dict[str, Any]]:
    """Best-effort decode for middleware. Returns None when invalid."""
    if not token:
        return None
    try:
        return decode_token(token)
    except (JWTError, TokenConfigError, Exception):
        return None


def bearer_from_header(header_value: Optional[str]) -> Optional[str]:
    if not header_value:
        return None
    value = header_value.strip()
    if value.lower().startswith("bearer "):
        return value[7:].strip()
    return value or None
