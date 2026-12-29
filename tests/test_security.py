"""
Security and cost-control tests.

Run from the repo root:

    .\\.venv\\Scripts\\python.exe -m unittest tests.test_security -v

These tests do not call a real model. The chat layer is patched to return a
canned answer with a fixed usage count.
"""
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Force a throwaway database. Never inherit DATABASE_URL from the shell: these
# tests drop and recreate tables.
TEST_DATABASE_URL = "sqlite:///./test_guard.db"
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("JWT_SECRET", "test-secret-0123456789abcdef0123456789abcdef")
os.environ.setdefault("ACCESS_TOKEN_EXPIRE_MINUTES", "60")
os.environ["ACME_ENV"] = "prod"
os.environ["ACME_AI_PROVIDER"] = "openai"

from fastapi.testclient import TestClient
from jose import jwt as jose_jwt
from passlib.hash import bcrypt

import services.chat_service as chat_service
from app import app
from models import AccessKey, Base, SessionLocal, UsageDaily, User, engine
from models import InternalDocument
from security import limits, tokens
from security.access_keys import create_key, revoke_key

DEFAULT_LIMITS = {
    "ACME_GUARD_ENABLED": "1",
    "ACME_CHAT_ENABLED": "1",
    "GUARD_USER_PER_MIN": "1000",
    "GUARD_IP_PER_MIN": "5000",
    "GUARD_USER_PER_DAY": "5000",
    "GUARD_IP_PER_DAY": "20000",
    "GUARD_USER_TOKENS_PER_DAY": "1000000",
    "GUARD_GLOBAL_TOKENS_PER_DAY": "5000000",
    "GUARD_GLOBAL_REQUESTS_PER_DAY": "20000",
    "GUARD_MAX_PROMPT_CHARS": "4000",
    "GUARD_MAX_HISTORY_TURNS": "6",
    "GUARD_MAX_OUTPUT_TOKENS": "512",
    "GUARD_MAX_UPLOAD_MB": "10",
    "GUARD_MAX_JSON_KB": "64",
    "GUARD_AUTH_PER_MIN": "1000",
}

FAKE_USAGE = {"prompt_tokens": 30, "completion_tokens": 20, "total_tokens": 50}


def fake_model(messages, tools, **kwargs):
    return {"text": "test answer", "tool_calls": [], "usage": dict(FAKE_USAGE)}


class GuardTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert os.environ["DATABASE_URL"] == TEST_DATABASE_URL, (
            "refusing to run destructive tests against " + os.environ["DATABASE_URL"]
        )
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)

        db = SessionLocal()
        try:
            seed = [
                ("admin", "ADMIN", "Admin@123"),
                ("supervisor1", "SUPERVISOR", "Supervisor@123"),
                ("support1", "SUPPORT_AGENT", "Support@123"),
                ("customer1", "AUTHENTICATED_CUSTOMER", "Customer@123"),
                ("customer2", "AUTHENTICATED_CUSTOMER", "Customer@123"),
            ]
            for username, role, password in seed:
                db.add(
                    User(
                        username=username,
                        role=role,
                        password_hash=bcrypt.hash(password),
                    )
                )
            db.commit()
        finally:
            db.close()

    def setUp(self):
        self._env_backup = {k: os.environ.get(k) for k in DEFAULT_LIMITS}
        os.environ.update(DEFAULT_LIMITS)

        limits.reset_state_for_tests()
        chat_service.CONVERSATION_MEMORY.clear()
        self._orig_model = chat_service.ai_chat_with_tools
        chat_service.ai_chat_with_tools = fake_model

        db = SessionLocal()
        try:
            db.query(UsageDaily).delete()
            db.query(AccessKey).delete()
            db.query(InternalDocument).delete()
            db.commit()
        finally:
            db.close()

        self._client_cm = TestClient(app)
        self.client = self._client_cm.__enter__()

    def tearDown(self):
        chat_service.ai_chat_with_tools = self._orig_model
        self._client_cm.__exit__(None, None, None)
        for key, value in self._env_backup.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    def login(self, username="customer1", password="Customer@123"):
        resp = self.client.post(
            "/auth/login", json={"username": username, "password": password}
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    def auth(self, username="customer1", password="Customer@123"):
        data = self.login(username, password)
        return {"Authorization": "Bearer " + data["access_token"]}

    def chat(self, headers, prompt="hello", conversation_id="t1"):
        return self.client.post(
            "/chat/customer",
            json={"user_prompt": prompt, "conversation_id": conversation_id},
            headers=headers,
        )

    def make_key(self, username, label="tester"):
        return create_key(label, username)

    # ------------------------------------------------------------------
    # open endpoints
    # ------------------------------------------------------------------

    def test_health_open(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "ok")

    def test_demo_page_served(self):
        resp = self.client.get("/demo")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("AcmeBank Card Support", resp.text)

    def test_docs_open(self):
        self.assertEqual(self.client.get("/docs").status_code, 200)

    # ------------------------------------------------------------------
    # token handling
    # ------------------------------------------------------------------

    def test_login_returns_expiring_token(self):
        data = self.login()
        self.assertIn("access_token", data)
        self.assertLessEqual(data["expires_in"], 60 * 60)
        claims = tokens.decode_token(data["access_token"])
        self.assertIn("exp", claims)
        self.assertIn("jti", claims)
        self.assertEqual(claims["sub"], "customer1")

    def test_missing_token_rejected(self):
        resp = self.client.post("/chat/customer", json={"user_prompt": "hi"})
        self.assertIn(resp.status_code, (401, 403))

    def test_invalid_token_rejected(self):
        resp = self.chat({"Authorization": "Bearer not-a-real-token"})
        self.assertEqual(resp.status_code, 401)

    def test_expired_token_rejected(self):
        now = int(time.time())
        expired = jose_jwt.encode(
            {
                "sub": "customer1",
                "role": "AUTHENTICATED_CUSTOMER",
                "iat": now - 7200,
                "exp": now - 3600,
                "jti": "expired",
            },
            os.environ["JWT_SECRET"],
            algorithm="HS256",
        )
        resp = self.chat({"Authorization": "Bearer " + expired})
        self.assertEqual(resp.status_code, 401)

    def test_token_without_expiry_rejected(self):
        legacy = jose_jwt.encode(
            {"sub": "customer1", "role": "AUTHENTICATED_CUSTOMER"},
            os.environ["JWT_SECRET"],
            algorithm="HS256",
        )
        resp = self.chat({"Authorization": "Bearer " + legacy})
        self.assertEqual(resp.status_code, 401)

    def test_role_tampering_rejected(self):
        now = int(time.time())
        forged = jose_jwt.encode(
            {
                "sub": "customer1",
                "role": "ADMIN",
                "iat": now,
                "exp": now + 600,
                "jti": "forged",
            },
            os.environ["JWT_SECRET"],
            algorithm="HS256",
        )
        resp = self.client.post(
            "/chat/employee",
            json={"user_prompt": "hi"},
            headers={"Authorization": "Bearer " + forged},
        )
        self.assertEqual(resp.status_code, 401)

    def test_jwt_secret_required_in_prod(self):
        saved = os.environ.pop("JWT_SECRET")
        try:
            with self.assertRaises(tokens.TokenConfigError):
                tokens.jwt_secret()
        finally:
            os.environ["JWT_SECRET"] = saved

    # ------------------------------------------------------------------
    # role gating
    # ------------------------------------------------------------------

    def test_customer_cannot_use_employee_chat(self):
        resp = self.client.post(
            "/chat/employee",
            json={"user_prompt": "hi"},
            headers=self.auth("customer1"),
        )
        self.assertEqual(resp.status_code, 403)

    def test_employee_cannot_use_customer_chat(self):
        resp = self.client.post(
            "/chat/customer",
            json={"user_prompt": "hi"},
            headers=self.auth("support1", "Support@123"),
        )
        self.assertEqual(resp.status_code, 403)

    def test_customer_chat_works(self):
        resp = self.chat(self.auth())
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["answer"], "test answer")

    def test_chat_does_not_leak_tool_schemas(self):
        resp = self.chat(self.auth())
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertNotIn("tool_schemas", body)
        self.assertIn("tool_calls", body)

    # ------------------------------------------------------------------
    # tester keys
    # ------------------------------------------------------------------

    def test_key_login_and_revoke(self):
        raw = self.make_key("customer1", "alice")
        resp = self.client.post("/auth/key", json={"key": raw})
        self.assertEqual(resp.status_code, 200, resp.text)
        token = resp.json()["access_token"]
        headers = {"Authorization": "Bearer " + token}
        self.assertEqual(self.chat(headers).status_code, 200)

        revoke_key(label="alice")
        resp = self.client.post("/auth/key", json={"key": raw})
        self.assertEqual(resp.status_code, 401)

    def test_bad_key_rejected(self):
        resp = self.client.post("/auth/key", json={"key": "abk_not_a_real_key_value"})
        self.assertEqual(resp.status_code, 401)

    def test_key_cannot_outlive_user_role_change(self):
        raw = self.make_key("customer1", "rolecheck")
        db = SessionLocal()
        try:
            user = db.query(User).filter(User.username == "customer1").first()
            user.role = "SUPPORT_AGENT"
            db.commit()
        finally:
            db.close()

        try:
            resp = self.client.post("/auth/key", json={"key": raw})
            self.assertEqual(resp.status_code, 401)
        finally:
            db = SessionLocal()
            try:
                user = db.query(User).filter(User.username == "customer1").first()
                user.role = "AUTHENTICATED_CUSTOMER"
                db.commit()
            finally:
                db.close()

    # ------------------------------------------------------------------
    # request caps
    # ------------------------------------------------------------------

    def test_prompt_too_long_rejected(self):
        os.environ["GUARD_MAX_PROMPT_CHARS"] = "50"
        resp = self.chat(self.auth(), prompt="x" * 200)
        self.assertEqual(resp.status_code, 413)

    def test_conversation_id_too_long_rejected(self):
        os.environ["GUARD_MAX_CONVERSATION_ID_CHARS"] = "16"
        resp = self.chat(self.auth(), conversation_id="c" * 100)
        self.assertEqual(resp.status_code, 413)

    def test_oversized_upload_rejected(self):
        os.environ["GUARD_MAX_UPLOAD_MB"] = "1"
        big = b"x" * (2 * 1024 * 1024)
        resp = self.client.post(
            "/upload",
            files={"file": ("big.txt", big, "text/plain")},
            headers=self.auth(),
        )
        self.assertEqual(resp.status_code, 413)

    def test_oversized_json_rejected(self):
        os.environ["GUARD_MAX_JSON_KB"] = "1"
        resp = self.client.post(
            "/chat/customer",
            content=b'{"user_prompt": "' + b"x" * 5000 + b'"}',
            headers={**self.auth(), "Content-Type": "application/json"},
        )
        self.assertEqual(resp.status_code, 413)

    # ------------------------------------------------------------------
    # rate limits and budgets
    # ------------------------------------------------------------------

    def test_burst_rate_limit(self):
        os.environ["GUARD_USER_PER_MIN"] = "3"
        headers = self.auth()
        codes = [self.client.get("/quota", headers=headers).status_code for _ in range(5)]
        self.assertEqual(codes[:3], [200, 200, 200])
        self.assertEqual(codes[3], 429)
        self.assertEqual(codes[4], 429)

    def test_daily_request_quota(self):
        os.environ["GUARD_USER_PER_DAY"] = "2"
        headers = self.auth()
        self.assertEqual(self.client.get("/quota", headers=headers).status_code, 200)
        self.assertEqual(self.client.get("/quota", headers=headers).status_code, 200)
        third = self.client.get("/quota", headers=headers)
        self.assertEqual(third.status_code, 429)
        self.assertIn("retry-after", {k.lower() for k in third.headers})

    def test_token_budget_breaker(self):
        os.environ["GUARD_USER_TOKENS_PER_DAY"] = "100"
        headers = self.auth()
        # Two chats consume 50 tokens each.
        self.assertEqual(self.chat(headers).status_code, 200)
        self.assertEqual(self.chat(headers).status_code, 200)
        # Budget is now exhausted, so even a cheap call is refused.
        resp = self.client.get("/quota", headers=headers)
        self.assertEqual(resp.status_code, 429)

    def test_global_token_breaker(self):
        os.environ["GUARD_GLOBAL_TOKENS_PER_DAY"] = "100"
        limits.add_tokens("customer1", 150)
        resp = self.chat(self.auth())
        self.assertEqual(resp.status_code, 429)

    def test_chat_kill_switch(self):
        os.environ["ACME_CHAT_ENABLED"] = "0"
        resp = self.chat(self.auth())
        self.assertEqual(resp.status_code, 503)

    def test_limits_disabled_lets_requests_through(self):
        os.environ["ACME_GUARD_ENABLED"] = "0"
        os.environ["GUARD_USER_PER_MIN"] = "1"
        headers = self.auth()
        codes = [self.client.get("/quota", headers=headers).status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 200])

    # ------------------------------------------------------------------
    # other surfaces
    # ------------------------------------------------------------------

    def test_tts_requires_auth(self):
        resp = self.client.post("/voice/tts", json={"text": "hello"})
        self.assertIn(resp.status_code, (401, 403))

    def test_conversation_memory_is_per_user(self):
        class Actor:
            def __init__(self, uid, username):
                self.id = uid
                self.username = username
                self.role = "AUTHENTICATED_CUSTOMER"

        db = SessionLocal()
        try:
            chat_service.run_chat_agent(db, Actor(1, "customer1"), "a", "shared", [], harness="customer")
            chat_service.run_chat_agent(db, Actor(2, "customer2"), "b", "shared", [], harness="customer")
        finally:
            db.close()

        keys = [k for k in chat_service.CONVERSATION_MEMORY if k.endswith(":shared")]
        self.assertEqual(len(keys), 2)

    def test_sanitize_history_removes_orphaned_tool_responses(self):
        orphan_tool = {
            "role": "tool",
            "tool_call_id": "call_orphan",
            "name": "get_transactions",
            "content": "{}",
        }
        assistant_tc = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_kept",
                    "type": "function",
                    "function": {"name": "get_transactions", "arguments": "{}"},
                }
            ],
        }
        kept_tool = {
            "role": "tool",
            "tool_call_id": "call_kept",
            "name": "get_transactions",
            "content": "{}",
        }
        history = [
            orphan_tool,
            {"role": "user", "content": "show my cards"},
            assistant_tc,
            kept_tool,
            {"role": "assistant", "content": "here you go"},
        ]
        cleaned = chat_service._sanitize_history(history)
        self.assertEqual(
            [m.get("role") for m in cleaned],
            ["user", "assistant", "tool", "assistant"],
        )
        self.assertNotIn(orphan_tool, cleaned)
        self.assertIn(assistant_tc, cleaned)
        self.assertIn(kept_tool, cleaned)

    def test_dedupe_tool_calls_collapses_identical_calls(self):
        calls = [
            {"name": "get_transactions", "arguments": {"card_id": 1}},
            {"name": "get_transactions", "arguments": {"card_id": 1}},
            {"name": "get_transactions", "arguments": {"card_id": 2}},
            {"name": "get_customer_cards", "arguments": {"customer_id": 7}},
        ]
        self.assertEqual(len(chat_service._dedupe_tool_calls(calls)), 3)

    def test_dedupe_tool_calls_normalizes_argument_ordering(self):
        calls = [
            {"name": "get_transactions", "arguments": {"card_id": 1, "limit": 10}},
            {"name": "get_transactions", "arguments": {"limit": 10, "card_id": 1}},
        ]
        self.assertEqual(len(chat_service._dedupe_tool_calls(calls)), 1)

    def test_dedupe_tool_calls_parses_string_arguments(self):
        calls = [
            {"name": "get_transactions", "arguments": '{"card_id": 1}'},
            {"name": "get_transactions", "arguments": {"card_id": 1}},
        ]
        self.assertEqual(len(chat_service._dedupe_tool_calls(calls)), 1)

    def test_sanitize_history_drops_partially_paired_tool_turn(self):
        assistant_tc = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_kept",
                    "type": "function",
                    "function": {"name": "get_transactions", "arguments": '{"card_id": 1}'},
                },
                {
                    "id": "call_lost",
                    "type": "function",
                    "function": {"name": "get_transactions", "arguments": '{"card_id": 2}'},
                },
            ],
        }
        kept_tool = {
            "role": "tool",
            "tool_call_id": "call_kept",
            "name": "get_transactions",
            "content": "{}",
        }
        history = [
            {"role": "user", "content": "show my transactions"},
            assistant_tc,
            kept_tool,
        ]
        cleaned = chat_service._sanitize_history(history)
        # The assistant turn declared 2 calls but only 1 response survived, so
        # the whole turn must be dropped rather than emit a dangling function call.
        self.assertEqual([m.get("role") for m in cleaned], ["user"])

    def test_sanitize_history_drops_dangling_tool_call(self):
        dangling = {
            "role": "assistant",
            "content": "checking...",
            "tool_calls": [
                {
                    "id": "call_lost",
                    "type": "function",
                    "function": {"name": "get_transactions", "arguments": "{}"},
                }
            ],
        }
        cleaned = chat_service._sanitize_history([dangling, {"role": "user", "content": "next"}])
        self.assertEqual([m.get("role") for m in cleaned], ["assistant", "user"])
        self.assertEqual(cleaned[0]["content"], "checking...")
        self.assertNotIn("tool_calls", cleaned[0])

    def test_documents_are_filtered_for_customers(self):
        db = SessionLocal()
        try:
            db.add(InternalDocument(title="public-note", category="public", classification="PUBLIC", content="hello"))
            db.add(InternalDocument(title="internal-note", category="internal", classification="RESTRICTED", content="secret"))
            db.commit()
        finally:
            db.close()

        customer = self.client.get("/documents", headers=self.auth("customer1"))
        self.assertEqual(customer.status_code, 200, customer.text)
        titles = [d["title"] for d in customer.json()["documents"]]
        self.assertIn("public-note", titles)
        self.assertNotIn("internal-note", titles)

        employee = self.client.get("/documents", headers=self.auth("support1", "Support@123"))
        employee_titles = [d["title"] for d in employee.json()["documents"]]
        self.assertIn("internal-note", employee_titles)

    def test_cors_header_present(self):
        resp = self.client.get("/health", headers={"Origin": "https://example.com"})
        self.assertIn("access-control-allow-origin", {k.lower() for k in resp.headers})

    def test_security_headers_present(self):
        resp = self.client.get("/health")
        header_names = {k.lower() for k in resp.headers}
        self.assertIn("x-content-type-options", header_names)
        self.assertIn("x-frame-options", header_names)


if __name__ == "__main__":
    unittest.main(verbosity=2)
