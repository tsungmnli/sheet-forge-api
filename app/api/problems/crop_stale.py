"""칸 영역을 고친 뒤에도 원본 크롭이 옛 범위로 남은 문제를 찾는다.

읽을 때 자른 범위를 ocr_meta.crop_bbox에 남긴다(worker/problems.py). 범위를 모르는 옛 문제는 찾지 못한다.
"""
from sqlalchemy import select

from ...db.models import Problem, Segment


# 다시 읽기가 하루 읽기 한도에서 쓰는 양(처음 읽기는 1). 단일 다시 읽기와 일괄 다시 읽기, 화면 안내가 같은 값을 쓴다.
REREAD_UNITS = 2


def is_stale(p: Problem, seg: Segment) -> bool:
    """원본 크롭을 자른 뒤에 칸 영역을 고쳤는가."""
    cb = (p.ocr_meta or {}).get("crop_bbox")
    return bool(cb) and len(cb) == len(seg.bbox) and any(abs(a - b) > 1e-6 for a, b in zip(cb, seg.bbox))


def has_work_to_lose(p: Problem) -> bool:
    """다시 읽으면 사라지는 것이 있는가: 확인 완료 상태이거나, 읽은 결과에서 내용을 고쳤다(그림은 다시 읽어도 남으니 뺀다).
    비교할 수 없으면 있다고 본다(물어보는 쪽이 안전하다)."""
    if p.status == "confirmed" or p.recognized is None:
        return True
    return {k: v for k, v in (p.content or {}).items() if k != "figures"} != p.recognized


def stale_rows(session, owner: str, page_id: str) -> list:
    """이 사진에서 영역을 고친 문제와 그 칸. 읽는 중인 문제는 뺀다."""
    rows = session.execute(
        select(Problem, Segment).join(Segment, Segment.id == Problem.segment_id)
        .where(Segment.page_id == page_id, Segment.deleted_at.is_(None), Problem.deleted_at.is_(None),
               Problem.owner_id == owner, Problem.status != "recognizing")
        .order_by(Segment.position, Segment.id)).all()
    return [(p, s) for p, s in rows if is_stale(p, s)]
