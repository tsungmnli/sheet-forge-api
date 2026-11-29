"""이미지 저장소(ImageStore)에서 그림을 읽는 어댑터 (REST 설계 5.7). 라이브러리 ImageProvider(`.get(ref)`)와 호환.

- 없으면 None → 라이브러리가 "그림을 찾지 못함"으로 보고한다.
- 저장소 오류·크기 한계 초과는 예외 → 라이브러리가 "그림을 불러오지 못함"으로 보고한다(예외 메시지에 이미지 내용은 담지 않는다).
- PNG가 아니면 PNG로 바꿔 쓴다(AI 복원 결과는 모델이 준 형식 그대로 저장돼 JPEG·WEBP일 수 있다).
  그림이 아니어서 못 바꾸면 크기 0으로 돌려 라이브러리의 PNG 검사가 "PNG가 아님"으로 보고하게 한다.
"""
import io

from PIL import Image

from ...export.hwpx.images import ImageData
from .inline import png_size


def _to_png(raw: bytes, max_px: int) -> bytes | None:
    """JPEG·WEBP 등 그림 파일을 PNG로. 그림으로 읽히지 않으면 None. 픽셀 한계는 풀기 전에 헤더 크기로 거른다."""
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if not (0 < im.width <= max_px and 0 < im.height <= max_px):
                raise ValueError("이미지 픽셀 크기가 한계를 넘음")
            im.load()
            if im.mode not in ("L", "RGB", "RGBA"):
                im = im.convert("RGB")
            out = io.BytesIO()
            im.save(out, "PNG")
            return out.getvalue()
    except ValueError:
        raise
    except Exception:  # noqa: BLE001 — 그림이 아니거나 깨졌다: PNG 검사가 "PNG가 아님"으로 알린다
        return None


class StoreImages:
    def __init__(self, store, max_bytes: int, max_px: int):
        self._store = store
        self._max_bytes = max_bytes
        self._max_px = max_px
        self._cache: dict = {}

    def get(self, ref):
        if ref in self._cache:
            return self._cache[ref]
        got = self._store.get(ref)  # StorageError는 그대로 올린다
        if got is None:
            return None
        raw = got[0]
        if len(raw) > self._max_bytes:
            raise ValueError("이미지가 크기 한계를 넘음")
        size = png_size(raw)
        if size is None:
            conv = _to_png(raw, self._max_px)
            if conv is not None:
                if len(conv) > self._max_bytes:
                    raise ValueError("이미지가 크기 한계를 넘음")
                raw, size = conv, png_size(conv)
        if size is None:
            img = ImageData(raw, 0, 0)
        elif not (0 < size[0] <= self._max_px and 0 < size[1] <= self._max_px):
            raise ValueError("이미지 픽셀 크기가 한계를 넘음")
        else:
            img = ImageData(raw, size[0], size[1])
        self._cache[ref] = img
        return img
