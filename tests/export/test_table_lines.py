"""표 칸 안의 줄바꿈(LINE_SEP)은 칸 안 문단으로 나뉜다."""
import unittest

from app.export.hwpx.builders import LINE_SEP, TablePart
from app.export.hwpx.section import _Ctx, _split_cell_lines


class TableLinesTest(unittest.TestCase):
    def test_split_cell_lines(self):
        self.assertEqual(_split_cell_lines([f"15 11{LINE_SEP}55 14"]), [["15 11"], ["55 14"]])
        self.assertEqual(_split_cell_lines(["가 나"]), [["가 나"]])

    def test_cell_becomes_two_paragraphs(self):
        t = TablePart(rows=[[[f"15 11{LINE_SEP}55 14"]]], col_w=[10000], row_h=[3000], cell_pr=1, border_id=1)
        xml = _Ctx(1000).table(t)
        self.assertEqual(xml.count("<hp:p "), 2)


if __name__ == "__main__":
    unittest.main()
