"""내보내기 그림 읽기: AI 복원 결과가 JPEG·WEBP로 저장돼 있어도 PNG로 바꿔 읽는다. 그림이 아니면 기존대로 PNG가 아님으로 보고한다."""
import io
import unittest

from PIL import Image

from app.api.adapters.store_images import StoreImages
from app.export.hwpx.images import PNG_SIG, load_image


class Store:
    def __init__(self, items):
        self.items = items

    def get(self, ref):
        return self.items.get(ref)


def encode(fmt, size=(40, 30)):
    out = io.BytesIO()
    Image.new("RGB", size, (250, 250, 250)).save(out, fmt)
    return out.getvalue(), "image/" + fmt.lower()


class StoreImagesConvertTest(unittest.TestCase):
    def test_jpeg_and_webp_are_read_as_png(self):
        store = Store({"j": encode("JPEG"), "w": encode("WEBP"), "p": encode("PNG")})
        images = StoreImages(store, 10 ** 6, 1000)
        for ref in ("j", "w", "p"):
            img, why = load_image(images, ref)
            self.assertIsNone(why)
            self.assertEqual((bytes(img.png[:8]), img.width_px, img.height_px), (PNG_SIG, 40, 30))

    def test_not_an_image_is_still_reported(self):
        images = StoreImages(Store({"t": (b"hello", "text/plain")}), 10 ** 6, 1000)
        self.assertEqual(load_image(images, "t"), (None, "PNG가 아님: t"))

    def test_pixel_limit_applies_to_converted_images(self):
        images = StoreImages(Store({"big": encode("JPEG", (200, 10))}), 10 ** 6, 100)
        img, why = load_image(images, "big")
        self.assertIsNone(img)
        self.assertIn("한계", why)


if __name__ == "__main__":
    unittest.main()
