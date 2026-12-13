"""그림 AI 복원 결과의 회색 칠 평탄화(flatten_fills): 닫힌 면의 그라데이션을 단색으로, 그 밖의 것은 그대로."""
import io
import unittest

import numpy as np
from PIL import Image

from app.worker.flat_fill import SNAP_TO, flatten_fills


def to_png(arr):
    out = io.BytesIO()
    Image.fromarray(arr.astype(np.uint8), "L").save(out, "PNG")
    return out.getvalue()


def load(data):
    return np.array(Image.open(io.BytesIO(data)).convert("L"))


def square_with_fill(fill):
    """흰 바탕에 검은 윤곽 사각형(40..160)을 그리고 안쪽을 fill(y, x)로 채운다."""
    a = np.full((200, 200), 255)
    for y in range(41, 160):
        for x in range(41, 160):
            a[y, x] = fill(y, x)
    a[40, 40:161] = a[160, 40:161] = 0
    a[40:161, 40] = a[40:161, 160] = 0
    return a


class FlatFillTest(unittest.TestCase):
    def test_gradient_inside_closed_outline_becomes_flat(self):
        a = square_with_fill(lambda y, x: 235 if min(x - 40, 160 - x, y - 40, 160 - y) < 15 else 205)   # 가장자리가 밝은 칠
        data, mime = flatten_fills(to_png(a), "image/png")
        b = load(data)
        self.assertEqual(mime, "image/png")
        self.assertEqual({int(b[100, 100]), int(b[45, 100]), int(b[100, 45])}, {SNAP_TO})
        self.assertEqual(int(b[40, 100]), 0)     # 윤곽선은 그대로
        self.assertEqual(int(b[10, 10]), 255)    # 바깥 배경도 그대로

    def test_white_inside_is_untouched(self):
        raw = to_png(square_with_fill(lambda y, x: 255))
        self.assertEqual(flatten_fills(raw, "image/png"), (raw, "image/png"))

    def test_open_outline_is_untouched(self):
        a = square_with_fill(lambda y, x: 205)
        a[40, 60:120] = 205   # 윗변이 크게 끊겨 칠이 바깥 배경과 이어진다
        a[39, 60:120] = 205
        raw = to_png(a)
        self.assertEqual(flatten_fills(raw, "image/png"), (raw, "image/png"))

    def test_color_image_is_untouched(self):
        rgb = np.full((200, 200, 3), 255, np.uint8)
        rgb[41:160, 41:160] = (200, 120, 120)
        out = io.BytesIO()
        Image.fromarray(rgb, "RGB").save(out, "PNG")
        raw = out.getvalue()
        self.assertEqual(flatten_fills(raw, "image/png"), (raw, "image/png"))

    def test_unreadable_returns_original(self):
        self.assertEqual(flatten_fills(b"not an image", "image/png"), (b"not an image", "image/png"))

    def test_switch_off(self):
        import os
        from unittest import mock
        a = square_with_fill(lambda y, x: 235 if x < 100 else 205)
        raw = to_png(a)
        with mock.patch.dict(os.environ, {"SHEET_FORGE_REDRAW_FLAT_FILLS": "0"}):
            self.assertEqual(flatten_fills(raw, "image/png"), (raw, "image/png"))


if __name__ == "__main__":
    unittest.main()
