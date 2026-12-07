"""내보내기 요청의 문항 모델 (설계 4장). 라이브러리가 읽는 필드만 구조를 검사하고, 나머지 필드는 그대로 통과시킨다."""
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_serializer


class _Loose(BaseModel):
    model_config = ConfigDict(extra="allow")


class InlineIn(_Loose):
    t: str
    v: str | None = None
    latex: str | None = None
    breaks: list[int] | None = None


class ExportBoxLineIn(_Loose):
    inlines: list[InlineIn] = Field(default_factory=list)


class ExportStemBlockIn(_Loose):
    """type: paragraph(inlines) · box(title, paragraphs) · table(rows: 행 → 칸 → 조각 목록)."""
    type: str = "paragraph"
    inlines: list[InlineIn] = Field(default_factory=list)
    title: str | None = None
    paragraphs: list[ExportBoxLineIn] | None = None
    rows: list[list[list[InlineIn]]] | None = None

    @model_serializer(mode="wrap")
    def _tidy(self, handler):
        d = handler(self)
        for k in ("title", "paragraphs", "rows"):
            if d.get(k) is None:
                d.pop(k, None)
        if d.get("type") in ("box", "table", "figure") and not d.get("inlines"):
            d.pop("inlines", None)
        return d


class ExportChoicesIn(_Loose):
    items: list[list[InlineIn]] = Field(default_factory=list)
    header: list[InlineIn] = Field(default_factory=list)
    layout: str = "auto"


class ContentIn(_Loose):
    stem: list[ExportStemBlockIn] = Field(default_factory=list)
    choices: ExportChoicesIn | None = None
    figures: list[dict[str, Any]] = Field(default_factory=list)


class ProblemIn(_Loose):
    id: str
    status: str = ""
    content: ContentIn
