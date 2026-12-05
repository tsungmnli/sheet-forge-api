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



class JamoMarkerTest(unittest.TestCase):
    def test_jamo_markers_detected(self):
        for text, kind in [("ㄱ. 조건", "jamo_dot"), ("ㄱ) 조건", "jamo_close"), ("(ㄱ) 조건", "jamo_paren")]:
            c = detect_list_item([T(text)])
            self.assertEqual((c.kind, c.value), (kind, 1))

    def test_jamo_list_confirmed_only_when_consecutive(self):
        items = [s for s in build([T("ㄱ. 첫째")], [T("ㄴ. 둘째")], [T("ㄷ. 셋째")]) if s.list_kind]
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0].parts, ["첫째"])
        single = build([T("ㄴ. 단독")])
        self.assertFalse(any(s.list_kind for s in single))   # 하나뿐이거나 ㄱ부터 아니면 글자 그대로

    def test_jamo_numbering_xml(self):
        x = numbering_xml(20, "jamo_dot")
        self.assertIn('numFormat="HANGUL_JAMO"', x)
        self.assertIn(">^1.</hh:paraHead>", x)

if __name__ == "__main__":
    unittest.main()


class BulletTest(unittest.TestCase):
    def test_bullet_detected_only_with_space_after(self):
        c = detect_list_item([T("● 조건")])
        self.assertEqual((c.kind, c.value, c.prefix), ("bullet:●", 1, "● "))
        self.assertIsNone(detect_list_item([T("●조건")]))

    def test_unsafe_symbols_are_not_bullets(self):
        for ch in "□○◯■※·-–*":
            self.assertIsNone(detect_list_item([T(f"{ch} 내용")]), ch)

    def test_two_same_bullets_become_a_list_one_stays_text(self):
        items = [s for s in build([T("▶ 첫째")], [T("▶ 둘째")]) if s.list_kind]
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].parts, ["첫째"])
        self.assertEqual(items[0].list_group, items[1].list_group)
        single = build([T("▶ 하나뿐")])
        self.assertFalse(any(s.list_kind for s in single))
        self.assertEqual([s.parts for s in single if s.role == "body"], [["▶ 하나뿐"]])

    def test_different_bullets_are_separate_lists(self):
        specs = build([T("● 가")], [T("● 나")], [T("▶ 다")], [T("▶ 라")])
        groups = {s.list_group for s in specs if s.list_kind}
        self.assertEqual(len(groups), 2)

    def test_bullet_export(self):
        import io, re, zipfile
        from app.export.hwpx import ExportMeta, ExportRequest, export_hwpx
        from app.export.hwpx.validate import validate_package
        lines = [{"inlines": [T("● 첫째")]}, {"inlines": [T("● 둘째")]}, {"inlines": [T("▶ 셋째")]}, {"inlines": [T("▶ 넷째")]}]
        stem = [{"type": "paragraph", "inlines": [T("● 본문 하나")]}, {"type": "paragraph", "inlines": [T("● 본문 둘")]},
                {"type": "box", "title": "<보기>", "paragraphs": lines}]
        prob = {"id": "p1", "status": "confirmed", "content": {"stem": stem, "choices": None}}
        r = export_hwpx(ExportRequest([prob], {"columns": {"count": 1, "gap_mm": None}}, ExportMeta("t", "2026-11-18T00:00:00Z")))
        self.assertEqual(validate_package(r.hwpx_bytes), [])
        head = zipfile.ZipFile(io.BytesIO(r.hwpx_bytes)).read("Contents/header.xml").decode()
        self.assertEqual(re.search(r'<hh:bullets itemCnt="(\d+)"', head).group(1), "2")   # ● ▶ 문자마다 하나
        self.assertEqual(len(re.findall(r'<hh:bullet id=', head)), 2)
        self.assertEqual(len(re.findall(r'type="BULLET"', head)), 3)   # 본문 ●, 상자 ●, 상자 ▶(본문과 상자는 정렬이 달라 문단 모양이 따로)
        self.assertLess(head.index("</hh:numberings>"), head.index("<hh:bullets"))
        self.assertLess(head.index("</hh:bullets>"), head.index("<hh:paraProperties"))


