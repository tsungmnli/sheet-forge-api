"""계정 역할(teacher | developer)과 개발자 전용 API 잠금. DB 통합은 SHEET_FORGE_TEST_DATABASE_URL이 있을 때만 돈다."""
import os
import re
import unittest
from datetime import datetime, timezone
from unittest import mock

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.api.accounts import auth_service
from app.api.core.deps import require_developer
from app.api.core.errors import ApiError
from app.api.main import create_app
from app.api.core.settings import Settings
from app.db.database import Database
from app.storage.images import MemoryImageStore

TEST_URL = os.environ.get("SHEET_FORGE_TEST_DATABASE_URL", "")
PW = "correct-horse-1"
DEV_ONLY = ("/usage/events", "/usage/events.csv", "/usage/prices", "/problems/p1/figures/f1/redraw/prompt", "/usage/users")


class FakeMailer:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, text_):
        self.sent.append((to, subject, text_))

    def token(self) -> str:
        return re.search(r"token=([\w-]+)", self.sent[-1][2]).group(1)


class UnitTest(unittest.TestCase):
    def test_require_developer(self):
        self.assertEqual(require_developer("o1", "developer"), "o1")
        for role in ("teacher", "", "admin"):
            with self.assertRaises(ApiError) as cm:
                require_developer("o1", role)
            self.assertEqual((cm.exception.status, cm.exception.code), (403, "FORBIDDEN"))

    def test_openapi_documents_403(self):
        paths = create_app(Settings()).openapi()["paths"]
        for p in ("/usage/events", "/usage/events.csv", "/usage/prices", "/usage/users", "/problems/{pid}/figures/{fid}/redraw/prompt"):
            self.assertIn("403", paths[p]["get"]["responses"], p)

    def test_login_required_before_role(self):
        c = TestClient(create_app(Settings(auth_required=True)))
        for p in DEV_ONLY:
            self.assertEqual(c.get(p).status_code, 401, p)   # 로그인 없이는 403이 아니라 401

    def test_hide_costs_nulls_every_cost_field(self):
        from app.api.usage.usage_service import hide_costs
        body = {"total": {"cost_usd": 1.5, "calls": 2}, "exams": [{"cost_per_page_usd": 0.2, "total": {"cost_usd": 1.0}}],
                "redraw": {"estimate": {"cost_usd": 0.13, "total_tokens": 10}}}
        self.assertEqual(hide_costs(body), {"total": {"cost_usd": None, "calls": 2},
                                            "exams": [{"cost_per_page_usd": None, "total": {"cost_usd": None}}],
                                            "redraw": {"estimate": {"cost_usd": None, "total_tokens": 10}}})

    def test_auth_off_counts_as_developer(self):
        c = TestClient(create_app(Settings(default_owner_id="o1")))
        self.assertEqual(c.get("/me").json()["role"], "developer")
        self.assertEqual(c.get("/usage/prices").status_code, 200)


