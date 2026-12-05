"""비용 계산·시험지 비교 합산(순수 함수). DB 없이 돈다."""
import io
import unittest

from PIL import Image

from app.api.usage import pricing
from app.api.core.settings import Settings
from app.api.usage.usage_summary import build_exam_comparison, build_exam_usage
from app.recognition import meter
from app.recognition.factory import build_redrawer
from app.recognition.fake import FakeRedrawer
from app.recognition.ports import LlmError


def row(exam_id, call="read", model="m1", status="ok", calls=1, inp=1000, out=100, think=0, img=0, last="2026-11-29T01:00:00Z"):
    return {"exam_id": exam_id, "page_id": None, "call": call, "model": model, "status": status, "calls": calls,
            "input_tokens": inp, "output_tokens": out, "thinking_tokens": think, "image_output_tokens": img,
            "latency_ms": 5, "last_at": last}


PRICES = {"m1": pricing.Price(1.0, 10.0, None), "img": pricing.Price(2.0, 12.0, 120.0)}
PRICE = pricing.pricer(PRICES)


class PricingTest(unittest.TestCase):
    def test_parse_and_override(self):
        p = pricing.load_prices("a=0.1/0.4; gemini-3-pro-image=3/13/130 ;")
        self.assertEqual((p["a"].input, p["a"].output, p["a"].image_output, p["a"].source), (0.1, 0.4, None, "env"))
        self.assertEqual(p["gemini-3-pro-image"].image_output, 130)   # 환경 변수가 코드 기본값을 이긴다
        for bad in ("a", "a=1", "a=1/x", "=1/2", "a=1/2/3/4", "a=-1/2"):
            with self.assertRaises(ValueError):
                pricing.parse_prices(bad)

    def test_cost_splits_image_and_thinking(self):
        r = {"input_tokens": 600, "output_tokens": 1300, "thinking_tokens": 200, "image_output_tokens": 1120}
        self.assertAlmostEqual(pricing.cost_of(r, PRICES["img"]), (600 * 2 + 380 * 12 + 1120 * 120) / 1e6)
        self.assertAlmostEqual(pricing.cost_of(r, PRICES["m1"]), (600 * 1 + 1500 * 10) / 1e6)  # 이미지 단가 없으면 출력 단가
        self.assertIsNone(pricing.cost_of(r, None))

    def test_default_estimate_is_priced(self):
        self.assertGreater(pricing.cost_of(pricing.DEFAULT_REDRAW_TOKENS, pricing.DEFAULT_PRICES["gemini-3-pro-image"]), 0)


class CostInSummaryTest(unittest.TestCase):
    def test_unpriced_calls_are_counted_not_zeroed(self):
        out = build_exam_usage("e", [], [row("e", model="m1"), row("e", model="unknown", calls=3)], PRICE)
        self.assertAlmostEqual(out["total"]["cost_usd"], (1000 + 1000) / 1e6)
        self.assertEqual(out["total"]["unpriced_calls"], 3)

    def test_without_price_everything_is_unpriced(self):
        out = build_exam_usage("e", [], [row("e", calls=2)])
        self.assertEqual((out["total"]["cost_usd"], out["total"]["unpriced_calls"]), (0.0, 2))


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        self.rows = [row("a", inp=1000), row("b", call="redraw", model="img", inp=600, out=1300, img=1120),
                     row("c", inp=10, last="2026-11-29T05:00:00Z"), row(None, inp=5)]
        self.meta = {"a": {"title": "A", "student": "s", "state": "active", "page_count": 2},
                     "b": {"title": "B", "student": "", "state": "trash", "page_count": 0}}

    def test_sorted_by_cost_and_totals_add_up(self):
        out = build_exam_comparison(self.rows, self.meta, PRICE, "cost", 2)
        self.assertEqual([e["exam_id"] for e in out["exams"]], ["b", "a"])
        self.assertEqual((out["others"]["exam_count"], out["exams"][0]["state"]), (1, "trash"))
        for key in ("total_tokens", "calls"):
            self.assertEqual(out["total"][key], sum(e["total"][key] for e in out["exams"])
                             + out["others"]["total"][key] + out["unassigned"][key])
        self.assertAlmostEqual(out["exams"][1]["cost_per_page_usd"], out["exams"][1]["total"]["cost_usd"] / 2)
        self.assertIsNone(out["exams"][0]["cost_per_page_usd"])   # 사진이 없으면 나누지 않는다

    def test_purged_exam_and_recent_sort(self):
        out = build_exam_comparison(self.rows, self.meta, PRICE, "recent", 50)
        self.assertEqual(out["exams"][0]["exam_id"], "c")
        self.assertEqual((out["exams"][0]["state"], out["exams"][0]["title"]), ("purged", None))

    def test_empty(self):
        out = build_exam_comparison([], {}, PRICE)
        self.assertEqual((out["exams"], out["total"]["calls"], out["others"]["exam_count"]), ([], 0, 0))



