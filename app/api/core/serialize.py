"""DB 행 → 응답 dict (웹 REST API 설계 4·5장)."""
from datetime import timezone

POLL_MS = 2000
# 브라우저가 보는 바깥 접두어. Ingress가 떼므로 앱 경로에는 붙이지 않는다(FastAPI root_path와 이미지 URL이 같이 쓴다).
API_PREFIX = "/api"


def iso(dt) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def image_url(ref):
    return f"{API_PREFIX}/images/{ref}" if ref else None


def is_active(processing) -> bool:
    return (processing or {}).get("state") in ("queued", "running")


def next_action(page_count: int, picked_count: int, unread_count: int, needs_review: int, confirmed: int,
                recognizing: int = 0, failed: int = 0) -> str:
    """시험지 화면의 '다음에 할 일'. 서버가 계산해 화면과 내보내기가 같은 규칙을 쓴다.
    확인할 문제가 있으면 그것이 먼저다. 읽는 중이면 기다리고(wait), 읽기 실패만 남았으면 다시 읽는다(read)."""
    if page_count == 0:
        return "upload"
    if picked_count == 0:
        return "pick"
    if unread_count > 0:
        return "read"
    if needs_review > 0:
        return "review"
    if recognizing > 0:
        return "wait"
    if failed > 0:
        return "read"
    return "worksheet"


def exam_out(exam, page_count, picked, active, needs_review=0, confirmed=0, unread=None, recognizing=0,
             failed=0) -> dict:
    page_count, picked = int(page_count), int(picked)
    needs_review, confirmed = int(needs_review), int(confirmed)
    unread = picked if unread is None else int(unread)  # 문제 수를 안 주면 고른 칸을 모두 안 읽은 것으로 본다
    return {"id": exam.id, "title": exam.title, "student": exam.student, "memo": exam.memo,
            "source_label": exam.source_label, "version": exam.version,
            "created_at": iso(exam.created_at), "updated_at": iso(exam.updated_at),
            "page_count": page_count, "picked_count": picked,
            "needs_review": needs_review, "confirmed": confirmed,
            "next_action": next_action(page_count, picked, unread, needs_review, confirmed, int(recognizing),
                                       int(failed)),
            "poll_after_ms": POLL_MS if int(active) else None}


def processing_out(p) -> dict:
    p = p or {}
    return {"state": p.get("state", "queued"), "step": p.get("step"), "message": p.get("message")}


def page_out(page, picked) -> dict:
    return {"id": page.id, "exam_id": page.exam_id, "order": page.position,
            "thumb_url": image_url(page.corrected_ref or page.original_ref),
            "processing": processing_out(page.processing), "picked_count": int(picked), "version": page.version}


def page_detail(page, picked, segments, stale_segment_ids=None, stale_edited_count=0, stale_read_cost=0) -> dict:
    d = page_out(page, picked)
    d.update({"image": {"original_url": image_url(page.original_ref), "corrected_url": image_url(page.corrected_ref),
                        "width": page.width, "height": page.height},
              "correction": page.correction,
              "segments": [{"id": s.id, "bbox": list(s.bbox), "number": s.number, "kind": s.kind, "marked": s.marked} for s in segments],
              "stale_segment_ids": list(stale_segment_ids or []), "stale_edited_count": int(stale_edited_count),
              "stale_read_cost": int(stale_read_cost),
              "poll_after_ms": POLL_MS if is_active(page.processing) else None})
    return d
