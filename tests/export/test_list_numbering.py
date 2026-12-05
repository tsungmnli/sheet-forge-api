"""목록 번호: (i) 1. 가. 같은 표식을 한글 문단 번호로 바꾸는 규칙(감지·확정·번호 정의)."""
import unittest

from app.export.hwpx.builders import build_problem_paragraphs
from app.export.hwpx.list_marker import detect_list_item
from app.export.hwpx.numbering import numbering_xml
from app.export.hwpx.registry import ParaKey, StyleRegistry
from app.export.hwpx.report import ExportReport


def T(v):
    return {"t": "text", "v": v}


def M(latex):
    return {"t": "math", "latex": latex}


def prob(*paras, pid="p1"):
    return {"id": pid, "content": {"stem": [{"type": "paragraph", "inlines": p} for p in paras],
                                   "choices": None, "figures": []}}


def build(*paras, pid="p1"):
    return build_problem_paragraphs(prob(*paras, pid=pid), "01", ExportReport(), sub_blank_lines=0)


class DetectTest(unittest.TestCase):
    def kind(self, inl):
        c = detect_list_item(inl)
        return c and (c.kind, c.value)

    def test_markers(self):
        self.assertEqual(self.kind([T("(i) 연속이다")]), ("roman_paren", 1))
        self.assertEqual(self.kind([T("1. 다음")]), ("digit_dot", 1))
        self.assertEqual(self.kind([T("가. 조건")]), ("hangul_dot", 1))
        self.assertEqual(self.kind([T("(가) 조건")]), ("hangul_paren", 1))
        self.assertEqual(self.kind([T("① 보기")]), ("circled", 1))

    def test_not_a_marker(self):
        self.assertIsNone(self.kind([T("(i), (ii)에 의하여")]))
        self.assertIsNone(self.kind([T("(가)에 알맞은")]))
        self.assertIsNone(self.kind([T("3.14는 무리수")]))
        self.assertIsNone(self.kind([T("(1) 소문항")]))   # 소문항 번호는 목록이 아니다

    def test_math_marker_becomes_text(self):
        c = detect_list_item([M(r"(\mathrm{ii})"), T(" 값은")])
        self.assertEqual((c.kind, c.value, c.prefix), ("roman_paren", 2, "(ii) "))
        self.assertEqual(c.inlines, [T("값은")])


class ResolveTest(unittest.TestCase):
    def test_two_in_a_row_become_a_list(self):
        specs = build([T("(i) 첫째")], [T("(ii) 둘째")])
        items = [s for s in specs if s.list_kind]
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].parts, ["첫째"])   # 표식은 본문에서 빠진다(한글이 번호를 붙인다)
        self.assertEqual(items[0].list_group, items[1].list_group)

    def test_single_candidate_stays_text(self):
        specs = build([T("(i) 하나뿐")])
        self.assertFalse(any(s.list_kind for s in specs))
        self.assertEqual(specs[1].parts, ["(i) 하나뿐"])

    def test_out_of_order_stays_text(self):
        specs = build([T("(ii) 먼저")], [T("(i) 나중")])
        self.assertFalse(any(s.list_kind for s in specs))

    def test_two_lists_restart_with_own_group(self):
        specs = build([T("1. 가")], [T("2. 나")], [T("그리고")], [T("1. 다")], [T("2. 라")])
        groups = [s.list_group for s in specs if s.list_kind]
        self.assertEqual(len(groups), 4)
        self.assertEqual(len(set(groups)), 2)

    def test_groups_differ_between_problems(self):
        a = build([T("1. 가")], [T("2. 나")], pid="a")
        b = build([T("1. 가")], [T("2. 나")], pid="b")
        self.assertNotEqual(a[1].list_group, b[1].list_group)


class RegistryTest(unittest.TestCase):
    HEADER = ('<hh:paraPr id="0" tabPrIDRef="0"><hh:heading type="NONE" idRef="0" level="0"/>'
              '<hp:switch><hp:case><hh:lineSpacing type="PERCENT" value="160" unit="HWPUNIT"/></hp:case>'
              '<hp:default><hh:lineSpacing type="PERCENT" value="160" unit="HWPUNIT"/></hp:default></hp:switch>'
              '<hh:align horizontal="JUSTIFY" vertical="BASELINE"/>'
              '<hh:breakSetting keepWithNext="0" keepLines="0"/></hh:paraPr>'
              '<hh:tabPr id="0"/><hh:borderFill id="1"/><hh:charPr id="0" height="1000"/>'
              '<hh:numbering id="1" start="0"></hh:numbering>')

    def test_each_list_gets_its_own_numbering(self):
        reg = StyleRegistry(self.HEADER, 160)
        a = reg.para(ParaKey("JUSTIFY", False, False, 0, 0, 0, "digit_dot", "p:1"))
        b = reg.para(ParaKey("JUSTIFY", False, False, 0, 0, 0, "digit_dot", "p:2"))
        self.assertNotEqual(a, b)
        self.assertEqual(len(reg.new_numbering_xml), 2)
        self.assertIn('<hh:numbering id="2" start="1">', reg.new_numbering_xml[0])
        self.assertIn('<hh:numbering id="3" start="1">', reg.new_numbering_xml[1])
        self.assertIn('<hh:heading type="NUMBER" idRef="2" level="0"/>', reg.new_para_xml[0])

    def test_numbering_has_ten_levels(self):
        self.assertEqual(numbering_xml(2, "roman_paren").count("<hh:paraHead"), 10)


if __name__ == "__main__":
    unittest.main()
