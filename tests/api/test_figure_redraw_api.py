"""그림 AI 복원 API: 요청 → 미리보기 → 적용 → 되돌리기, 실패·취소, 생성별 토큰 조회. 이미지 모델은 가짜라 과금·네트워크 없음.
DB 통합 테스트는 SHEET_FORGE_TEST_DATABASE_URL이 있을 때만 돈다."""
import io
import os
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

from app.api.main import create_app
from app.api.core.settings import Settings
from app.db.database import Database
from app.recognition import meter
from app.recognition.fake import FakeFigureCleaner, FakePageProcessor, FakeRecognizer, FakeRedrawer
from app.recognition.ports import ImageResult, LlmError
from app.storage.images import MemoryImageStore
from app.worker.main import run_once

TEST_URL = os.environ.get("SHEET_FORGE_TEST_DATABASE_URL", "")
ROOT = Path(__file__).resolve().parent.parent.parent
FIG = "/problems/{pid}/figures/{fid}"


def make_png(w=40, h=30):
    out = io.BytesIO()
    Image.new("RGB", (w, h), (200, 200, 220)).save(out, "PNG")
    return out.getvalue()


class MeteredRedrawer:
    """이미지 모델 대역: 진짜 어댑터처럼 호출마다 계량 한 줄을 남긴다."""
    model = "img-m"

    def __init__(self, fail=None, fail_tokens=100):
        self.fail, self.fail_tokens, self.calls, self.memos = fail, fail_tokens, 0, []

    def redraw(self, image, memo=None):
        self.calls += 1
        self.memos.append(memo)
        with meter.labeled("redraw"):
            if self.fail is not None:
                meter.add(self.model, self.fail.kind, 7, input_tokens=self.fail_tokens)
                raise self.fail
            meter.add(self.model, "ok", 1500, input_tokens=600, output_tokens=1300, thinking_tokens=200,
                      image_output_tokens=1120)
        return ImageResult(image=image, mime_type="image/png", model=self.model, input_tokens=600,
                           output_tokens=1300, thinking_tokens=200, image_output_tokens=1120, latency_ms=1500)


