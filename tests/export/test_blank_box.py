"""빈칸((가) 등)은 BOX 수식으로 낸다: 분자·분모 안은 BOX{~(가)~}, 단독은 BOX{~~(가)~~}. 제목 상자 본문은 위 여백을 키우고 TOP 정렬."""
import io
import re
import unittest
import zipfile

from app.export.hwpx import ExportMeta, ExportRequest, export_hwpx
from app.export.hwpx import box_geometry as bg
from app.export.hwpx.validate import validate_package

META = ExportMeta("테스트", "2026-11-18T00:00:00Z")


def t(v):
    return {"t": "text", "v": v}


def m(latex):
    return {"t": "math", "latex": latex}


def b(v):
    return {"t": "blank", "v": v}


def proof(*lines):
    return {"id": "p1", "status": "confirmed", "content": {
        "stem": [{"type": "box", "title": "< 증 명 >", "paragraphs": [{"inlines": list(x)} for x in lines]}],
        "choices": {"items": [[m("1")], [m("2")]]}}}


def export(problem):
    r = export_hwpx(ExportRequest([problem], {"columns": {"count": 2, "gap_mm": None}}, META))
    assert validate_package(r.hwpx_bytes) == []
    xml = zipfile.ZipFile(io.BytesIO(r.hwpx_bytes)).read("Contents/section0.xml").decode()
    return r, xml, re.findall(r"<hp:script>(.*?)</hp:script>", xml)


class BlankBox(unittest.TestCase):
    def test_numerator_and_denominator_use_single_tilde(self):
        _, xml, eq = export(proof([m(r"=\frac{a^2+\square}{3abc}"), b("(가)")], [m(r"=\frac{x}{\square}"), t(" 이다."), b("(나)")]))
        self.assertTrue(any("BOX{~(가)~}" in s and "□" not in s for s in eq), eq)
        self.assertTrue(any("BOX{~(나)~}" in s and "□" not in s for s in eq), eq)
        self.assertNotIn("사각형입니다", xml)           # 따로 얹는 네모(hp:rect)는 더 이상 없다

    def test_standalone_blank_uses_double_tilde(self):
        _, xml, eq = export(proof([t("답은 "), b("(다)"), t(" 이다.")]))
        self.assertIn("BOX{~~(다)~~}", eq)
        self.assertNotIn("사각형입니다", xml)

    def test_count_mismatch_keeps_placeholder_and_warns(self):
        r, _, eq = export(proof([m(r"\frac{\square}{\square}"), b("(가)")]))
        self.assertTrue(any("□" in s for s in eq))
        self.assertIn("BOX{~~(가)~~}", eq)
        self.assertIn("BLANK_HOLE_MISMATCH", [i.code for i in r.report.items])

    def test_quadrilateral_square_is_not_a_hole(self):
        _, _, eq = export(proof([m(r"\square ABCD"), t("의 넓이는 "), b("(가)")]))
        self.assertIn("BOX{~~(가)~~}", eq)
        self.assertTrue(any("□" in s for s in eq))


class TitleBoxMargin(unittest.TestCase):
    def test_top_margin_clears_title_and_is_top_aligned(self):
        g = bg.plan_box(25795, "<보기>", [(1, False)], 1000, 160)
        self.assertGreaterEqual(g.text_top, bg.TITLE_TOP_MIN)
        self.assertGreaterEqual(g.text_top, g.title_h // 2 + bg.TITLE_GAP)

    def test_plain_box_keeps_default_margin(self):
        self.assertEqual(bg.plan_box(25795, "", [(1, False)], 1000, 160).text_top, bg.TEXT_MARGIN)

    def test_xml_has_top_margin_and_top_align(self):
        _, xml, _ = export(proof([t("양의 실수")]))
        self.assertRegex(xml, r'vertAlign="TOP"[^>]*>(?:(?!</hp:subList>).)*</hp:subList><hp:textMargin left="283" right="283" top="(\d+)"')
        tops = [int(x) for x in re.findall(r'textMargin left="283" right="283" top="(\d+)"', xml)]
        self.assertTrue(any(x >= bg.TITLE_TOP_MIN for x in tops), tops)


if __name__ == "__main__":
    unittest.main()
