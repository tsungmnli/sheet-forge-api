"""한글 파일 만들기 요청·응답 모델 (설계 4장, 웹 REST API 설계 5.7)."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..core.preset_shape import PresetValue, PresetValueOut
from ..core.schemas_common import ErrorOut
from ..problems.schemas_content import ProblemIn


class ExportRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field("", max_length=200)
    preset: PresetValue | None = None
    problems: list[ProblemIn] = Field(default_factory=list)
    images: dict[str, str] = Field(default_factory=dict)   # ref → base64 PNG


class LayoutPreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preset: PresetValue | None = None


class ExportLinkOut(BaseModel):
    exam_id: str
    problem_id: str


class ExportRefOut(BaseModel):
    """경고가 가리키는 문제 하나: 화면에 보일 번호 글자와 문제 확인 화면 링크용 id."""
    problem_id: str
    exam_id: str
    label: str


class ExportItemOut(BaseModel):
    code: str
    severity: Literal["info", "warn", "error"]
    message: str
    problem_id: str | None = None
    where: str | None = None
    link: ExportLinkOut | None = None  # 문제 확인 화면으로 가는 링크용
    category: Literal["content", "layout", "setting", "info"] = "setting"
    refs: list[ExportRefOut] = Field(default_factory=list)


class ExportReportOut(BaseModel):
    status: Literal["ok", "warnings"]
    summary: str  # 한 줄 요약(쉬운 문장)
    items: list[ExportItemOut]
    stats: dict[str, Any]
    layout: dict[str, Any]
    effective_preset: PresetValueOut


class ExportFileOut(BaseModel):
    name: str
    size: int
    content_base64: str


class ExportOut(BaseModel):
    report: ExportReportOut
    file: ExportFileOut


HWPX_200 = {200: {"description": "format=json: 리포트와 base64 파일. format=hwpx: 파일 본문과 X-Export-* 헤더",
                  "content": {"application/vnd.hancom.hwpx": {"schema": {"type": "string", "format": "binary"}}},
                  "headers": {"X-Export-Status": {"schema": {"type": "string"}},
                              "X-Export-Warnings": {"schema": {"type": "integer"}},
                              "X-Export-Errors": {"schema": {"type": "integer"}}}}}
ERR_EXPORT = {404: {"model": ErrorOut, "description": "없거나 남의 것 (NOT_FOUND)"},
              409: {"model": ErrorOut, "description": "확인 안 끝난 문제 (NOT_CONFIRMED)"},
              422: {"model": ErrorOut, "description": "내보낼 문제 없음·잘못된 모양 (EMPTY_EXPORT, PRESET_INVALID, SOURCE_NUMBER_MISSING)"},
              503: {"model": ErrorOut, "description": "DB·저장소 연결 실패 (DEPENDENCY_UNAVAILABLE)"}}
