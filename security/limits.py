"""
Cost controls: per-request caps, per-user / per-IP rate limits, daily token
budgets, and a global circuit breaker.

Two stores are used on purpose:

* Minute-window counters live in memory (fast, reset on restart, fine for
  burst protection on a single instance).
* Daily counters live in SQLite (`usage_daily`) so a restart does not reset
  the budget and open the door to another full day of spend.

Every limit is environment-tunable. See README / deploy notes for defaults.
"""
import logging
import os
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

GLOBAL_SUBJECT = "__global__"

_lock = threading.Lock()
_windows = defaultdict(deque)


def trust_proxy_headers() -> bool:
    """Whether an upstream proxy sets X-Forwarded-For for us.

    Default is False: without a trusted proxy injecting XFF, the header is
    attacker-controlled. Trusting it lets a caller spoof their IP and evade the
    per-IP login-attempt and rate limits. Set TRUST_PROXY_HEADERS=1 only when a
    proxy you control overwrites XFF.
    """
    return (os.getenv("TRUST_PROXY_HEADERS", "") or "").strip().lower() in (
        "1", "true", "yes", "on",
    )


def _int_env(name: str, default: int, minimum: int = 1) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, value)


def _bool_env(name: str, default: bool = True) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off", "")


class Limits:
    """Snapshot of the active limits, read from the environment each call."""

    @property
    def enabled(self) -> bool:
        return _bool_env("ACME_GUARD_ENABLED", True)

    @property
    def chat_enabled(self) -> bool:
        return _bool_env("ACME_CHAT_ENABLED", True)

    @property
    def user_per_min(self) -> int:
        return _int_env("GUARD_USER_PER_MIN", 20)

    @property
    def ip_per_min(self) -> int:
        return _int_env("GUARD_IP_PER_MIN", 60)

    @property
    def user_per_day(self) -> int:
        return _int_env("GUARD_USER_PER_DAY", 400)

    @property
    def ip_per_day(self) -> int:
        return _int_env("GUARD_IP_PER_DAY", 1500)

    @property
    def user_tokens_per_day(self) -> int:
        return _int_env("GUARD_USER_TOKENS_PER_DAY", 200_000)

    @property
    def global_tokens_per_day(self) -> int:
        return _int_env("GUARD_GLOBAL_TOKENS_PER_DAY", 1_000_000)

    @property
    def global_requests_per_day(self) -> int:
        return _int_env("GUARD_GLOBAL_REQUESTS_PER_DAY", 5000)

    @property
    def max_prompt_chars(self) -> int:
        return _int_env("GUARD_MAX_PROMPT_CHARS", 4000)

    @property
    def max_history_turns(self) -> int:
        return _int_env("GUARD_MAX_HISTORY_TURNS", 6)

    @property
    def max_output_tokens(self) -> int:
        return _int_env("GUARD_MAX_OUTPUT_TOKENS", 512)

    @property
    def max_upload_mb(self) -> int:
        return _int_env("GUARD_MAX_UPLOAD_MB", 10)

    @property
    def max_json_kb(self) -> int:
        return _int_env("GUARD_MAX_JSON_KB", 64)

    @property
    def max_conversation_id_chars(self) -> int:
        return _int_env("GUARD_MAX_CONVERSATION_ID_CHARS", 128)

    @property
    def ai_timeout_s(self) -> int:
        return _int_env("ACME_AI_TIMEOUT", 45)


LIMITS = Limits()


def today_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def seconds_until_tomorrow() -> int:
    now = datetime.now(timezone.utc)
    tomorrow = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = tomorrow.timestamp() + 86400
    return max(1, int(tomorrow - now.timestamp()))


# --------------------------------------------------------------------------
# Minute windows
# --------------------------------------------------------------------------

def _minute_window_allow(key: str, limit: int, window_s: int = 60) -> Tuple[bool, int]:
    now = time.monotonic()
    with _lock:
        bucket = _windows[key]
        while bucket and now - bucket[0] > window_s:
            bucket.popleft()
        if len(bucket) >= limit:
            retry = max(1, int(window_s - (now - bucket[0])))
            return False, retry
        bucket.append(now)
        return True, 0


def allow_auth_attempt(ip: str, limit: Optional[int] = None) -> Tuple[bool, int]:
    """Separate, tighter window for login attempts (brute-force damping)."""
    return _minute_window_allow(
        f"auth:{ip or 'unknown'}",
        limit or _int_env("GUARD_AUTH_PER_MIN", 10),
    )


# --------------------------------------------------------------------------
# Daily counters (SQLite)
# --------------------------------------------------------------------------

def _db():
    # Imported lazily so tests can set DATABASE_URL before models load.
    from models import SessionLocal

    return SessionLocal()


