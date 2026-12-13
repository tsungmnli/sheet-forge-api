"""그림 AI 복원 결과의 회색 칠 평탄화.

이미지 모델은 "균일한 회색 단색"이라고 적어도 칠한 면을 가장자리가 밝고 안쪽이 진한 그라데이션으로 내놓곤 한다.
프롬프트로는 막히지 않아, 윤곽선으로 닫힌 면 중 회색으로 칠해진 것을 찾아 한 가지 회색으로 다시 칠한다.
빗금·점묘(칸이 잘게 쪼개져 거의 흰색), 윤곽이 열린 면, 그림 가장자리에 닿는 면, 색이 있는 그림은 건드리지 않는다.
보정은 덤이라 읽지 못하거나 바꿀 게 없으면 원본을 그대로 돌려준다(이미 과금된 결과라 실패시키지 않는다).
SHEET_FORGE_REDRAW_FLAT_FILLS=0이면 끈다.
"""
import io
import logging
import os

import cv2
import numpy as np
from PIL import Image

log = logging.getLogger("sheet_forge.worker")

INK_MAX = 110        # 이보다 어두우면 윤곽선·글자로 본다
FILL_MAX = 240       # 이보다 어두운 픽셀이 면의 칠(그라데이션의 밝은 가장자리까지)
MIN_AREA = 0.002     # 그림 면적 대비 이 비율보다 작은 면은 건드리지 않는다
MIN_SHARE = 0.4      # 면 안에서 칠로 보이는 픽셀이 이 비율 이상일 때만 칠한 면으로 본다
SNAP_RANGE = (170, 225)   # 중앙값이 이 안이면 프롬프트의 기본 회색으로 맞춘다(여러 면이 같은 모양이 되게)
SNAP_TO = 200
MAX_CHROMA = 12      # 채널 차이가 이보다 크면 색이 있는 그림이라 건드리지 않는다


def enabled() -> bool:
    return os.environ.get("SHEET_FORGE_REDRAW_FLAT_FILLS", "1") != "0"


def flatten_fills_array(rgb: np.ndarray) -> tuple[np.ndarray, int]:
    """(RGB 배열, 칠한 면 수). 바뀐 게 없으면 같은 배열과 0."""
    rgb16 = rgb.astype(np.int16)
    if int((rgb16.max(axis=2) - rgb16.min(axis=2)).max()) > MAX_CHROMA:
        return rgb, 0
    lum = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = lum.shape
    ink = (lum < INK_MAX).astype(np.uint8)
    ink = cv2.dilate(ink, np.ones((3, 3), np.uint8))   # 점선 틈·한 픽셀 끊김을 메운다
    n, labels, stats, _ = cv2.connectedComponentsWithStats((1 - ink).astype(np.uint8), connectivity=4)
    out = lum.copy()
    painted = 0
    for k in range(1, n):
        x, y, bw, bh, area = stats[k]
        if area < MIN_AREA * h * w or x == 0 or y == 0 or x + bw >= w or y + bh >= h:
            continue   # 작은 칸·그림 가장자리에 닿는 면(배경 포함)
        region = labels == k
        vals = lum[region]
        filled = vals[(vals < FILL_MAX) & (vals >= INK_MAX)]
        if filled.size < MIN_SHARE * area:
            continue
        v = int(np.median(filled))
        if SNAP_RANGE[0] <= v <= SNAP_RANGE[1]:
            v = SNAP_TO
        out[region & (lum >= INK_MAX)] = v   # 선·글자(어두운 값)는 그대로 둔다
        painted += 1
    if not painted:
        return rgb, 0
    return np.repeat(out[..., None], 3, axis=2), painted


def flatten_fills(data: bytes, mime: str) -> tuple[bytes, str]:
    if not enabled():
        return data, mime
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
                return data, mime
            rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)
        out, n = flatten_fills_array(rgb)
        if not n:
            return data, mime
        buf = io.BytesIO()
        Image.fromarray(out[..., 0], "L").save(buf, "PNG")
        log.info("그림 회색 칠 평탄화 faces=%s", n)
        return buf.getvalue(), "image/png"
    except Exception as exc:  # noqa: BLE001 — 보정은 덤이다. 실패해도 AI가 준 그림을 그대로 쓴다
        log.warning("그림 회색 칠 평탄화 실패 err=%s", type(exc).__name__)
        return data, mime
