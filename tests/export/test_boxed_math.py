"""수식 안 빈칸 상자(\\boxed{\\text{(가)}}): 합치기, 변환, 깊이별 BOX 모양."""
import unittest

from app.export.math.blank_box import latex_depth, merge_split_math
from app.export.math.convert import convert


def m(latex):
    return {"t": "math", "latex": latex}


def b(v):
    return {"t": "blank", "v": v}


class BoxedMathTest(unittest.TestCase):
    def test_merge_split(self):
        out = merge_split_math([m(r"\frac{a+"), b("(가)"), m(r"}{3abc}")])
        self.assertEqual(out, [m(r"\frac{a+\boxed{\text{(가)}}}{3abc}")])

    def test_merge_two_blanks(self):
        out = merge_split_math([m(r"\frac{"), b("(가)"), m(r"}{"), b("(나)"), m("}")])
        self.assertEqual(len(out), 1)
        self.assertEqual(latex_depth(out[0]["latex"]), 0)

    def test_balanced_untouched(self):
        items = [m("3("), b("(나)"), m(")+1")]
        self.assertEqual(merge_split_math(items), items)

    def test_unclosed_untouched(self):
        items = [m(r"\frac{a+"), b("(가)"), t_end()]
        self.assertEqual(merge_split_math(items), items)

    def test_convert_inside_fraction_is_narrow(self):
        r = convert(r"\frac{a+\boxed{\text{(가)}}}{3abc}")
        self.assertTrue(r.ok, r.error)
        self.assertIn("BOX{~(가)~}", r.script)

    def test_convert_top_level_is_wide(self):
        r = convert(r"x=\boxed{\text{(가)}}")
        self.assertTrue(r.ok, r.error)
        self.assertIn("BOX{~~(가)~~}", r.script)


def t_end():
    return {"t": "text", "v": "끝"}


if __name__ == "__main__":
    unittest.main()
