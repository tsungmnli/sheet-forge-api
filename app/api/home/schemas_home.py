"""홈·학생·휴지통 응답 모델 (웹 REST API 설계 5.1·5.9)."""
from typing import Literal

from pydantic import BaseModel


# ---- 홈, 학생 ----
class NextProblemOut(BaseModel):
    exam_id: str
    problem_id: str


class TodoOut(BaseModel):
    needs_review: int
    recognizing: int
    failed: int
    next_problem: NextProblemOut | None = None  # 확인할 문제가 없으면 null


class HomeOut(BaseModel):
    todo: TodoOut


class StudentsOut(BaseModel):
    items: list[str]


# ---- 휴지통 ----
class TrashItemOut(BaseModel):
    type: Literal["exam", "page", "problem", "worksheet"]
    id: str
    label: str
    deleted_at: str
    purge_at: str  # 보관 기간이 끝나 영구 삭제되는 시각


class TrashListOut(BaseModel):
    items: list[TrashItemOut]


class RestoreOut(BaseModel):
    type: str
    id: str
    restored: dict[str, int]  # 종류별로 되살린 개수 (같이 지운 것 포함)