def png(w=40, h=30):
    out = io.BytesIO()
    Image.new("RGB", (w, h), (255, 255, 255)).save(out, "PNG")
    return out.getvalue()


class FakeRedrawerTest(unittest.TestCase):
    def test_marked_keeps_size_and_differs(self):
        src = png()
        r = FakeRedrawer(mark=True).redraw(src)
        with Image.open(io.BytesIO(r.image)) as im:
            self.assertEqual((im.size, r.mime_type), ((40, 30), "image/png"))
        self.assertNotEqual(r.image, src)

    def test_tokens_are_metered_as_fake(self):
        with meter.collect() as calls:
            r = FakeRedrawer(tokens=True).redraw(png())
        self.assertEqual([(c["call"], c["model"], c["status"], c["image_output_tokens"]) for c in calls],
                         [("redraw", "fake", "ok", 1120)])
        self.assertEqual(r.image_output_tokens, 1120)

    def test_fail_raises_kind_and_meters_zero_tokens(self):
        with meter.collect() as calls, self.assertRaises(LlmError) as ctx:
            FakeRedrawer(fail="blocked").redraw(png())
        self.assertEqual((ctx.exception.kind, calls[0]["status"], calls[0]["input_tokens"]), ("blocked", "blocked", 0))

    def test_factory_figure_engine_overrides(self):
        bot = build_redrawer(Settings(recognition_engine="real", figure_engine="fake", fake_redraw_delay_ms=5))
        self.assertEqual((type(bot).__name__, bot.delay_ms, bot.mark), ("FakeRedrawer", 5, True))
        with self.assertRaises(SystemExit):
            build_redrawer(Settings(figure_engine="nope"))


class RecordedCostTest(unittest.TestCase):
    """기록할 때 저장한 비용이 지금 단가보다 우선한다(단가가 바뀌어도 과거 비용이 그대로)."""
    ONE = {"model": "m1", "input_tokens": 1_000_000, "output_tokens": 0, "thinking_tokens": 0, "image_output_tokens": 0}

    def test_single_call_uses_recorded_cost_first(self):
        self.assertEqual(PRICE({**self.ONE, "recorded_cost": 0.5}), 0.5)
        self.assertEqual(PRICE({**self.ONE, "recorded_cost": None}), 1.0)   # 저장값이 없으면 지금 단가
        self.assertIsNone(PRICE({**self.ONE, "model": "nope", "recorded_cost": None}))

    def test_grouped_row_adds_open_calls_at_current_price(self):
        agg = {"model": "m1", "recorded_cost": 0.5, "open_calls": 1, "open_input_tokens": 1_000_000,
               "open_output_tokens": 0, "open_thinking_tokens": 0, "open_image_output_tokens": 0}
        self.assertAlmostEqual(PRICE(agg), 1.5)
        self.assertEqual(PRICE({**agg, "open_calls": 0}), 0.5)
        self.assertEqual(PRICE({**agg, "model": "nope"}), 0.5)          # 저장값만 센다
        self.assertIsNone(PRICE({**agg, "model": "nope", "recorded_cost": None}))

    def test_record_usage_stores_cost_at_record_time(self):
        from app.recognition import usage

        class FakeSession:
            def __init__(self):
                self.rows = []

            def add(self, r):
                self.rows.append(r)

        s = FakeSession()
        usage.set_pricer(PRICE)
        try:
            usage.record_usage(s, "o1", "problem_read", "t1", [
                {"call": "read", "model": "m1", "input_tokens": 1_000_000},
                {"call": "read", "model": "nope", "input_tokens": 5}])
        finally:
            usage.set_pricer(None)
        self.assertEqual([r.cost_usd for r in s.rows], [1.0, None])


if __name__ == "__main__":
    unittest.main()