class ContinuationTest(unittest.TestCase):
    def groups(self, specs):
        return [(s.list_group, s.parts) for s in specs if s.role == "body"]

    def test_plain_paragraph_between_items_keeps_one_list(self):
        specs = build([T("(i) 첫째")], [T("(ii) 둘째 줄이 길어서,")], [T("이어지는 줄")], [T("(iii) 셋째")])
        body = [s for s in specs if s.role == "body"]
        self.assertEqual([bool(s.list_group) for s in body], [True, True, False, True])
        self.assertEqual(len({s.list_group for s in body if s.list_group}), 1)   # 번호는 한글이 이어서 센다
        self.assertEqual(body[3].parts, ["셋째"])
        self.assertEqual(body[2].parts, ["이어지는 줄"])   # 끼어든 문단은 그대로

    def test_bullets_continue_across_plain_paragraph(self):
        body = [s for s in build([T("● 가")], [T("● 나")], [T("이어지는 줄")], [T("● 다")]) if s.role == "body"]
        self.assertEqual([bool(s.list_group) for s in body], [True, True, False, True])

    def test_too_many_plain_paragraphs_end_the_list(self):
        body = [s for s in build([T("(i) 가")], [T("(ii) 나")], [T("글 하나")], [T("글 둘")], [T("글 셋")], [T("(iii) 다")])
                if s.role == "body"]
        self.assertFalse(body[-1].list_group)
        self.assertEqual(body[-1].parts, ["(iii) 다"])   # 글자 그대로

    def test_first_pair_must_be_adjacent(self):
        body = [s for s in build([T("(i) 가")], [T("설명")], [T("(ii) 나")]) if s.role == "body"]
        self.assertFalse(any(s.list_group for s in body))

    def test_skipped_number_restarts_at_its_own_number(self):
        body = [s for s in build([T("(i) 가")], [T("(ii) 나")], [T("(iv) 라")], [T("(v) 마")]) if s.role == "body"]
        self.assertEqual([s.list_group.endswith("@4") for s in body], [False, False, True, True])
        self.assertEqual(body[2].list_group, body[3].list_group)
        self.assertNotEqual(body[0].list_group, body[2].list_group)
        self.assertEqual(body[2].parts, ["라"])

    def test_numbering_xml_start(self):
        x = numbering_xml(30, "roman_paren", 4)
        self.assertIn('<hh:numbering id="30" start="4">', x)
        self.assertIn('<hh:paraHead start="4" level="1"', x)

    def test_continuation_export_shares_one_numbering(self):
        import io, re, zipfile
        from app.export.hwpx import ExportMeta, ExportRequest, export_hwpx
        from app.export.hwpx.validate import validate_package
        stem = [{"type": "paragraph", "inlines": [T(x)]} for x in
                ["(i) 첫째", "(ii) 둘째,", "이어지는 줄", "(iii) 셋째", "(v) 다섯째"]]
        r = export_hwpx(ExportRequest([{"id": "p1", "status": "confirmed", "content": {"stem": stem, "choices": None}}],
                                      {"columns": {"count": 1, "gap_mm": None}}, ExportMeta("t", "2026-11-18T00:00:00Z")))
        self.assertEqual(validate_package(r.hwpx_bytes), [])
        head = zipfile.ZipFile(io.BytesIO(r.hwpx_bytes)).read("Contents/header.xml").decode()
        starts = re.findall(r'<hh:numbering id="(\d+)" start="(\d+)"', head)
        self.assertEqual([st for _, st in starts if _ != "1"], ["1", "5"])   # (i)~(iii)는 하나, (v)는 5에서 새로 시작