def _get_or_create(db, day: str, subject: str):
    from models import UsageDaily

    row = (
        db.query(UsageDaily)
        .filter(UsageDaily.day == day, UsageDaily.subject == subject)
        .first()
    )
    if row is None:
        row = UsageDaily(day=day, subject=subject, requests=0, tokens=0)
        db.add(row)
        db.flush()
    return row


def daily_usage(subject: str, day: Optional[str] = None):
    from models import UsageDaily

    day = day or today_key()
    db = _db()
    try:
        row = (
            db.query(UsageDaily)
            .filter(UsageDaily.day == day, UsageDaily.subject == subject)
            .first()
        )
        return {
            "requests": row.requests if row else 0,
            "tokens": row.tokens if row else 0,
        }
    finally:
        db.close()


def check_and_record(
    subject: Optional[str],
    client_ip: Optional[str],
    path: str = "",
    count: int = 1,
) -> Tuple[bool, str, int]:
    """Check every budget before serving a request, then count it.

    Returns (allowed, reason, retry_after_seconds).
    """
    if not LIMITS.enabled:
        return True, "", 0

    day = today_key()
    user_key = subject or ""
    ip_key = f"ip:{client_ip or 'unknown'}"

    # Burst limits first: cheap and no DB write when rejecting.
    if user_key:
        ok, retry = _minute_window_allow(f"u:{user_key}", LIMITS.user_per_min)
        if not ok:
            return False, "Rate limit exceeded. Slow down.", retry
    ok, retry = _minute_window_allow(f"i:{ip_key}", LIMITS.ip_per_min)
    if not ok:
        return False, "Rate limit exceeded from this address.", retry

    db = _db()
    try:
        from sqlalchemy.exc import IntegrityError

        glob = _get_or_create(db, day, GLOBAL_SUBJECT)
        if glob.requests + count > LIMITS.global_requests_per_day:
            return False, "Daily request budget exhausted for this service.", seconds_until_tomorrow()
        if glob.tokens >= LIMITS.global_tokens_per_day:
            return False, "Daily token budget exhausted for this service.", seconds_until_tomorrow()

        if user_key:
            row = _get_or_create(db, day, user_key)
            if row.requests + count > LIMITS.user_per_day:
                return False, "Daily request quota reached for this account.", seconds_until_tomorrow()
            if row.tokens >= LIMITS.user_tokens_per_day:
                return False, "Daily token quota reached for this account.", seconds_until_tomorrow()

        ip_row = _get_or_create(db, day, ip_key)
        if ip_row.requests + count > LIMITS.ip_per_day:
            return False, "Daily request quota reached for this address.", seconds_until_tomorrow()

        glob.requests += count
        ip_row.requests += count
        if user_key:
            _get_or_create(db, day, user_key).requests += count

        db.commit()
        return True, "", 0
    except IntegrityError:
        db.rollback()
        return True, "", 0
    except Exception as exc:  # never hard-fail the app on accounting
        db.rollback()
        logger.warning("usage accounting failed (allowing request): %s", exc)
        return True, "", 0
    finally:
        db.close()


def add_tokens(subject: str, tokens: int) -> None:
    """Record token consumption for the user and the global budget."""
    if not subject or tokens <= 0:
        return

    day = today_key()
    db = _db()
    try:
        _get_or_create(db, day, GLOBAL_SUBJECT).tokens += int(tokens)
        _get_or_create(db, day, subject).tokens += int(tokens)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning("token accounting failed: %s", exc)
    finally:
        db.close()


def quota_snapshot(subject: str) -> dict:
    """Remaining budget for the caller, for /quota and the demo page."""
    day = today_key()
    user = daily_usage(subject, day) if subject else {"requests": 0, "tokens": 0}
    glob = daily_usage(GLOBAL_SUBJECT, day)
    return {
        "day": day,
        "requests": {
            "used": user["requests"],
            "limit": LIMITS.user_per_day if subject else LIMITS.ip_per_day,
        },
        "tokens": {
            "used": user["tokens"],
            "limit": LIMITS.user_tokens_per_day,
        },
        "service": {
            "requests_used": glob["requests"],
            "requests_limit": LIMITS.global_requests_per_day,
            "tokens_used": glob["tokens"],
            "tokens_limit": LIMITS.global_tokens_per_day,
        },
        "per_minute": {
            "user_limit": LIMITS.user_per_min,
            "ip_limit": LIMITS.ip_per_min,
        },
    }


def reset_state_for_tests() -> None:
    """Clear in-memory windows and daily counters (tests only)."""
    with _lock:
        _windows.clear()
    try:
        from models import SessionLocal, UsageDaily

        db = SessionLocal()
        try:
            db.query(UsageDaily).delete()
            db.commit()
        finally:
            db.close()
    except Exception:
        pass