class SpyRedrawer(MeteredRedrawer):
    """AI에 실제로 어떤 그림이 갔는지 기록한다."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.images = []

    def redraw(self, image, memo=None):
        self.images.append(image)
        return super().redraw(image, memo)


class OpenApiTest(unittest.TestCase):
    def test_routes(self):
        paths = create_app(Settings()).openapi()["paths"]
        base = "/problems/{pid}/figures/{fid}/redraw"
        for p in (base, base + "/apply", base + "/undo", base + "/usage"):
            self.assertIn(p, paths)

    def test_fake_redrawer_returns_original_without_tokens(self):
        png = make_png()
        r = FakeRedrawer().redraw(png, "memo")
        self.assertEqual((r.image, r.mime_type, r.output_tokens), (png, "image/png", 0))


@unittest.skipUnless(TEST_URL, "SHEET_FORGE_TEST_DATABASE_URL 없음 (DB 통합 테스트 건너뜀)")
class FlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from alembic import command
        from alembic.config import Config
        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "migrations"))
        with mock.patch.dict(os.environ, {"SHEET_FORGE_DATABASE_URL": TEST_URL}):
            command.upgrade(cfg, "head")
        cls.db = Database(TEST_URL, "", 2, 3)

    @classmethod
    def tearDownClass(cls):
        cls.db.dispose()

    def setUp(self):
        with self.db.session() as s:
            s.execute(text("TRUNCATE jobs, problems, read_usage, redraw_usage, segments, pages, exams, usage_events CASCADE"))
            s.commit()
        self.store = MemoryImageStore()
        self.c = self._client()

    def _client(self, owner="o1", **kw):
        return TestClient(create_app(Settings(database_url=TEST_URL, default_owner_id=owner, **kw), store=self.store))

    def _work(self, redrawer=None):
        self.assertTrue(run_once(self.db, self.store, FakePageProcessor(), recognizer=FakeRecognizer(),
                                 cleaner=FakeFigureCleaner(), redrawer=redrawer or FakeRedrawer()))

    def _ready_figure(self):
        """문제 1개를 읽고 그림 1개를 정리까지 마친 상태. (exam_id, pid, fid)"""
        exam = self.c.post("/exams", json={}).json()
        r = self.c.post(f"/exams/{exam['id']}/pages", files=[("files", ("p.png", make_png(), "image/png"))])
        self.assertEqual(r.status_code, 202, r.text)
        page_id = r.json()["items"][0]["id"]
        self._work()
        seg = self.c.get(f"/pages/{page_id}").json()["segments"][0]
        self.assertEqual(self.c.patch(f"/pages/{page_id}/segments/{seg['id']}", json={"marked": True}).status_code, 200)
        self.assertEqual(self.c.post(f"/exams/{exam['id']}/read").status_code, 202)
        self._work()
        pid = self.c.get(f"/exams/{exam['id']}/problems").json()["items"][0]["problem_id"]
        r = self.c.post(f"/problems/{pid}/figures", json={"bbox": [0.1, 0.1, 0.5, 0.5]})
        self.assertEqual(r.status_code, 202, r.text)
        self._work()
        fig = self._fig(pid)
        self.assertEqual(fig["state"], "ready")
        return exam["id"], pid, fig["id"]

    def _fig(self, pid):
        figs = self.c.get(f"/problems/{pid}").json()["content"]["figures"]
        return figs[0]

    def _url(self, pid, fid, tail=""):
        return FIG.format(pid=pid, fid=fid) + "/redraw" + tail

    def test_preview_apply_undo_and_tokens(self):
        exam_id, pid, fid = self._ready_figure()
        before = self._fig(pid)
        r = self.c.post(self._url(pid, fid), json={"memo": "  부채꼴  ODB가\n색칠 영역 "})
        self.assertEqual(r.status_code, 202, r.text)
        self.assertEqual(r.json()["poll_after_ms"], 2000)
        rd = r.json()["content"]["figures"][0]["redraw"]
        self.assertEqual((rd["state"], rd["memo"]), ("running", "부채꼴 ODB가 색칠 영역"))
        self.assertEqual(self.c.post(self._url(pid, fid), json={}).status_code, 409)   # 만드는 중에는 한 번 더 못 누른다
        bot = MeteredRedrawer()
        self._work(bot)
        self.assertEqual((bot.calls, bot.memos), (1, ["부채꼴 ODB가 색칠 영역"]))
        view = self.c.get(f"/problems/{pid}").json()
        self.assertIsNone(view["poll_after_ms"])
        rd = view["content"]["figures"][0]["redraw"]
        self.assertEqual(rd["state"], "preview")
        self.assertEqual(rd["source_ref"], before["raw_ref"] if before.get("use") == "raw"
                         else (before["clean_ref"] or before["raw_ref"]))   # AI에 보낸 그림 = 화면에 보이던 그림
        self.assertEqual((rd["usage"]["total_tokens"], rd["usage"]["image_output_tokens"]), (2100, 1120))
        self.assertIsNotNone(self.store.get(rd["preview_ref"]))
        self.assertEqual(self.c.get(f"/images/{rd['preview_ref']}").status_code, 200)   # 미리보기는 본인만 열린다
        self.assertEqual(self._fig(pid)["clean_ref"], before["clean_ref"])   # 적용 전에는 그림이 그대로다
        # 적용
        r = self.c.post(self._url(pid, fid, "/apply"))
        self.assertEqual(r.status_code, 200, r.text)
        fig = r.json()["content"]["figures"][0]
        self.assertEqual((fig["clean_ref"], fig["redrawn"], fig["erased"], fig["use"], fig["redraw"]["state"]),
                         (rd["preview_ref"], True, True, "clean", "applied"))
        self.assertIsNone(fig["redraw"]["preview_ref"])
        self.assertEqual(fig["raw_ref"], before["raw_ref"])   # 원본은 그대로
        self.assertEqual(self.c.post(self._url(pid, fid, "/apply")).status_code, 409)   # 두 번 적용할 수 없다
        # 되돌리기
        r = self.c.post(self._url(pid, fid, "/undo"))
        self.assertEqual(r.status_code, 200, r.text)
        fig = r.json()["content"]["figures"][0]
        self.assertEqual((fig["clean_ref"], fig["redrawn"], fig["erased"], fig.get("redraw")),
                         (before["clean_ref"], False, False, None))
        self.assertIsNone(self.store.get(rd["preview_ref"]))   # 복원 파일은 치워진다
        self.assertEqual(self.c.post(self._url(pid, fid, "/undo")).status_code, 200)   # 복원한 그림이 아니면 아무 일도 없다
        # 생성별 토큰과 시험지 합계가 같은 값을 말한다
        u = self.c.get(self._url(pid, fid, "/usage")).json()
        self.assertEqual(len(u["calls"]), 1)
        self.assertEqual((u["calls"][0]["total_tokens"], u["calls"][0]["image_output_tokens"], u["calls"][0]["status"]),
                         (2100, 1120, "ok"))
        self.assertEqual((u["total"]["calls"], u["total"]["total_tokens"]), (1, 2100))
        exam = self.c.get(f"/exams/{exam_id}/usage").json()
        self.assertEqual([(m["call"], m["model"], m["total_tokens"]) for m in exam["by_model"] if m["call"] == "redraw"],
                         [("redraw", "img-m", 2100)])
        self.assertEqual(self._client("o2").get(self._url(pid, fid, "/usage")).status_code, 404)

    def _erase_png(self, pid) -> bytes:
        """지금 화면에 보이는 그림에서 한 점을 지운 PNG(낙서 지우개가 올리는 모양)."""
        fig = self._fig(pid)
        base = fig["raw_ref"] if fig.get("use") == "raw" else (fig["clean_ref"] or fig["raw_ref"])
        im = Image.open(io.BytesIO(self.store.get(base)[0])).convert("L")
        im.putpixel((0, 0), 0)
        out = io.BytesIO()
        im.save(out, "PNG")
        return out.getvalue()

    def _erase(self, pid, fid) -> str:
        r = self.c.put(FIG.format(pid=pid, fid=fid) + "/erased", files={"image": ("e.png", self._erase_png(pid), "image/png")})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["content"]["figures"][0]["clean_ref"]

    def test_sends_edited_figure_and_undo_returns_to_it(self):
        _, pid, fid = self._ready_figure()
        raw = self._fig(pid)["raw_ref"]
        erased = self._erase(pid, fid)
        self.assertNotEqual(erased, raw)
        pv = self.c.get(self._url(pid, fid, "/prompt")).json()
        self.assertEqual(pv["image"]["ref"], erased)   # 미리 보기도 편집본 기준
        r = self.c.post(self._url(pid, fid), json={})
        self.assertEqual(r.json()["content"]["figures"][0]["redraw"]["source_ref"], erased)
        bot = SpyRedrawer()
        self._work(bot)
        self.assertEqual(bot.images, [self.store.get(erased)[0]])   # 원본이 아니라 지우개를 반영한 그림이 갔다
        self.assertNotEqual(bot.images[0], self.store.get(raw)[0])
        self.assertEqual(self._fig(pid)["redraw"]["source_ref"], erased)
        r = self.c.post(self._url(pid, fid, "/apply"))
        self.assertEqual(r.status_code, 200, r.text)
        fig = r.json()["content"]["figures"][0]
        ai = fig["clean_ref"]
        self.assertNotEqual(ai, erased)
        self.assertEqual(fig["redraw"]["source_ref"], erased)
        self.assertIsNotNone(self.store.get(erased))   # 되돌리려고 남겨 둔다
        self.assertEqual(self.c.get(f"/images/{erased}").status_code, 200)   # "AI에 보낸 그림"을 볼 수 있다
        r = self.c.post(self._url(pid, fid))   # AI가 그린 그림을 다시 AI에 보내지 않는다
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "REDRAW_APPLIED"))
        self.assertIn("REDRAW_APPLIED", self.c.get(self._url(pid, fid, "/prompt")).json()["blockers"])
        # 되돌리기: 지우개 작업이 남은 편집본으로 돌아온다
        r = self.c.post(self._url(pid, fid, "/undo"))
        self.assertEqual(r.status_code, 200, r.text)
        fig = r.json()["content"]["figures"][0]
        self.assertEqual((fig["clean_ref"], fig["erased"], fig["redrawn"], fig["use"], fig.get("redraw")),
                         (erased, True, False, "clean", None))
        self.assertIsNone(self.store.get(ai))   # AI 결과는 치워진다
        self.assertIsNotNone(self.store.get(erased))
        self.assertEqual(self.c.post(self._url(pid, fid), json={}).status_code, 202)   # 되돌린 뒤에는 다시 만들 수 있다

    def test_new_edit_after_apply_drops_the_kept_edit(self):
        _, pid, fid = self._ready_figure()
        erased = self._erase(pid, fid)
        self.c.post(self._url(pid, fid), json={})
        self._work(SpyRedrawer())
        ai = self.c.post(self._url(pid, fid, "/apply")).json()["content"]["figures"][0]["clean_ref"]
        r = self.c.put(FIG.format(pid=pid, fid=fid) + "/clean-level", json={"level": 1, "color": "keep"})
        self.assertEqual(r.status_code, 200, r.text)   # 되돌릴 수 없게 되는 때 파일을 함께 치운다
        self.assertIsNone(self.store.get(erased))
        self.assertIsNone(self.store.get(ai))

    def test_edits_blocked_while_running_and_stale_preview_is_refused(self):
        _, pid, fid = self._ready_figure()
        png = self._erase_png(pid)
        self.c.post(self._url(pid, fid), json={})
        base = FIG.format(pid=pid, fid=fid)
        calls = [self.c.put(base + "/clean-level", json={"level": 1, "color": "keep"}),
                 self.c.put(base + "/erased", files={"image": ("e.png", png, "image/png")}),
                 self.c.delete(base + "/erased")]
        self.assertEqual([(r.status_code, r.json()["error"]["code"]) for r in calls], [(409, "REDRAW_BUSY")] * 3)
        self._work(SpyRedrawer())
        # 미리보기가 있는 동안에는 고칠 수 있지만, 고친 뒤에는 그 미리보기를 적용할 수 없다
        r = self.c.put(base + "/clean-level", json={"level": 1, "color": "keep"})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.c.post(self._url(pid, fid, "/apply"))
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "REDRAW_STALE"))
        self.assertEqual(self.c.post(self._url(pid, fid), json={}).status_code, 202)   # 다시 만들면 된다

    def test_failure_is_final_keeps_tokens_and_can_retry_by_hand(self):
        _, pid, fid = self._ready_figure()
        self.assertEqual(self.c.post(self._url(pid, fid), json={}).status_code, 202)
        bot = MeteredRedrawer(fail=LlmError("blocked", detail="IMAGE_SAFETY"))
        self._work(bot)
        self.assertFalse(run_once(self.db, self.store, FakePageProcessor(), recognizer=FakeRecognizer(),
                                  cleaner=FakeFigureCleaner(), redrawer=bot))   # 자동으로 다시 하지 않는다
        self.assertEqual(bot.calls, 1)
        rd = self._fig(pid)["redraw"]
        self.assertEqual((rd["state"], rd["error"]["code"], rd["error"]["detail"]), ("failed", "llm_blocked", "IMAGE_SAFETY"))
        u = self.c.get(self._url(pid, fid, "/usage")).json()
        self.assertEqual([(c["status"], c["total_tokens"]) for c in u["calls"]], [("blocked", 100)])
        self.assertEqual(self.c.post(self._url(pid, fid, "/apply")).status_code, 409)
        self.assertEqual(self.c.post(self._url(pid, fid), json={}).status_code, 202)   # 선생님이 직접 다시 누르면 된다
        self._work(MeteredRedrawer())
        self.assertEqual(self._fig(pid)["redraw"]["state"], "preview")
        self.assertEqual(len(self.c.get(self._url(pid, fid, "/usage")).json()["calls"]), 2)

    def test_discard_and_cancel(self):
        _, pid, fid = self._ready_figure()
        self.c.post(self._url(pid, fid), json={})
        self._work(MeteredRedrawer())
        ref = self._fig(pid)["redraw"]["preview_ref"]
        r = self.c.delete(self._url(pid, fid))
        self.assertEqual((r.status_code, r.json()["content"]["figures"][0].get("redraw")), (200, None))
        self.assertIsNone(self.store.get(ref))
        # 작업자가 잡기 전에 취소하면 모델을 부르지 않고, 하루 한도도 돌려준다
        self.c.post(self._url(pid, fid), json={})
        self.assertEqual(self.c.get("/usage/today").json()["redraw"]["used"], 2)
        self.assertEqual(self.c.delete(self._url(pid, fid)).status_code, 200)
        bot = MeteredRedrawer()
        self._work(bot)
        self.assertEqual(bot.calls, 0)
        self.assertIsNone(self._fig(pid).get("redraw"))
        self.assertEqual(len(self.c.get(self._url(pid, fid, "/usage")).json()["calls"]), 1)
        self.assertEqual(self.c.get("/usage/today").json()["redraw"]["used"], 1)

    def test_figure_changes_drop_redraw(self):
        _, pid, fid = self._ready_figure()
        self.c.post(self._url(pid, fid), json={})
        self._work(MeteredRedrawer())
        self.c.post(self._url(pid, fid, "/apply"))
        applied = self._fig(pid)["clean_ref"]
        # 정리 세기를 바꾸면 복원 결과는 빠지고 파일도 치워진다
        r = self.c.put(FIG.format(pid=pid, fid=fid) + "/clean-level", json={"level": 1, "color": "keep"})
        self.assertEqual(r.status_code, 200, r.text)
        fig = r.json()["content"]["figures"][0]
        self.assertEqual((fig["redrawn"], fig["erased"], fig.get("redraw")), (False, False, None))
        self.assertIsNone(self.store.get(applied))

    def test_validation_and_ownership(self):
        _, pid, fid = self._ready_figure()
        self.assertEqual(self.c.post(self._url(pid, fid), json={"memo": "가" * 301}).status_code, 422)
        # 칩의 빈칸(___)을 안 채운 메모는 과금 전에 막는다
        today_before = self.c.get("/usage/today").json()["redraw"]["remaining"]
        r = self.c.post(self._url(pid, fid), json={"memo": "___가 색칠된 영역이야."})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (422, "REQUEST_INVALID"))
        self.assertEqual(self.c.get("/usage/today").json()["redraw"]["remaining"], today_before)
        self.assertEqual(self.c.post(self._url(pid, "fig_missing"), json={}).status_code, 404)
        other = self._client("o2")
        self.assertEqual(other.post(self._url(pid, fid), json={}).status_code, 404)
        self.assertEqual(other.delete(self._url(pid, fid)).status_code, 404)


    def test_daily_limit_header_and_refund_rules(self):
        _, pid, fid = self._ready_figure()
        c = self._client(daily_redraw_limit=2)
        r = c.post(self._url(pid, fid), json={})
        self.assertEqual((r.status_code, r.headers["X-Redraw-Remaining"]), (202, "1"))
        self._work(MeteredRedrawer(fail=LlmError("rate_limit"), fail_tokens=0))   # 공급자가 받기 전에 거절: 돌려준다
        self.assertEqual(c.get("/usage/today").json()["redraw"]["used"], 0)
        c.post(self._url(pid, fid), json={})
        self._work(MeteredRedrawer(fail=LlmError("blocked")))      # 토큰을 썼을 수 있는 실패: 돌려주지 않는다
        c.post(self._url(pid, fid), json={})
        self._work(MeteredRedrawer())
        today = c.get("/usage/today").json()
        self.assertEqual((today["redraw"]["used"], today["redraw"]["remaining"]), (2, 0))
        r = c.post(self._url(pid, fid), json={})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (429, "REDRAW_LIMIT"))
        self.assertEqual(self._fig(pid)["redraw"]["state"], "preview")   # 막힌 요청은 미리보기를 건드리지 않는다
        self.assertEqual(self._client(daily_redraw_limit=0).post(self._url(pid, fid), json={}).status_code, 429)

    def test_costs_estimate_and_exam_comparison(self):
        exam_id, pid, fid = self._ready_figure()
        c = self._client(model_prices="img-m=2/12/120")
        est = c.get("/usage/today").json()["redraw"]["estimate"]
        self.assertEqual(est["basis"], "default")
        c.post(self._url(pid, fid), json={})
        self._work(MeteredRedrawer())
        u = c.get(self._url(pid, fid, "/usage")).json()
        # 600*2 + (1300-1120+200)*12 + 1120*120 = 1200 + 4560 + 134400 → $0.14016
        self.assertAlmostEqual(u["calls"][0]["cost_usd"], 0.14016)
        self.assertAlmostEqual(u["total"]["cost_usd"], 0.14016)
        exam = c.get(f"/exams/{exam_id}/usage").json()
        self.assertAlmostEqual(exam["total"]["cost_usd"], 0.14016)
        cmp_ = c.get("/usage/exams", params={"days": 1}).json()
        self.assertEqual([e["exam_id"] for e in cmp_["exams"]], [exam_id])
        self.assertEqual((cmp_["exams"][0]["state"], cmp_["exams"][0]["page_count"]), ("active", 1))
        self.assertAlmostEqual(cmp_["total"]["cost_usd"], 0.14016)
        prices = c.get("/usage/prices").json()
        self.assertIn("img-m", [p["model"] for p in prices["prices"]])
        self.assertIsNone(prices["config_error"])
        self.assertIsNotNone(self._client(model_prices="broken").get("/usage/prices").json()["config_error"])
        self.assertEqual(c.get("/usage/exams", params={"days": 0}).status_code, 422)


    def test_prompt_preview_ledger_and_csv(self):
        exam_id, pid, fid = self._ready_figure()
        r = self.c.get(self._url(pid, fid, "/prompt"), params={"memo": " 부채꼴\n색칠 "})
        self.assertEqual(r.status_code, 200, r.text)
        pv = r.json()
        self.assertEqual((pv["memo"], pv["would_bill"], pv["can_request"], pv["engine"]), ("부채꼴 색칠", False, True, "fake"))
        self.assertTrue(pv["prompt"].endswith("선생님 메모: 부채꼴 색칠"))
        self.assertGreater(pv["image"]["width"], 0)   # 보낼 원본 그림의 크기
        self.assertEqual(self.c.get("/usage/today").json()["redraw"]["used"], 0)   # 미리 보기는 한도를 쓰지 않는다
        self.assertEqual(self.c.get(self._url(pid, fid, "/prompt"), params={"memo": "가" * 301}).status_code, 422)
        self.assertEqual(self._client("o2").get(self._url(pid, fid, "/prompt")).status_code, 404)
        self.c.post(self._url(pid, fid), json={})
        self.assertEqual(self.c.get(self._url(pid, fid, "/prompt")).json()["blockers"], ["REDRAW_BUSY"])
        self._work(MeteredRedrawer())
        led = self.c.get("/usage/events", params={"call": "redraw", "limit": 1}).json()
        self.assertEqual([(i["call"], i["model"], i["total_tokens"], i["exam_id"]) for i in led["items"]],
                         [("redraw", "img-m", 2100, exam_id)])
        self.assertEqual((led["next_cursor"], led["total"]["calls"]), (None, 1))
        self.assertEqual(self._client("o2").get("/usage/events").json()["items"], [])
        csv_ = self.c.get("/usage/events.csv", params={"call": "redraw"})
        self.assertEqual((csv_.status_code, csv_.headers["X-Usage-Truncated"]), (200, "false"))
        text_ = csv_.content.decode("utf-8")
        self.assertTrue(text_.startswith("\ufeffid,created_at,"))
        self.assertEqual(len(text_.strip().splitlines()), 2)
        cut = self._client(max_usage_csv_rows=0).get("/usage/events.csv")
        self.assertEqual(cut.headers["X-Usage-Truncated"], "true")


if __name__ == "__main__":
    unittest.main()
