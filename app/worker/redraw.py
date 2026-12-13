"""그림 AI 복원 작업(figure_redraw). 이미지 모델을 1번 부르고, 결과는 '미리보기'로만 둔다(적용은 선생님이 따로 누른다).

돈이 드는 호출이라 작업자가 자동으로 다시 하지 않는다: 실패하면 그 자리에서 끝내고 사유를 그림에 남긴다(선생님이 다시 누른다).
작업이 끊겨 다시 잡힌 경우(attempts > 1)에도 이미 과금됐을 수 있어 부르지 않는다.
하루 한도: 요청 때 미리 쓴 한 번을, 모델을 부르지 못했거나 공급자가 받기 전에 거절한 경우에만 돌려준다
(취소·그림 사라짐·원본 없음·rate_limit/auth/bad_request이면서 토큰 0). 과금됐을 수 있는 경우는 돌려주지 않는다.
토큰은 호출 직후 usage_events에 기록한다(성공·실패 모두). 그림·프롬프트 내용은 기록하지 않는다.
"""
import io
import logging
from datetime import datetime, timezone

import cv2
import numpy as np
from PIL import Image
from sqlalchemy import select

from ..db.ids import new_id
from ..db.models import Problem, Segment
from ..api.problems.figure_erase import figure_source_ref
from ..api.usage.quota import refund_redraw
from ..recognition import meter
from ..recognition.ports import LlmError
from ..recognition.usage import record_job_usage
from ..storage.images import StorageError
from .deskew import deskew
from .flat_fill import flatten_fills
from .problems import _bump, _drop, _find_figure

log = logging.getLogger("sheet_forge.worker")
KIND = "figure_redraw"
GENERIC = "그림을 만들지 못했어요. 잠시 뒤 다시 시도해 주세요."
FAIL_BY_LLM_KIND = {
    "timeout": "그림을 만드는 데 시간이 너무 오래 걸렸어요. 잠시 뒤 다시 시도해 주세요.",
    "network": "그림 서비스에 연결하지 못했어요. 잠시 뒤 다시 시도해 주세요.",
    "rate_limit": "지금 요청이 몰려 있어요. 잠시 뒤 다시 시도해 주세요.",
    "server": "그림 서비스가 잠시 불안정해요. 잠시 뒤 다시 시도해 주세요.",
    "blocked": "AI가 이 그림을 만들기를 거부했어요. 영역을 다시 고르거나 직접 지워 주세요.",
    "empty": "AI가 그림을 만들어 주지 않았어요. 메모를 바꿔 다시 시도해 보세요.",
    "bad_response": "만들어진 그림을 받지 못했어요. 다시 시도해 주세요.",
    "auth": "그림 서비스 설정에 문제가 있어요. 관리자에게 알려 주세요.",
    "bad_request": "그림 서비스 설정에 문제가 있어요. 관리자에게 알려 주세요.",
}
# 공급자가 요청을 받기 전에 거절해 과금되지 않는 실패(토큰도 0일 때만 한도를 돌려준다)
NOT_BILLED = ("rate_limit", "auth", "bad_request")


def _refund(db, job, requested_at: str | None) -> None:
    """요청 때 쓴 하루 한도 한 번을 요청한 날 몫에서 돌려준다. 실패해도 작업 결과는 그대로 둔다(로그만)."""
    try:
        at = datetime.fromisoformat(requested_at) if requested_at else datetime.now(timezone.utc)
    except ValueError:
        at = datetime.now(timezone.utc)
    try:
        with db.session() as s:
            refund_redraw(s, job.owner_id, at)
            s.commit()
    except Exception as exc:  # noqa: BLE001
        log.warning("그림 한도 환불 실패 job=%s err=%s", job.id, type(exc).__name__)


def _not_billed(exc, calls) -> bool:
    return (isinstance(exc, LlmError) and exc.kind in NOT_BILLED
            and not any(int(e.get(k) or 0) for e in calls for k in ("input_tokens", "output_tokens", "thinking_tokens")))


def fail_info(exc: BaseException | None) -> dict:
    """실패 사유를 쉬운 문장으로. code는 종류만(내용·키 없음)."""
    if isinstance(exc, LlmError):
        info = {"code": f"llm_{exc.kind}", "message": FAIL_BY_LLM_KIND.get(exc.kind, GENERIC)}
        if exc.detail:
            info["detail"] = exc.detail   # 차단 종류 이름만(SAFETY 등)
        return info
    if isinstance(exc, StorageError):
        return {"code": "storage", "message": "그림을 불러오지 못했어요. 잠시 뒤 다시 시도해 주세요."}
    return {"code": "unknown", "message": GENERIC}


