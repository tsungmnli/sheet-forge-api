"""여러 라우터가 같이 쓰는 오류 응답 모델과 문서."""
from typing import Any

from pydantic import BaseModel


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[Any] = []
    retryable: bool = False
    request_id: str | None = None


class ErrorOut(BaseModel):
    error: ErrorBody


def _err(desc: str) -> dict:
    return {"model": ErrorOut, "description": desc}

ERR_COMMON = {404: _err("없거나 남의 것 (NOT_FOUND)")}
