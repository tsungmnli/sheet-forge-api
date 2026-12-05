"""수식 점검 응답 모델 (웹 REST API 설계 5.6)."""
from typing import Literal

from pydantic import BaseModel


class MathResultOut(BaseModel):
    status: Literal["ok", "warn", "unsupported"]
    message: str | None = None
    est_width: float | None = None  # 기준 글자 크기 대비 폭(em). unsupported면 null


class MathCheckOut(BaseModel):
    results: list[MathResultOut]