def _usage(calls, result) -> dict | None:
    """이번 생성이 쓴 토큰. 계량 기록(실패 포함)이 있으면 그것을, 없으면(가짜 모드 등) 결과 값을 쓴다. 호출이 없었으면 None."""
    if calls:
        e = calls[-1]
        inp, out, think, img = (int(e.get(k) or 0) for k in
                                ("input_tokens", "output_tokens", "thinking_tokens", "image_output_tokens"))
        model, status, ms = e.get("model"), e.get("status") or "ok", int(e.get("latency_ms") or 0)
    elif result is not None:
        inp, out, think, img = result.input_tokens, result.output_tokens, result.thinking_tokens, result.image_output_tokens
        model, status, ms = result.model, "ok", result.latency_ms
    else:
        return None
    return {"model": model, "status": status, "input_tokens": inp, "output_tokens": out, "thinking_tokens": think,
            "image_output_tokens": img, "total_tokens": inp + out + think, "latency_ms": ms}


def _drift(new: bytes, old: bytes) -> float:
    """새 그림과 원본의 가로세로 비율 차이(%). 그림을 못 읽으면 예외."""
    with Image.open(io.BytesIO(new)) as a, Image.open(io.BytesIO(old)) as b:
        (aw, ah), (bw, bh) = a.size, b.size
    return round(abs((aw / ah) / (bw / bh) - 1) * 100, 1)


LINE_INK_MAX = 128   # 이보다 어두우면 선·글자(연회색 색칠은 비교에서 빠진다)
LINE_GRID = 512      # 비교할 때 맞추는 크기
LINE_TOLERANCE = 13  # LINE_GRID에서 이 폭 안의 어긋남은 같은 위치로 본다


def _ink_mask(data: bytes) -> np.ndarray | None:
    """선·글자만 남겨 그려진 범위로 자른 뒤 같은 크기로 맞춘다(여백 차이는 무시)."""
    with Image.open(io.BytesIO(data)) as im:
        rgba = im.convert("RGBA")
    white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    ink = np.asarray(Image.alpha_composite(white, rgba).convert("L")) < LINE_INK_MAX
    ys, xs = np.nonzero(ink)
    if ys.size == 0:
        return None
    crop = ink[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8) * 255
    return (cv2.resize(crop, (LINE_GRID, LINE_GRID), interpolation=cv2.INTER_AREA) > 32).astype(np.uint8)


def _line_match(new: bytes, old: bytes) -> int | None:
    """보낸 그림과 결과의 선이 겹치는 정도(0~100). 빠진 선과 새로 생긴 선 중 나쁜 쪽을 쓴다. 참고값이라 실패하면 None."""
    try:
        a, b = _ink_mask(old), _ink_mask(new)
        if a is None or b is None or not a.any() or not b.any():
            return None
        k = np.ones((LINE_TOLERANCE, LINE_TOLERANCE), np.uint8)
        kept = (a & cv2.dilate(b, k)).sum() / a.sum()
        real = (b & cv2.dilate(a, k)).sum() / b.sum()
        return int(round(float(min(kept, real)) * 100))
    except Exception as exc:  # noqa: BLE001 — 이미 과금된 결과라 실패시키지 않는다
        log.warning("그림 선 비교 실패 err=%s", type(exc).__name__)
        return None


# 배경 정리: 이미지 모델은 입력의 종이 톤(예: 밝기 243)을 따라가 순백이 아닌 배경을 내놓곤 한다. 프롬프트가 아니라 코드로 흰색으로 맞춘다.
WHITE_MIN_BG = 200    # 이보다 어두운 최빈값은 배경이 아니라 색칠일 수 있어 건드리지 않는다
WHITE_SKIP_AT = 252   # 배경이 이미 이만큼 밝으면 건드리지 않는다
WHITE_MIN_SHARE = 0.05  # 배경으로 볼 밝기는 그림 면적의 이 비율 이상이어야 한다
WHITE_MARGIN = 3      # 배경 밝기보다 이만큼 어두운 값부터 순백으로 만든다(남은 잡티 제거)


FLAT_MIN_BG = 225     # 추정한 배경이 이보다 어두운 곳은 색칠일 수 있어 손대지 않는다
FLAT_MIN_SHARE = 0.01  # 배경이 252 미만으로 어두워진 면적이 이 비율 이상일 때만 편다
FLAT_LINE_MAX = 150    # 이보다 어두우면 윤곽선으로 본다(바깥 배경과 닫힌 면을 가른다)
FLAT_PAPER_MIN = 240   # 닫힌 면 안이라도 이 이상 밝으면 색칠이 아니라 배경으로 본다


