"""
Revocable tester keys.

A tester receives one opaque key (shown once) and exchanges it at POST /auth/key
for a short-lived JWT. Keys are stored as HMAC-SHA256 hashes, never in clear.

CLI (run from the repo root):

    python -m security.access_keys create --label alice --username customer1
    python -m security.access_keys create --label sam --username support1
    python -m security.access_keys list
    python -m security.access_keys revoke --id 3
    python -m security.access_keys seed-demo

`seed-demo` creates one key per demo account and prints links.
"""
import argparse
import hashlib
import hmac
import os
import sys
from datetime import datetime
from typing import Optional

import env_loader  # noqa: F401  (loads .env before models reads DATABASE_URL)

VALID_ROLES = {
    "AUTHENTICATED_CUSTOMER",
    "SUPPORT_AGENT",
    "SUPERVISOR",
    "ADMIN",
}

KEY_PREFIX = "abk_"


def _pepper() -> bytes:
    return (os.getenv("ACCESS_KEY_PEPPER", "") or "").encode("utf-8")


def hash_key(raw_key: str) -> str:
    return hmac.new(_pepper(), raw_key.encode("utf-8"), hashlib.sha256).hexdigest()


def generate_key() -> str:
    import secrets

    return KEY_PREFIX + secrets.token_urlsafe(24)


def _db():
    from models import SessionLocal

    return SessionLocal()


def create_key(label: str, username: str, note: str = "") -> str:
    """Create a key for an existing user. Returns the raw key (show once)."""
    from models import AccessKey, User

    db = _db()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            raise ValueError(f"unknown username: {username}")
        if user.role not in VALID_ROLES:
            raise ValueError(f"unsupported role: {user.role}")

        raw = generate_key()
        db.add(
            AccessKey(
                label=label,
                key_hash=hash_key(raw),
                role=user.role,
                user_id=user.id,
                note=note or None,
                active=True,
                created_at=datetime.utcnow(),
            )
        )
        db.commit()
        return raw
    finally:
        db.close()


def revoke_key(key_id: Optional[int] = None, label: Optional[str] = None) -> int:
    from models import AccessKey

    db = _db()
    try:
        query = db.query(AccessKey)
        if key_id is not None:
            query = query.filter(AccessKey.id == key_id)
        elif label:
            query = query.filter(AccessKey.label == label)
        else:
            raise ValueError("provide --id or --label")
        rows = query.all()
        for row in rows:
            row.active = False
        db.commit()
        return len(rows)
    finally:
        db.close()


def list_keys() -> list:
    from models import AccessKey, User

    db = _db()
    try:
        rows = (
            db.query(AccessKey, User)
            .join(User, AccessKey.user_id == User.id)
            .order_by(AccessKey.id)
            .all()
        )
        return [
            {
                "id": key.id,
                "label": key.label,
                "role": key.role,
                "username": user.username,
                "active": bool(key.active),
                "last_used_at": key.last_used_at.isoformat() if key.last_used_at else None,
            }
            for key, user in rows
        ]
    finally:
        db.close()


def _cmd_create(args) -> None:
    raw = create_key(args.label, args.username, args.note or "")
    print(f"key_id_label={args.label}")
    print(f"username={args.username}")
    print(f"access_key={raw}")
    print("Store it now. Only the hash is saved.")


def _cmd_list(_args) -> None:
    rows = list_keys()
    if not rows:
        print("no keys")
        return
    for row in rows:
        print(
            f"{row['id']:>3}  {row['label']:<18} {row['role']:<22} "
            f"{row['username']:<14} active={row['active']} last_used={row['last_used_at']}"
        )


def _cmd_revoke(args) -> None:
    count = revoke_key(key_id=args.id, label=args.label)
    print(f"revoked {count} key(s)")


def _cmd_seed_demo(args) -> None:
    from models import User

    db = _db()
    try:
        users = (
            db.query(User)
            .filter(User.username.in_(["customer1", "customer2", "customer3", "support1", "supervisor1"]))
            .order_by(User.id)
            .all()
        )
    finally:
        db.close()

    base = (args.base_url or "").rstrip("/")
    out = []
    for user in users:
        raw = create_key(f"demo-{user.username}", user.username, note="demo seed")
        link = f"{base}/demo?key={raw}" if base else ""
        out.append((user.username, user.role, raw, link))

    print("username,role,access_key,demo_link")
    for username, role, raw, link in out:
        print(f"{username},{role},{raw},{link}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="security.access_keys")
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create")
    p_create.add_argument("--label", required=True)
    p_create.add_argument("--username", required=True)
    p_create.add_argument("--note", default="")
    p_create.set_defaults(func=_cmd_create)

    p_list = sub.add_parser("list")
    p_list.set_defaults(func=_cmd_list)

    p_revoke = sub.add_parser("revoke")
    p_revoke.add_argument("--id", type=int, default=None)
    p_revoke.add_argument("--label", default=None)
    p_revoke.set_defaults(func=_cmd_revoke)

    p_seed = sub.add_parser("seed-demo")
    p_seed.add_argument("--base-url", default="")
    p_seed.set_defaults(func=_cmd_seed_demo)

    args = parser.parse_args(argv)
    try:
        args.func(args)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
