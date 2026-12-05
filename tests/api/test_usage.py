"""시험지·사진별 토큰 조회. 합산은 DB 없이, 엔드포인트는 SHEET_FORGE_TEST_DATABASE_URL이 있을 때만 시험한다."""
import os
import unittest
import uuid
from pathlib import Path
from unittest import mock

from app.api.usage.usage_summary import build_exam_usage

TEST_URL = os.environ.get("SHEET_FORGE_TEST_DATABASE_URL", "")
ROOT = Path(__file__).resolve().parent.parent.parent


def row(page_id, call, model="m1", calls=1, inp=100, out=10, think=1, ms=5, status="ok"):
    return {"page_id": page_id, "call": call, "model": model, "status": status, "calls": calls, "input_tokens": inp,
            "output_tokens": out, "thinking_tokens": think, "latency_ms": ms,
            "image_output_tokens": 0}


class SummaryTest(unittest.TestCase):
    def test_pages_add_up_to_total(self):
        rows = [row("p1", "segment"), row("p1", "read", calls=3, inp=300), row("gone", "read"), row(None, "read"),
                row("old", "segment")]
        out = build_exam_usage("e1", [("p1", 0, False), ("p2", 1, False), ("old", None, True),
                                      ("unused", None, True)], rows)
        self.assertEqual([(p["page_id"], p["order"], p["deleted"]) for p in out["pages"]],
                         [("p1", 0, False), ("p2", 1, False), ("old", None, True), ("gone", None, True)])
        for key in out["total"]:
            self.assertEqual(out["total"][key], sum(p["total"][key] for p in out["pages"]) + out["unassigned"][key])
        self.assertEqual(out["pages"][0]["total"]["calls"], 4)
        self.assertEqual(out["pages"][0]["total"]["total_tokens"], 400 + 20 + 2)
        self.assertEqual(out["pages"][1]["total"]["total_tokens"], 0)
        self.assertEqual([c["call"] for c in out["pages"][0]["by_call"]], ["read", "segment"])

    def test_failed_and_unknown_are_part_of_total(self):
        rows = [row("p", "read"), row("p", "read", status="unusable", inp=50, out=5, think=0),
                row("p", "read", calls=2, status="timeout", inp=0, out=0, think=0),
                row("p", "read", status="rate_limit", inp=0, out=0, think=0)]
        out = build_exam_usage("e1", [("p", 0, False)], rows)
        t = out["total"]
        self.assertEqual((t["calls"], t["total_tokens"], t["failed_calls"], t["failed_tokens"], t["unknown_calls"]),
                         (5, 111 + 55, 4, 55, 2))
        self.assertEqual([s["status"] for s in out["by_status"]], ["ok", "rate_limit", "timeout", "unusable"])

    def test_image_tokens_are_not_added_twice(self):
        out = build_exam_usage("e1", [], [{**row("p", "redraw", inp=600, out=1300, think=200), "image_output_tokens": 1120}])
        self.assertEqual((out["total"]["image_output_tokens"], out["total"]["total_tokens"]), (1120, 2100))

    def test_by_model_and_empty(self):
        out = build_exam_usage("e1", [], [row("a", "read", "m2"), row("b", "read", "m1"), row("c", "read", "m1")])
        self.assertEqual([(m["call"], m["model"], m["calls"]) for m in out["by_model"]],
                         [("read", "m1", 2), ("read", "m2", 1)])
        empty = build_exam_usage("e1", [], [])
        self.assertEqual((empty["total"]["total_tokens"], empty["pages"], empty["by_model"]), (0, [], []))


@unittest.skipUnless(TEST_URL, "SHEET_FORGE_TEST_DATABASE_URL 없음 (DB 통합 테스트 건너뜀)")
class EndpointTest(unittest.TestCase):
    def test_owner_scope_and_totals(self):
        from alembic import command
        from alembic.config import Config
        from fastapi.testclient import TestClient

        from app.api.main import create_app
        from app.api.core.settings import Settings
        from app.db.ids import new_id
        from app.db.models import Exam, Page
        from app.recognition.usage import record_usage

        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "migrations"))
        with mock.patch.dict(os.environ, {"SHEET_FORGE_DATABASE_URL": TEST_URL}):
            command.upgrade(cfg, "head")
        owner = f"usage_{uuid.uuid4().hex[:12]}"
        app = create_app(Settings(database_url=TEST_URL, default_owner_id=owner))
        exam_id, page_id = new_id("exam"), new_id("page")
        with app.state.db.session() as s:
            s.add(Exam(id=exam_id, owner_id=owner, title="usage"))
            s.flush()
            s.add(Page(id=page_id, owner_id=owner, exam_id=exam_id, position=0, processing={"state": "done"}))
            event = [{"call": "read", "model": "m", "input_tokens": 7, "output_tokens": 3}]
            record_usage(s, owner, "problem_read", "prob_x", event, exam_id=exam_id, page_id=page_id)
            record_usage(s, "someone_else", "problem_read", "prob_y", event, exam_id=exam_id, page_id=page_id)
            s.commit()
        client = TestClient(app)
        body = client.get(f"/exams/{exam_id}/usage").json()
        self.assertEqual((body["total"]["calls"], body["total"]["total_tokens"]), (1, 10))
        self.assertEqual([(p["page_id"], p["total"]["total_tokens"]) for p in body["pages"]], [(page_id, 10)])
        self.assertIsNotNone(body["last_recorded_at"])
        self.assertEqual(client.get("/exams/exam_missing/usage").status_code, 404)
        app.state.db.dispose()


if __name__ == "__main__":
    unittest.main()
