"""문제 칸 응답 모델 (웹 REST API 설계 5.3)."""
from pydantic import BaseModel

from ..core.schemas_common import ErrorOut
from .schemas_web import SegmentOut


class SegmentPatchOut(BaseModel):
    """PATCH /pages/{pid}/segments/{sid}: 한 칸을 고르거나 해제한 결과."""
    segment: SegmentOut
    picked_count: int  # 이 사진에서 고른 개수
    exam_picked_count: int  # 이 시험지 전체에서 고른 개수


class SegmentsPutOut(BaseModel):
    segments: list[SegmentOut]
    picked_count: int


ERR_SEGMENT = {404: {"model": ErrorOut, "description": "없거나 남의 것 (NOT_FOUND)"},
               409: {"model": ErrorOut, "description": "읽은 문제가 있는 칸 (SEGMENT_HAS_PROBLEM)"}}
ERR_SEGMENTS_PUT = {**ERR_SEGMENT, 422: {"model": ErrorOut, "description": "요청 형식 오류 (REQUEST_INVALID)"}}
ERR_RECORRECT = {404: {"model": ErrorOut, "description": "없거나 남의 것 (NOT_FOUND)"},
                 409: {"model": ErrorOut, "description": "처리 중 (PAGE_BUSY) · 원본 만료 (ORIGINAL_EXPIRED) · "
                                                         "옮긴 문제 있음 (PAGE_HAS_PROBLEMS)"},
                 422: {"model": ErrorOut, "description": "모서리 값 오류 (REQUEST_INVALID)"}}