@unittest.skipUnless(TEST_URL, "SHEET_FORGE_TEST_DATABASE_URL 없음 (DB 통합 테스트 건너뜀)")
class RoleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pathlib import Path
        from alembic import command
        from alembic.config import Config
        root = Path(__file__).resolve().parent.parent.parent
        cfg = Config(str(root / "alembic.ini"))
        cfg.set_main_option("script_location", str(root / "migrations"))
        with mock.patch.dict(os.environ, {"SHEET_FORGE_DATABASE_URL": TEST_URL}):
            command.upgrade(cfg, "head")
        cls.db = Database(TEST_URL, "", 2, 3)

    @classmethod
    def tearDownClass(cls):
        cls.db.dispose()

    def setUp(self):
        with self.db.session() as s:
            s.execute(text("TRUNCATE users, auth_sessions, email_tokens CASCADE"))
            s.commit()
        self.now = datetime(2026, 11, 18, 3, 0, tzinfo=timezone.utc)
        self.settings = Settings(database_url=TEST_URL, auth_required=True, default_owner_id="o1",
                                 web_base_url="http://web", cookie_secure=False)
        self.app = create_app(self.settings, clock=lambda: self.now, store=MemoryImageStore())
        self.mail = FakeMailer()
        self.app.state.mailer = self.mail

    def signup(self, email):
        with self.db.session() as s:
            auth_service.send_invite(s, self.mail, self.settings, email, now=self.now)
        c = TestClient(self.app)
        r = c.post("/auth/invite/accept", json={"token": self.mail.token(), "password": PW})
        self.assertEqual(r.status_code, 200, r.text)
        return c

    def set_role(self, email, role):
        with self.db.session() as s:
            s.execute(text("UPDATE users SET role = :r WHERE email = :e"), {"r": role, "e": email})
            s.commit()

    def test_new_account_is_teacher_and_locked_out(self):
        c = self.signup("t@example.com")
        self.assertEqual(c.get("/me").json()["role"], "teacher")
        for p in DEV_ONLY:
            r = c.get(p)
            self.assertEqual(r.status_code, 403, p)
            self.assertEqual(r.json()["error"]["code"], "FORBIDDEN")
        today = c.get("/usage/today")
        self.assertEqual(today.status_code, 200)   # 선생님용 조회는 그대로 열려 있다
        body = today.json()   # 금액은 응답에서도 빠진다(화면에서만 숨기지 않는다)
        self.assertIsNone(body["total"]["cost_usd"])
        self.assertIsNone(body["redraw"]["estimate"]["cost_usd"])
        self.assertIsNone(c.get("/usage/exams").json()["total"]["cost_usd"])
        self.set_role("t@example.com", "developer")
        self.assertIsNotNone(c.get("/usage/today").json()["redraw"]["estimate"]["cost_usd"])

    def test_developer_allowed_and_revoke_is_immediate(self):
        c = self.signup("d@example.com")
        self.set_role("d@example.com", "developer")   # 서버를 다시 시작하지 않아도 다음 요청부터 적용
        self.assertEqual(c.get("/me").json()["role"], "developer")
        self.assertEqual(c.get("/usage/prices").status_code, 200)
        self.assertEqual(c.get("/usage/events").json()["items"], [])
        csv = c.get("/usage/events.csv")
        self.assertEqual((csv.status_code, csv.headers["content-type"].split(";")[0]), (200, "text/csv"))
        r = c.get(DEV_ONLY[3])
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (404, "NOT_FOUND"))   # 403이 아니라 없는 그림이라서 404
        self.set_role("d@example.com", "teacher")
        for p in DEV_ONLY:
            self.assertEqual(c.get(p).status_code, 403, p)

    def test_user_usage_is_developer_only_and_covers_every_account(self):
        from app.recognition.usage import record_usage
        self.app.state.settings = self.settings = Settings(
            database_url=TEST_URL, auth_required=True, default_owner_id="o1", web_base_url="http://web",
            cookie_secure=False)
        dev, t1, t2 = self.signup("d@example.com"), self.signup("t1@example.com"), self.signup("t2@example.com")
        self.set_role("d@example.com", "developer")
        with self.db.session() as s:
            s.execute(text("TRUNCATE usage_events"))   # 다른 시험이 남긴 기록이 합계에 섞이지 않게
            ids = {e: i for i, e in s.execute(text("SELECT id, email FROM users")).all()}
            priced = [{"call": "redraw", "model": "gemini-3-pro-image", "input_tokens": 1_000_000, "output_tokens": 0}]
            unpriced = [{"call": "read", "model": "no-price-model", "input_tokens": 500, "output_tokens": 5}]
            record_usage(s, ids["t1@example.com"], "figure_redraw", "fig_1", priced, exam_id="e1")
            record_usage(s, ids["t1@example.com"], "problem_read", "prob_1", unpriced, exam_id="e1")
            record_usage(s, ids["t2@example.com"], "figure_redraw", "fig_2", priced, exam_id="e2")
            s.commit()
        self.assertEqual(t1.get("/usage/users").status_code, 403)   # 선생님은 다른 계정의 사용량을 볼 수 없다
        body = dev.get("/usage/users").json()
        by = {u["email"]: u for u in body["users"]}
        self.assertEqual(set(by), {"t1@example.com", "t2@example.com"})
        self.assertAlmostEqual(by["t1@example.com"]["total"]["cost_usd"], 2.0)   # 입력 100만 토큰 × $2
        self.assertEqual(by["t1@example.com"]["redraw_calls"], 1)
        self.assertEqual(by["t1@example.com"]["total"]["unpriced_calls"], 1)   # 단가 없는 호출은 0원이 아니라 따로 센다
        self.assertEqual(by["t2@example.com"]["role"], "teacher")
        self.assertAlmostEqual(body["total"]["cost_usd"], 4.0)
        self.assertEqual(body["others_users"], 0)
        self.assertNotIn("total_krw", body)
        self.assertEqual(body["unpriced"], [{"call": "read", "model": "no-price-model", "calls": 1}])
        self.assertEqual(dev.get("/usage/users", params={"limit": 1}).json()["others_users"], 1)

    def test_role_values_are_constrained(self):
        self.signup("x@example.com")
        with self.assertRaises(IntegrityError):
            self.set_role("x@example.com", "admin")


if __name__ == "__main__":
    unittest.main()