def _outside(lum: np.ndarray) -> np.ndarray:
    """윤곽선을 넘지 않고 그림 가장자리에서 닿는 곳(바깥 배경)."""
    ink = cv2.dilate((lum < FLAT_LINE_MAX).astype(np.uint8), np.ones((3, 3), np.uint8))
    _, labels = cv2.connectedComponents((1 - ink).astype(np.uint8), connectivity=4)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    outside = np.isin(labels, edge[edge != 0])
    grown = cv2.dilate(outside.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    return outside | (grown & (ink > 0))   # 선 바로 바깥의 1px 테두리까지


def _flatten_uneven(rgb: np.ndarray) -> tuple[np.ndarray, bool]:
    """서서히 어두워지는 배경(비네팅·그림자)을 순백으로 편다. 큰 창의 최댓값으로 가는 선·글자를 지운 배경 추정치를 만들고,
    바깥 배경은 추정 배경이 FLAT_MIN_BG 이상, 선으로 닫힌 면 안은 FLAT_PAPER_MIN 이상인 곳만 (255 / 추정 배경)배로 키운다(연회색 색칠 보존). 선은 주변 배경 대비를 유지한다. 바뀌었는지도 돌려준다."""
    h, w = rgb.shape[:2]
    lum = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    k = max(15, min(h, w) // 20) | 1
    bg = cv2.dilate(lum, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    bg = cv2.GaussianBlur(bg.astype(np.float32), (0, 0), k)
    target = (_outside(lum) & (bg >= FLAT_MIN_BG)) | (bg >= FLAT_PAPER_MIN)
    uneven = target & (bg < 250)
    if uneven.mean() < FLAT_MIN_SHARE:
        return rgb, False
    scale = np.where(target, 255.0 / np.maximum(bg, 1.0), 1.0).astype(np.float32)
    out = np.minimum(255.0, rgb.astype(np.float32) * scale[..., None])
    out[out >= 250] = 255   # 남은 잡티는 순백으로
    return np.rint(out).astype(np.uint8), True


def _png(arr: np.ndarray) -> tuple[bytes, str]:
    img = Image.fromarray(arr, "RGB")
    if np.array_equal(arr[..., 0], arr[..., 1]) and np.array_equal(arr[..., 1], arr[..., 2]):
        img = img.convert("L")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue(), "image/png"


def _whiten(data: bytes, mime: str) -> tuple[bytes, str]:
    """결과 그림의 배경을 순백(255)으로 맞춘다. 가장 밝은 큰 덩어리를 배경으로 보고 채널별로 늘려, 선·글자(어두운 값)는 그대로 둔다.
    연회색 칠·격자는 배경보다 어두워 남는다. 바꿀 게 없거나 읽지 못하면 원본을 그대로 돌려준다(이미 과금된 결과라 실패시키지 않는다).
    먼저 _flatten_uneven으로 가장자리가 어두워지는 배경을 편 뒤 같은 방식으로 맞춘다. 바뀌면 PNG로 다시 저장한다(JPEG 재압축을 피한다)."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
                return data, mime
            rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)
        rgb, flattened = _flatten_uneven(rgb)
        lum = ((rgb[..., 0].astype(np.uint32) * 299 + rgb[..., 1].astype(np.uint32) * 587
                + rgb[..., 2].astype(np.uint32) * 114) // 1000).astype(np.intp)
        hist = np.bincount(lum.ravel(), minlength=256)
        smooth = np.convolve(hist, np.ones(5), "same")
        cand = np.flatnonzero(smooth[WHITE_MIN_BG:] >= WHITE_MIN_SHARE * lum.size) + WHITE_MIN_BG
        if cand.size == 0:
            return _png(rgb) if flattened else (data, mime)
        top = int(cand.max())
        while top > WHITE_MIN_BG and smooth[top - 1] > smooth[top]:   # 가장 밝은 덩어리의 꼭대기로
            top -= 1
        if top >= WHITE_SKIP_AT:
            return _png(rgb) if flattened else (data, mime)
        near = np.abs(lum - top) <= 3
        out = np.empty_like(rgb)
        for c in range(3):
            white = int(np.median(rgb[..., c][near])) - WHITE_MARGIN
            if white < 180:   # 종이색이 아니다(강한 색 배경 등)
                return data, mime
            lut = np.minimum(255, np.rint(np.arange(256) * 255 / white)).astype(np.uint8)
            out[..., c] = lut[rgb[..., c]]
        log.info("그림 배경 보정 bg=%s flat=%s", top, flattened)
        return _png(out)
    except Exception as exc:  # noqa: BLE001 — 보정은 덤이다. 실패해도 AI가 준 그림을 그대로 쓴다
        log.warning("그림 배경 보정 실패 err=%s", type(exc).__name__)
        return data, mime


def _update(db, fid: str, rid: str | None, make, expect_source: str | None = None) -> bool:
    """running인 redraw를 make(redraw) 결과로 바꾼다. 요청이 바뀌었거나(rid) 그림이 사라졌거나 보낸 그림이 달라졌으면(expect_source) 하지 않는다."""
    with db.session() as s:
        p = s.execute(select(Problem).where(Problem.deleted_at.is_(None), Problem.content.contains(
            {"figures": [{"id": fid}]})).with_for_update()).scalar_one_or_none()
        fig = _find_figure(p, fid) if p is not None else None
        rd = (fig or {}).get("redraw") or {}
        if (fig is None or rd.get("state") != "running" or (rid is not None and rd.get("id") != rid)
                or (expect_source is not None and figure_source_ref(fig) != expect_source)):
            return False
        p.content = {**p.content, "figures": [dict(f, redraw=make(rd)) if f.get("id") == fid else f
                                              for f in p.content["figures"]]}
        _bump(p)
        s.commit()
        return True


def _failed(db, fid: str, rid: str | None, info: dict, usage: dict | None = None) -> None:
    _update(db, fid, rid, lambda rd: {**rd, "state": "failed", "error": info, "usage": usage,
                                      "finished_at": datetime.now(timezone.utc).isoformat()})


def handle_figure_redraw(db, store, redrawer, job) -> None:
    fid = job.target_id
    with db.session() as s:
        p = s.execute(select(Problem).where(Problem.deleted_at.is_(None), Problem.content.contains(
            {"figures": [{"id": fid}]}))).scalar_one_or_none()
        fig = _find_figure(p, fid) if p is not None else None
        rd = (fig or {}).get("redraw") or {}
        pinned = rd.get("source_ref")   # 요청 때 고정한 편집본. 이 기능 전에 만든 요청에는 없어 원본을 쓴다
        source_ref = pinned or (fig or {}).get("raw_ref")
        if fig is None or rd.get("state") != "running" or not source_ref:
            _refund(db, job, rd.get("requested_at"))   # 그 사이 지워졌거나 선생님이 취소했다: 부르지 않았으니 한도를 돌려준다
            return
        rid, memo, exam_id = rd.get("id"), rd.get("memo") or "", p.exam_id
        requested_at = rd.get("requested_at")
        page_id = s.get(Segment, p.segment_id).page_id
    if job.attempts > 1:   # 작업자가 도중에 죽어 다시 잡힌 작업: 이미 과금됐을 수 있어 부르지 않는다
        _failed(db, fid, rid, {"code": "interrupted", "message": "작업이 중간에 끊겨 확인하지 못했어요. 다시 시도해 주세요."})
        return
    obj = store.get(source_ref)
    if obj is None:
        _failed(db, fid, rid, fail_info(StorageError("MISSING_FIGURE")))
        _refund(db, job, requested_at)
        return
    sent, _ = deskew(obj[0])   # 사진에서 생긴 기울기는 코드로 먼저 편다(격자 그래프만, 아니면 원본 그대로)
    result, error = None, None
    with meter.collect() as calls:
        try:
            result = redrawer.redraw(sent, memo)
        except Exception as exc:  # noqa: BLE001 — 실패 종류만 남기고 그림에 사유를 적는다
            error = exc
        finally:   # 실패해도 이미 쓴 토큰은 남긴다
            record_job_usage(db, job, calls, exam_id=exam_id, page_id=page_id)
    usage = _usage(calls, result)
    log.info("그림 복원 figure=%s ok=%s", fid, error is None)
    if error is not None:
        _failed(db, fid, rid, fail_info(error), usage)
        if _not_billed(error, calls):
            _refund(db, job, requested_at)
        return
    try:
        drift = _drift(result.image, sent)
    except (OSError, ZeroDivisionError, ValueError):
        _failed(db, fid, rid, fail_info(LlmError("bad_response")), usage)
        return
    ref = new_id("img")
    image, mime = _whiten(result.image, result.mime_type)
    image, mime = flatten_fills(image, mime)   # 배경을 흰색으로 맞춘 뒤, 그라데이션으로 칠한 회색 면을 단색으로
    store.put(ref, image, mime)
    match = _line_match(image, sent)
    done = _update(db, fid, rid, lambda rd: {
        **rd, "state": "preview", "preview_ref": ref, "ratio_drift": drift, "line_match": match, "image_count": result.image_count,
        "usage": usage, "finished_at": datetime.now(timezone.utc).isoformat()}, expect_source=pinned)
    if not done:   # 만드는 사이 취소됐거나 보낸 그림이 달라졌다: 결과는 버린다(토큰은 이미 기록됨)
        _drop(store, ref)
        _failed(db, fid, rid, {"code": "source_changed", "message": "만드는 사이 그림이 바뀌어 결과를 쓰지 못했어요. 다시 시도해 주세요."}, usage)   # 아직 만드는 중으로 남아 있으면 실패로 닫는다


def mark_failed(db, job, exc: BaseException | None = None) -> None:
    """예상 못 한 오류(저장소 등)로 작업이 끝났을 때, 그림이 '만드는 중'에 멈춰 있지 않게 한다."""
    _failed(db, job.target_id, None, fail_info(exc))
