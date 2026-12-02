"""그림 AI 복원 결과의 배경 보정(_whiten): 종이 톤 배경을 순백으로 맞추고, 선·연회색 칠은 남기며, 못 읽으면 원본을 돌려준다."""
import io
import unittest

import numpy as np
from PIL import Image

from app.worker.redraw import _whiten


def to_png(arr):
    out = io.BytesIO()
    Image.fromarray(arr.astype(np.uint8), "L").save(out, "PNG")
    return out.getvalue()


def load(data):
    return np.array(Image.open(io.BytesIO(data)).convert("L"))


class WhitenTest(unittest.TestCase):
    def test_paper_tone_background_becomes_white_and_lines_stay(self):
        a = np.full((100, 100), 243)
        a[50, :] = 0        # 검은 선
        a[:, 20] = 205      # 연회색 격자선
        data, mime = _whiten(to_png(a), "image/png")
        b = load(data)
        self.assertEqual(mime, "image/png")
        self.assertEqual(int(b[10, 10]), 255)
        self.assertEqual(int(b[50, 5]), 0)
        self.assertTrue(205 <= int(b[10, 20]) < 255)   # 격자는 배경보다 어둡게 남는다

    def test_already_white_is_untouched(self):
        raw = to_png(np.full((20, 20), 255))
        self.assertEqual(_whiten(raw, "image/png"), (raw, "image/png"))

    def test_large_light_gray_fill_is_not_mistaken_for_background(self):
        a = np.full((100, 100), 243)
        a[:, :70] = 215     # 면적이 더 큰 연회색 칠
        b = load(_whiten(to_png(a), "image/png")[0])
        self.assertEqual(int(b[50, 90]), 255)           # 배경은 흰색
        self.assertTrue(int(b[50, 10]) < 250)           # 칠은 흰색이 되지 않는다

    def test_vignette_background_is_flattened_to_white_and_dark_fill_stays(self):
        yy, xx = np.mgrid[0:200, 0:400]
        r = np.hypot((yy - 100) / 100, (xx - 200) / 200)
        a = (255 - 22 * np.clip(r, 0, 1) ** 2).astype(np.int32)   # 가운데 255, 가장자리 약 233
        a[100, :] = 0                 # 검은 선
        a[20:60, 150:250] = 200       # 균일한 회색 칠(#C8C8C8)
        b = load(_whiten(to_png(a), "image/png")[0])
        self.assertEqual(int(b[190, 10]), 255)    # 어둡던 가장자리도 순백
        self.assertEqual(int(b[100, 30]), 0)      # 선은 그대로
        self.assertTrue(190 <= int(b[40, 200]) <= 210)   # 칠은 남는다

    def test_unreadable_bytes_are_returned_as_is(self):
        self.assertEqual(_whiten(b"not an image", "image/png"), (b"not an image", "image/png"))


if __name__ == "__main__":
    unittest.main()
