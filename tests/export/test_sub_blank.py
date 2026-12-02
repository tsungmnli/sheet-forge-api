"""소문항 앞 빈 줄(문항 사이 빈 줄과 같은 방식)과 표 합치기의 공백 칸."""
import unittest

from app.export.hwpx.builders import build_problem_paragraphs
from app.export.hwpx.report import ExportReport
from app.table_merges import clean_merges


def T(v):
    return {"t": "text", "v": v}


def prob(stem):
    return {"id": "p1", "content": {"stem": stem, "choices": None, "figures": []}}


STEM = [
    {"type": "paragraph", "inlines": [T("다음 물음에 답하시오.")]},
    {"type": "sub", "inlines": [T("(1) 구하시오. (3점)")]},
    {"type": "sub", "inlines": [T("(2) 쓰시오. (4점)")]},
]


class SubBlankTest(unittest.TestCase):
    def roles(self, **kw):
        return [s.role for s in build_problem_paragraphs(prob(STEM), "01", ExportReport(), **kw)]

    def test_blank_lines_before_each_sub(self):
        self.assertEqual(self.roles(sub_blank_lines=2),
                         ["number", "body", "blank", "blank", "sub", "blank", "blank", "sub"])

    def test_zero_means_no_blank(self):
        self.assertEqual(self.roles(sub_blank_lines=0), ["number", "body", "sub", "sub"])

    def test_first_sub_right_after_number_has_no_blank(self):
        specs = build_problem_paragraphs(prob(STEM[1:]), "01", ExportReport(), sub_blank_lines=1)
        self.assertEqual([s.role for s in specs], ["number", "sub", "blank", "sub"])

    def test_blank_keeps_with_next_sub(self):
        specs = build_problem_paragraphs(prob(STEM), "01", ExportReport(), sub_blank_lines=1)
        blank = next(s for s in specs if s.role == "blank")
        self.assertTrue(blank.keep_with_next)


class MergeBlankCellTest(unittest.TestCase):
    def test_whitespace_covered_cell_is_empty(self):
        rows = [[[T("머리")], [T("  ")]], [[T("a")], [T("b")]]]
        merges, dropped = clean_merges(rows, [[0, 0, 1, 2]])
        self.assertEqual((merges, dropped), ([[0, 0, 1, 2]], 0))

    def test_text_in_covered_cell_still_drops(self):
        rows = [[[T("머리")], [T("글")]], [[T("a")], [T("b")]]]
        self.assertEqual(clean_merges(rows, [[0, 0, 1, 2]]), ([], 1))


if __name__ == "__main__":
    unittest.main()
