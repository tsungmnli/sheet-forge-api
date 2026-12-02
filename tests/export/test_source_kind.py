"""논술형 번호: 번호는 숫자만 저장하고 종류(source_kind)로 [논술형 N]을 조립한다. 종류가 없으면 글 모양으로 가린다."""
import io
import unittest
import zipfile

from app.export.hwpx import ExportMeta, ExportRequest, export_hwpx
from app.export.hwpx.builders import is_essay


def T(v):
    return {"t": "text", "v": v}


def para(v):
    return {"type": "paragraph", "inlines": [T(v)]}


def prob(pid, number, kind=None, stem=None, choices=None):
    content = {"stem": stem or [para(f"{pid} 문제")]}
    if choices:
        content["choices"] = {"items": choices}
    return {"id": pid, "status": "confirmed", "source_number": number, "source_kind": kind, "content": content}


def section(problems, mode="source"):
    r = export_hwpx(ExportRequest(problems, {"numbering": {"mode": mode}}, ExportMeta(title="t")))
    return zipfile.ZipFile(io.BytesIO(r.hwpx_bytes)).read("Contents/section0.xml").decode("utf-8")


class IsEssayTest(unittest.TestCase):
    def test_saved_kind_wins(self):
        self.assertTrue(is_essay(prob("a", "1", "essay", choices=[[T("가")]])))
        self.assertFalse(is_essay(prob("a", "1", "normal", stem=[para("1-1. 구하시오. 【2점】")])))

    def test_fallback_needs_no_choices_and_a_dash_sub_question(self):
        self.assertTrue(is_essay(prob("a", "1", stem=[para("자료이다."), para("1-1. 구하시오. 【2점】1-2. 쓰시오. 【4점】")])))
        self.assertFalse(is_essay(prob("a", "1", stem=[para("1-1. 구하시오.")], choices=[[T("가")]])))
        self.assertFalse(is_essay(prob("a", "1", stem=[para("값은 1-1. 이다")])))
        self.assertFalse(is_essay(prob("a", "1", stem=[para("(1) 구하시오. [3점]")])))   # 확신이 없으면 논술형으로 보지 않는다

    def test_empty_content(self):
        self.assertFalse(is_essay({"content": {}}))


class ExportNumberTest(unittest.TestCase):
    def test_source_mode_assembles_essay_label(self):
        x = section([prob("p1", "1", "essay"), prob("p2", "1", "normal"), prob("p3", "2", stem=[para("2-1. 구하시오. 【2점】")])])
        self.assertIn("<hp:t>[논술형 1]</hp:t>", x)
        self.assertIn("<hp:t>[논술형 2]</hp:t>", x)   # 종류가 없어도 글 모양으로 가린다
        self.assertEqual(x.count("<hp:t>1</hp:t>"), 1)   # 객관식 1번은 그대로

    def test_already_labeled_number_is_left_alone(self):
        x = section([prob("p1", "논술형 1", "essay")])
        self.assertIn("<hp:t>논술형 1</hp:t>", x)
        self.assertNotIn("[논술형 논술형", x)

    def test_sequence_mode_is_unchanged(self):
        x = section([prob("p1", "1", "essay")], mode="sequence")
        self.assertIn("<hp:t>01</hp:t>", x)
        self.assertNotIn("논술형", x)


if __name__ == "__main__":
    unittest.main()
