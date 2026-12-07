"""A-2: 선생님이 고친 양 집계(읽기 전용). 좌표와 숫자만 읽는다. 문제 내용·글자·계정은 읽지 않는다.

영역: segments.ai_bbox(AI가 처음 잡은 영역)와 bbox(지금 영역)를 겹침 비율(IoU)로 비교한다.
  ai_bbox가 없는 칸(옛 칸·직접 추가한 칸)은 비교할 수 없어 개수만 센다.
내용: problems.ocr_meta.edits(확인할 때 센 값)를 모아 조각 종류별 고친 비율과 수식↔글자 전환을 낸다.
"""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import Problem, Segment
from ..problems.edit_stats import ALL_KINDS

KINDS = ("text", "math", "choices", "paragraphs")
# 겹침 비율 구간(위에서부터 처음 맞는 구간). key는 화면이 색을 고를 때 쓴다.
BUCKETS = (("same", "그대로", 0.999), ("high", "0.9 이상", 0.9), ("mid", "0.7~0.9", 0.7),
           ("low", "0.5~0.7", 0.5), ("far", "0.5 미만", 0.0))


def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _segments(session: Session, since: datetime | None) -> dict:
    q = select(Segment.bbox, Segment.ai_bbox, Segment.deleted_at, Segment.deleted_with)
    if since:
        q = q.where(Segment.created_at >= since)
    rows = session.execute(q).all()
    ai = [r for r in rows if r.ai_bbox]
    kept = [r for r in ai if r.deleted_at is None]
    counts = dict.fromkeys((b[0] for b in BUCKETS), 0)
    for r in kept:
        v = iou(r.ai_bbox, r.bbox)
        counts[next(k for k, _, lo in BUCKETS if v >= lo)] += 1
    return {"ai_total": len(ai),
            "removed": sum(1 for r in ai if r.deleted_at is not None and r.deleted_with == "edit"),
            "kept": len(kept),
            "buckets": [{"key": k, "label": label, "count": counts[k]} for k, label, _ in BUCKETS],
            "no_ai": sum(1 for r in rows if not r.ai_bbox and r.deleted_at is None)}


def _problems(session: Session, since: datetime | None) -> dict:
    q = select(Problem.ocr_meta).where(Problem.deleted_at.is_(None), Problem.recognized.is_not(None))
    if since:
        q = q.where(Problem.updated_at >= since)   # 최근에 고친(다시 저장한) 문제 기준
    edits = [(m or {}).get("edits") for (m,) in session.execute(q).all()]
    done = [e for e in edits if e]
    conv = [e["converted"] for e in done if e.get("converted")]
    return {"read": len(edits), "confirmed": len(done),
            "touched": sum(1 for e in done if any(e["edited"].get(k, 0) for k in ALL_KINDS)),
            "kinds": [{"kind": k, "edited": sum(e["edited"].get(k, 0) for e in done),
                       "of": sum(e["of"].get(k, 0) for e in done)} for k in KINDS],
            "converted": {"problems": len(conv),
                          "problems_with": sum(1 for c in conv if c.get("math_to_text") or c.get("text_to_math")),
                          "math_to_text": sum(c.get("math_to_text", 0) for c in conv),
                          "text_to_math": sum(c.get("text_to_math", 0) for c in conv)}}


def build_report(session: Session, since: datetime | None) -> dict:
    return {"since": since, "segments": _segments(session, since), "problems": _problems(session, since)}
