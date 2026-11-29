"""가짜 PageProcessor: 보정 없이 고정된 문제 칸 6개(2열 × 3행)를 돌려준다. B5에서 실제 구현으로 바꾼다."""
import io

from .ports import CleanResult, ImageResult, PageResult, ReadResult, SegmentDraft

_COLS = ((0.05, 0.48), (0.52, 0.95))
_ROWS = ((0.06, 0.32), (0.35, 0.62), (0.65, 0.92))


def _size(data: bytes):
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            return im.size
    except Exception:  # noqa: BLE001 — HEIC 등 Pillow가 못 여는 형식은 크기 없이 진행
        return None, None


class FakePageProcessor:
    def process(self, data: bytes, content_type: str, correction: dict | None = None) -> PageResult:
        w, h = _size(data)  # 보정 설정은 무시한다(보정 자체를 하지 않음)
        segments, n = [], 1
        for x0, x1 in _COLS:
            for y0, y1 in _ROWS:
                segments.append(SegmentDraft(bbox=(x0, y0, x1, y1), number=f"{n:02d}"))
                n += 1
        return PageResult(width=w, height=h, segments=segments)


class FakeRecognizer:
    """가짜 Recognizer: 크롭을 보지 않고 고정된 문제를 돌려준다. tier가 글에 들어가 다시 읽기를 구분할 수 있다. B5에서 교체."""

    def read(self, crop: bytes, tier: str = "default") -> ReadResult:
        def text(v):
            return {"t": "text", "v": v}

        stem = [{"type": "paragraph", "inlines": [
            text(f"가짜 읽기({tier}) 결과입니다. 함수 "),
            {"t": "math", "latex": "f(x)=x^{2}+1", "conf": 0.5},
            text("에 대하여 "), {"t": "math", "latex": "f(2)"}, text("의 값은?")]}]
        choices = {"items": [[text(str(n))] for n in (1, 3, 5, 7, 9)], "layout": "auto"}
        return ReadResult(content={"stem": stem, "choices": choices, "figures": []},
                          meta={"engine": "fake", "tier": tier})


class FakeRedrawer:
    """가짜 그림 복원기: 모델을 부르지 않는다(과금 없음). 기본은 원본 그림을 그대로 돌려주고 토큰 기록도 만들지 않는다.
    개발용 선택(웹 화면을 돈 없이 시험할 때):
    - mark: 원본 크기 그대로 테두리를 그려, 미리보기가 원본과 다르게 보이게 한다(비율 차이는 0)
    - tokens: 그림 한 장 대략값만큼 토큰을 계량에 남긴다. 모델 이름은 "fake"라 단가를 넣지 않으면 비용에 들어가지 않는다
    - delay_ms: 만드는 중 화면(폴링)을 보려고 기다린다
    - fail: LlmError 종류(blocked·timeout 등). 실패 안내 문장을 시험한다"""
    model = "fake"

    def __init__(self, mark: bool = False, tokens: bool = False, delay_ms: int = 0, fail: str = ""):
        self.mark, self.tokens, self.delay_ms, self.fail = mark, tokens, delay_ms, fail

    def redraw(self, image: bytes, memo: str | None = None) -> ImageResult:
        import time
        from . import meter
        from .ports import LlmError
        if self.delay_ms > 0:
            time.sleep(self.delay_ms / 1000)
        with meter.labeled("redraw"):
            if self.fail:
                meter.add(self.model, self.fail, self.delay_ms)
                raise LlmError(self.fail, detail="FAKE" if self.fail == "blocked" else None)
            use = _FAKE_TOKENS if self.tokens else {}
            if self.tokens:
                meter.add(self.model, "ok", self.delay_ms, **use)
        mime = "image/png" if image[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
        if self.mark:
            image, mime = _marked(image), "image/png"
        return ImageResult(image=image, mime_type=mime, model=self.model, latency_ms=self.delay_ms, **use)


# 그림 한 장 대략값(app/api/pricing.DEFAULT_REDRAW_TOKENS와 같은 값. 인식 계층이 API 계층을 부르지 않게 따로 둔다)
_FAKE_TOKENS = {"input_tokens": 2200, "output_tokens": 1520, "thinking_tokens": 0, "image_output_tokens": 1120}


def _marked(image: bytes) -> bytes:
    """원본에 주황 테두리를 그린 PNG. 크기는 그대로다."""
    from PIL import Image, ImageDraw
    with Image.open(io.BytesIO(image)) as im:
        out = im.convert("RGB")
    w = max(2, min(out.size) // 20)
    ImageDraw.Draw(out).rectangle([0, 0, out.size[0] - 1, out.size[1] - 1], outline=(255, 140, 0), width=w)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


class FakeFigureCleaner:
    """가짜 FigureCleaner: 정리 없이 원본 그림을 그대로 정리본으로 돌려준다. B5에서 교체."""

    def clean(self, raw: bytes, level: int = 2, keep_color: bool = False, erase_hues=None) -> CleanResult:
        return CleanResult(clean=raw, content_type=None)

    def palette(self, raw: bytes) -> list:
        return []
