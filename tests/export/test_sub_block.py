"""소문항 블록(type "sub"): 읽기 결과 저장 때 나뉘고, 내보낼 때 role="sub"(앞에 빈 줄)로 나간다."""
import unittest

from app.export.hwpx.builders import is_essay
from app.recognition.llm.content import to_content
from app.sub_questions import paragraph_to_blocks


def T(v):
    return {"t": "text", "v": v}


class SubBlockTest(unittest.TestCase):
    def test_runon_paragraph_becomes_sub_blocks(self):
        inl = [T("1-1. 표에서 A, B를 쓰시오. 【2점】1-2. "), {"t": "math", "latex": "n"}, T("을 쓰시오. 【4점】1-3. 합이 35인 …")]
        blocks = paragraph_to_blocks(inl)
        self.assertEqual([b["type"] for b in blocks], ["sub", "sub", "sub"])

    def test_plain_paragraph_stays(self):
        self.assertEqual([b["type"] for b in paragraph_to_blocks([T("다음 자료이다.")])], ["paragraph"])

    def test_body_after_sub_stays_paragraph(self):
        blocks = paragraph_to_blocks([T("위 자료의 평균을 구하시오. 【4점】2-2. 다음은 …")])
        self.assertEqual([b["type"] for b in blocks], ["paragraph", "sub"])

    def test_to_content_splits_paragraph_only(self):
        obj = {"stem": [{"inlines": [T("자료이다.")]}, {"inlines": [T("2-1. 구하시오. 【2점】2-2. 쓰시오.")]}], "choices": None}
        self.assertEqual([b["type"] for b in to_content(obj)["stem"]], ["paragraph", "sub", "sub"])

    def test_is_essay_sees_sub_block(self):
        prob = {"content": {"stem": [{"type": "sub", "inlines": [T("1-1. 구하시오. 【2점】")]}]}}
        self.assertTrue(is_essay(prob))


if __name__ == "__main__":
    unittest.main()
