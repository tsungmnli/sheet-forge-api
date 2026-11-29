"""AI에 보내기 전 그림의 '찍힌 기울기' 보정. 격자·축이 있는 그래프에서만, 가로선과 세로선의 기울기를 따로 재서 직각으로 편다.

사진에서는 가로선만(또는 세로선만) 기우는 경우가 많아 단순 회전으로는 한쪽 축이 오히려 틀어진다. 그래서 두 방향을 따로 재고
(가로선 기울기 h, 세로선 기울기 v) 두 축이 수평·수직이 되도록 아핀 변환을 한 번 건다.
격자가 뚜렷하지 않거나(삼각형 같은 일반 도형), 두 방향 중 하나라도 확신이 없거나, 각도가 범위를 벗어나면 아무것도 하지 않는다.
모델에 맡기지 않고 코드로 하는 이유: 이미지 모델은 기하 보정이 불안정하고, 프롬프트에 '펴라'를 넣으면 일부러 기울인 도형까지 건드린다."""
import io
import logging
import math

import numpy as np
from PIL import Image, ImageFilter

log = logging.getLogger("sheet_forge.worker")

MAX_DEG = 3.0        # 이보다 크게 기운 건 일부러 그린 것일 수 있어 건드리지 않는다
MIN_DEG = 0.3        # 이보다 작으면 보정할 가치가 없다
SCAN_STEP = 0.25     # 탐색 간격(도)
CONFIDENCE = 2.0     # 선명도 최대/중앙값. 격자가 없으면 이 값이 1에 가깝다
WORK_SIDE = 640      # 측정은 줄인 그림에서(각도는 크기와 무관)


def _lines(gray: Image.Image) -> np.ndarray:
    """어두운 선만 남긴 맵(배경·종이 무늬 제거). 가장자리는 잘라 낸다."""
    scale = WORK_SIDE / max(gray.size)
    if scale < 1:
        gray = gray.resize((max(1, round(gray.width * scale)), max(1, round(gray.height * scale))), Image.LANCZOS)
    a = np.asarray(gray, dtype=np.float32)
    blur = np.asarray(gray.filter(ImageFilter.GaussianBlur(max(2.0, max(gray.size) / 120))), dtype=np.float32)
    hp = np.clip(blur - a, 0, None)
    h, w = hp.shape
    return hp[int(h * .05):int(h * .95), int(w * .05):int(w * .95)]


def _scan(hp: np.ndarray, horizontal: bool) -> tuple[float, float] | None:
    """가로선(horizontal=True)·세로선의 기울기(도)와 확신(선명도 최대/중앙값). 뚜렷한 꼭대기가 없으면 None."""
    img = Image.fromarray(np.clip(hp * 4, 0, 255).astype(np.uint8))
    w, h = img.size
    cx, cy = w / 2, h / 2
    angles = np.arange(-MAX_DEG - 1, MAX_DEG + 1 + 1e-9, SCAN_STEP)
    score = []
    for t in angles:
        k = math.tan(math.radians(t))
        coef = (1, 0, 0, k, 1, -k * cx) if horizontal else (1, k, -k * cy, 0, 1, 0)
        r = np.asarray(img.transform((w, h), Image.AFFINE, coef, Image.BILINEAR), dtype=np.float32)
        score.append(float(r.sum(axis=1 if horizontal else 0).var()))
    s = np.array(score)
    i = int(s.argmax())
    med = float(np.median(s))
    if i in (0, len(s) - 1) or med <= 0:
        return None
    y0, y1, y2 = s[i - 1], s[i], s[i + 1]
    denom = y0 - 2 * y1 + y2
    off = 0.5 * (y0 - y2) / denom if denom else 0.0   # 꼭대기를 포물선으로 다듬는다
    return float(angles[i] + off * SCAN_STEP), float(s[i] / med)


def measure(data: bytes) -> tuple[float, float] | None:
    """(가로선 기울기, 세로선 기울기) 도. 하나라도 확신이 없거나 범위 밖이면 None."""
    with Image.open(io.BytesIO(data)) as im:
        hp = _lines(im.convert("L"))
    hz, vt = _scan(hp, True), _scan(hp, False)
    if hz is None or vt is None or min(hz[1], vt[1]) < CONFIDENCE:
        return None
    th, tv = hz[0], vt[0]
    if max(abs(th), abs(tv)) < MIN_DEG or max(abs(th), abs(tv)) > MAX_DEG:
        return None
    return th, tv


def deskew(data: bytes) -> tuple[bytes, tuple[float, float] | None]:
    """(보낼 그림, 적용한 (가로선, 세로선) 기울기). 보정하지 않았으면 (원본, None). 실패해도 원본을 쓴다."""
    try:
        m = measure(data)
        if m is None:
            return data, None
        th, tv = math.tan(math.radians(m[0])), math.tan(math.radians(m[1]))
        with Image.open(io.BytesIO(data)) as im:
            rgb = im.convert("RGB")
        w, h = rgb.size
        px, py = math.ceil(abs(tv) * h / 2) + 2, math.ceil(abs(th) * w / 2) + 2   # 변환으로 밀려나는 가장자리 글자가 잘리지 않게
        fill = tuple(int(v) for v in np.percentile(np.asarray(rgb), 90, axis=(0, 1)))   # 종이 톤
        canvas = Image.new("RGB", (w + 2 * px, h + 2 * py), fill)
        canvas.paste(rgb, (px, py))
        W, H = canvas.size
        cx, cy = W / 2, H / 2
        coef = (1, tv, cx - (cx + tv * cy), th, 1, cy - (th * cx + cy))   # 출력 -> 입력: 기운 두 축을 수평·수직으로
        out = canvas.transform((W, H), Image.AFFINE, coef, Image.BICUBIC, fillcolor=fill)
        buf = io.BytesIO()
        out.save(buf, "PNG")
        log.info("그림 기울기 보정 h=%.2f v=%.2f", m[0], m[1])
        return buf.getvalue(), m
    except Exception as exc:  # noqa: BLE001 — 보정은 덤이다. 실패해도 원본을 그대로 보낸다
        log.warning("그림 기울기 보정 실패 err=%s", type(exc).__name__)
        return data, None
