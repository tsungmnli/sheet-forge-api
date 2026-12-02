"""소문항 분리: 배점 표지 뒤에 이어 붙은 소문항 번호에서 문단을 나눈다."""
import unittest

from app.export.hwpx.builders import split_sub_questions


def T(v):
    return {"t": "text", "v": v}


class SplitSubQuestionsTest(unittest.TestCase):
    def test_runon_after_score_mark(self):
        inl = [T("1-1. 표에서 A, B를 쓰시오. 【2점】1-2. "), {"t": "math", "latex": "n"}, T("각뿔대의 … 【4점】1-3. 합이 35인 …")]
        out = split_sub_questions(inl)
        self.assertEqual(len(out), 3)
        self.assertTrue(out[0][0]["v"].endswith("【2점】"))
        self.assertTrue(out[1][0]["v"].startswith("1-2."))
        self.assertTrue(out[2][0]["v"].startswith("1-3."))

    def test_no_split_without_score_mark(self):
        inl = [T("값은 1-2. 이다 (3) 이다")]
        self.assertEqual(split_sub_questions(inl), [inl])

    def test_paren_number(self):
        out = split_sub_questions([T("(1) 구하시오. [3점] (2) 쓰시오. (4점)")])
        self.assertEqual([p[0]["v"][:3] for p in out], ["(1)", "(2)"])


if __name__ == "__main__":
    unittest.main()
