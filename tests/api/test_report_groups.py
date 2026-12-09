import unittest

from app.api.worksheets.report_groups import category_of, number_label, ref_label
from app.api.worksheets.worksheet_export import LinkMap, web_report


class ReportGroupsTest(unittest.TestCase):
    def test_number_label(self):
        self.assertEqual(number_label("03"), "3번")
        self.assertEqual(number_label("7."), "7번")
        self.assertEqual(number_label("논술1"), "논술1")
        self.assertEqual(number_label(None), "")

    def test_ref_label_falls_back(self):
        self.assertEqual(ref_label("05", "9", 2), "5번")
        self.assertEqual(ref_label(None, "9", 2), "원래 9번")
        self.assertEqual(ref_label(None, None, 2), "문제지 2번째")

    def test_category(self):
        self.assertEqual(category_of("CHOICES_NEAR_LIMIT", "warn", True), "layout")
        self.assertEqual(category_of("FIGURE_MISSING", "error", True), "content")
        self.assertEqual(category_of("MATH_NOTE", "info", True), "info")
        self.assertEqual(category_of("SOMETHING_NEW", "warn", False), "setting")

    def test_web_report_adds_refs(self):
        rep = {"status": "warnings", "items": [
            {"code": "CHOICES_NEAR_LIMIT", "severity": "warn", "message": "x", "problem_id": "p1"},
            {"code": "FONT_NOT_VERIFIED", "severity": "info", "message": "y"}]}
        out = web_report(rep, LinkMap({"p1": "e1"}, positions={"p1": (4, "12")}), {"p1": "03"})
        self.assertEqual(out["items"][0]["category"], "layout")
        self.assertEqual(out["items"][0]["refs"], [{"problem_id": "p1", "exam_id": "e1", "label": "3번"}])
        self.assertEqual(out["items"][1]["refs"], [])
        self.assertEqual(out["items"][1]["category"], "info")


if __name__ == "__main__":
    unittest.main()
