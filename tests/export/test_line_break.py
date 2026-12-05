"""본문 문단 안의 줄바꿈(\\n)은 한글 강제 줄바꿈(<hp:lineBreak/>)으로 나간다."""
import unittest

from app.export.hwpx.builders import LINE_BREAK, build_problem_paragraphs
from app.export.hwpx.report import ExportReport
from app.export.hwpx.section import paragraph_xml


def T(v):
    return {"t": "text", "v": v}


def build(*paras):
    p = {"id": "p1", "content": {"stem": [{"type": "paragraph", "inlines": i} for i in paras],
                                 "choices": None, "figures": []}}
    return build_problem_paragraphs(p, "01", ExportReport(), sub_blank_lines=0)


class LineBreakTest(unittest.TestCase):
    def test_newline_becomes_line_break_part(self):
        s = build([T("앞 줄 \n 뒷 줄")])[1]
        self.assertEqual(s.parts, ["앞 줄", LINE_BREAK, "뒷 줄"])

    def test_edge_and_double_breaks_dropped(self):
        s = build([T("\n앞\n\n뒤\n")])[1]
        self.assertEqual(s.parts, ["앞", LINE_BREAK, "뒤"])

    def test_xml_has_line_break_inside_t(self):
        s = build([T("앞\n뒤")])[1]
        self.assertIn("<hp:t>앞<hp:lineBreak/>뒤</hp:t>", paragraph_xml(1, 0, s.parts))

    def test_list_item_keeps_inner_break(self):
        specs = build([T("(i) 첫째\n이어서")], [T("(ii) 둘째")])
        items = [s for s in specs if s.list_kind]
        self.assertEqual(items[0].parts, ["첫째", LINE_BREAK, "이어서"])


if __name__ == "__main__":
    unittest.main()
