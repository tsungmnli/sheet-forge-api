"""그림 기울기 보정(deskew): 격자 그래프의 가로·세로선 기울기를 따로 재서 편다. 격자가 없거나 확신이 없으면 원본 그대로."""
import io
import math
import unittest

from PIL import Image, ImageDraw

from app.worker.deskew import deskew, measure


def png(im):
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def tilted_grid(h_deg: float, v_deg: float, w=600, h=420):
    """가로선이 h_deg, 세로선이 v_deg 기운 격자 그래프(축 포함)."""
    im = Image.new("L", (w * 2, h * 2), 245)
    d = ImageDraw.Draw(im)
    for x in range(80, w * 2 - 40, 70):
        d.line([(x, 40), (x, h * 2 - 40)], fill=170, width=2)
    for y in range(60, h * 2 - 40, 60):
        d.line([(40, y), (w * 2 - 40, y)], fill=170, width=2)
    d.line([(60, h * 2 - 80), (w * 2 - 50, h * 2 - 80)], fill=0, width=4)
    d.line([(60, 40), (60, h * 2 - 80)], fill=0, width=4)
    W, H = im.size
    th, tv = math.tan(math.radians(h_deg)), math.tan(math.radians(v_deg))
    cx, cy, det = W / 2, H / 2, 1 - tv * th
    a, b, c, e = 1 / det, -tv / det, -th / det, 1 / det
    out = im.transform((W, H), Image.AFFINE, (a, b, cx - (a * cx + b * cy), c, e, cy - (c * cx + e * cy)),
                       Image.BICUBIC, fillcolor=245)
    return out.resize((w, h), Image.LANCZOS)


class DeskewTest(unittest.TestCase):
    def test_measures_each_direction_separately(self):
        h, v = measure(png(tilted_grid(0.7, 0.0)))
        self.assertAlmostEqual(h, 0.7, delta=0.1)
        self.assertAlmostEqual(v, 0.0, delta=0.1)   # 세로선은 그대로 둔다(단순 회전이면 여기가 틀어진다)

    def test_both_axes_tilted(self):
        h, v = measure(png(tilted_grid(1.0, -0.8)))
        self.assertAlmostEqual(h, 1.0, delta=0.1)
        self.assertAlmostEqual(v, -0.8, delta=0.1)

    def test_deskew_straightens_and_is_stable(self):
        out, applied = deskew(png(tilted_grid(1.0, -0.8)))
        self.assertIsNotNone(applied)
        self.assertIsNone(measure(out))   # 다시 재면 보정할 기울기가 남지 않는다

    def test_untouched_when_no_grid_or_tiny_or_huge(self):
        tri = Image.new("L", (500, 400), 245)
        ImageDraw.Draw(tri).polygon([(50, 350), (450, 330), (260, 40)], outline=0, width=4)
        for raw in (png(tri), png(tilted_grid(0.1, 0.1)), png(tilted_grid(6.0, 0.0))):
            self.assertEqual(deskew(raw), (raw, None))

    def test_unreadable_bytes_are_returned_as_is(self):
        self.assertEqual(deskew(b"nope"), (b"nope", None))


if __name__ == "__main__":
    unittest.main()
