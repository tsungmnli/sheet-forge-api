"""그림·상자 캡션: 저장 검사(clean_caption·merge_figures·normalize_block)와 내보내기 배치(_put_with_caption)."""
import unittest

from app.api.problems.problem_logic import merge_figures
from app.api.problems.stem_blocks import normalize_block
from app.export.hwpx.builders import ParagraphSpec, _caption_spec, _put_with_caption
from app.export.hwpx.report import ExportReport


class Bad(Exception):
    pass


def bad(msg):
    return Bad(msg)


def cap(text="(단위: 회)"):
    return [{"t": "text", "v": text}]


STORED = [{"id": "f1", "raw_ref": "r", "clean_ref": "c", "use": "clean", "placement": "after_stem", "width_mm": 60}]


class FigureCaptionStore(unittest.TestCase):
    def test_set_caption_pos_align(self):
        out = merge_figures([{"id": "f1", "caption": cap(), "caption_pos": "top", "caption_align": "right"}], STORED)[0]
        self.assertEqual((out["caption"], out["caption_pos"], out["caption_align"]), (cap(), "top", "right"))

    def test_pos_only_keeps_caption(self):
        first = merge_figures([{"id": "f1", "caption": cap()}], STORED)
        out = merge_figures([{"id": "f1", "caption_pos": "bottom"}], first)[0]
        self.assertEqual(out["caption"], cap())
        self.assertEqual(out["caption_pos"], "bottom")

    def test_empty_caption_clears_all(self):
        first = merge_figures([{"id": "f1", "caption": cap(), "caption_pos": "top"}], STORED)
        out = merge_figures([{"id": "f1", "caption": []}], first)[0]
        self.assertTrue(all(k not in out for k in ("caption", "caption_pos", "caption_align")))

    def test_unknown_pos_is_dropped(self):
        out = merge_figures([{"id": "f1", "caption": cap(), "caption_pos": "left"}], STORED)[0]
        self.assertNotIn("caption_pos", out)

    def test_untouched_when_not_sent(self):
        first = merge_figures([{"id": "f1", "caption": cap()}], STORED)
        out = merge_figures([{"id": "f1", "width_mm": 70}], first)[0]
        self.assertEqual(out["caption"], cap())


class BoxCaptionStore(unittest.TestCase):
    def box(self, **kw):
        return normalize_block({"type": "box", "title": "<보기>", "paragraphs": [{"inlines": []}], **kw}, bad)

    def test_keeps_valid(self):
        b = self.box(caption=cap(), caption_pos="bottom", caption_align="center")
        self.assertEqual((b["caption"], b["caption_pos"], b["caption_align"]), (cap(), "bottom", "center"))

    def test_empty_caption_removes_fields(self):
        b = self.box(caption=[], caption_pos="top")
        self.assertTrue(all(k not in b for k in ("caption", "caption_pos", "caption_align")))

    def test_bad_inline_shape_rejected(self):
        with self.assertRaises(Bad):
            self.box(caption=["글"])


class CaptionExport(unittest.TestCase):
    def spec(self, holder, default_pos="bottom", default_align="center"):
        return _caption_spec(holder, "p1", ExportReport(), float("inf"), "x", default_pos, default_align)

    def test_defaults_and_choices(self):
        c, pos = self.spec({"caption": cap()})
        self.assertEqual((pos, c.align, c.role), ("bottom", "CENTER", "caption"))
        c, pos = self.spec({"caption": cap(), "caption_pos": "top", "caption_align": "right"})
        self.assertEqual((pos, c.align), ("top", "RIGHT"))

    def test_no_caption(self):
        self.assertEqual(self.spec({}), (None, ""))
        self.assertEqual(self.spec({"caption": []}), (None, ""))

    def test_order_bottom_and_top(self):
        for pos, order in (("bottom", ["obj", "caption"]), ("top", ["caption", "obj"])):
            obj = ParagraphSpec(["그림"], role="figure")
            c, _ = self.spec({"caption": cap()})
            specs = []
            _put_with_caption(specs, obj, c, pos)
            self.assertEqual([("obj" if s is obj else "caption") for s in specs], order)

    def test_top_caption_takes_gap(self):
        obj = ParagraphSpec(["상자"], role="box", gap_em=0.5)
        c, _ = self.spec({"caption": cap()})
        specs = []
        _put_with_caption(specs, obj, c, "top")
        self.assertEqual((specs[0].gap_em, obj.gap_em), (0.5, 0))


if __name__ == "__main__":
    unittest.main()
