"""웹 REST API 요청·응답 모델 (OpenAPI 스펙의 근거, 설계 5장).

poll_after_ms는 처리 중인 것이 있을 때만 값이 있고, 없으면 null이다(웹은 null이면 폴링을 멈춘다).
"""
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_serializer


class ExamCreateIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field("", max_length=200)
    student: str = Field("", max_length=100)
    memo: str = Field("", max_length=2000)
    source_label: str = Field("", max_length=100)


class ExamPatchIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str | None = Field(None, max_length=200)
    student: str | None = Field(None, max_length=100)
    memo: str | None = Field(None, max_length=2000)
    source_label: str | None = Field(None, max_length=100)


class PageOrderIn(BaseModel):
    page_ids: list[str] = Field(max_length=100)


class ProcessingOut(BaseModel):
    state: str  # queued | running | done | failed
    step: str | None = None  # correcting | segmenting
    message: str | None = None


class ExamOut(BaseModel):
    id: str
    title: str
    student: str
    memo: str
    source_label: str = ""
    version: int
    created_at: str
    updated_at: str
    page_count: int
    picked_count: int
    needs_review: int
    confirmed: int
    next_action: str  # upload | pick | read | review | wait | worksheet
    poll_after_ms: int | None = None


class ExamListOut(BaseModel):
    items: list[ExamOut]
    next_cursor: str | None = None


class PageOut(BaseModel):
    id: str
    exam_id: str
    order: int
    thumb_url: str
    processing: ProcessingOut
    picked_count: int
    version: int


class PageListOut(BaseModel):
    items: list[PageOut]
    poll_after_ms: int | None = None


class SegmentOut(BaseModel):
    id: str
    bbox: list[float]
    number: str | None = None
    kind: Literal["essay", "normal"] | None = None   # 논술형 여부. 모르면 null
    marked: bool


class ImageOut(BaseModel):
    original_url: str | None = None
    corrected_url: str | None = None
    width: int | None = None
    height: int | None = None


class PageDetailOut(PageOut):
    image: ImageOut
    correction: dict | None = None
    segments: list[SegmentOut]
    stale_segment_ids: list[str] = []   # 영역을 고쳐서 원본이 옛 범위인 문제의 칸(읽는 중인 문제는 뺀다)
    stale_read_cost: int = 0            # 모두 다시 읽을 때 쓰는 읽기 한도(화면이 남은 횟수와 견줄 때 쓴다)
    stale_edited_count: int = 0         # 그중 다시 읽으면 고친 내용·확인 완료를 잃는 문제 수(0이면 물어볼 필요가 없다)
    poll_after_ms: int | None = None


class PageRereadOut(BaseModel):
    requested: int                      # 다시 읽기를 시작한 문제 수
    problem_ids: list[str]
    poll_after_ms: int | None = None


class RecorrectIn(BaseModel):
    """사진 다시 보정하기. corners는 manual에서만 쓰며, 원본을 rotation만큼 돌린 사진 기준 0~1 비율이다
    (순서: 왼위·오른위·오른아래·왼아래)."""
    model_config = ConfigDict(extra="forbid")
    mode: Literal["auto", "none", "manual"]
    rotation: Literal[0, 90, 180, 270] = 0
    angle: float = Field(0.0, ge=-45.0, le=45.0)  # 보정이 끝난 결과에 더하는 미세 회전(시계 방향 °)
    corners: list[list[float]] | None = None


# ---- B2: 문제 칸·문제 요청 (웹 REST API 설계 5.3~5.5) ----
class SegmentPatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    marked: bool


class SegmentsMarkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    marked: bool
    segment_ids: list[str] | None = Field(None, max_length=500)
    page_id: str | None = None


class SegmentItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str | None = None
    bbox: list[float] = Field(min_length=4, max_length=4)
    number: str | None = Field(None, max_length=20)
    kind: Literal["essay", "normal"] | None = None   # 안 보내면 그대로 둔다


class SegmentsPutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    segments: list[SegmentItemIn] = Field(max_length=100)


class ReadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    segment_ids: list[str] | None = Field(None, max_length=500)  # 50 초과는 서비스가 TOO_MANY_SEGMENTS로 거절


# ---- PUT /problems/{id}/content 요청 모델 (README 6.3·6.4). 응답 ContentOut과 짝이다 ----
# 모르는 키는 통과시킨다(웹이 받은 값을 그대로 돌려 보내도 되게). 값 길이·그림 참조 검사는 problem_logic이 한다.
class _OpenIn(BaseModel):
    model_config = ConfigDict(extra="allow")


class TextInlineIn(_OpenIn):
    t: Literal["text"]
    v: str = ""
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    strike: bool | None = None
    conf: float | None = None


class MathInlineIn(_OpenIn):
    t: Literal["math"]
    latex: str = ""
    breaks: list[int] | None = None
    conf: float | None = None


class ImageInlineIn(_OpenIn):
    t: Literal["image"]
    ref: str | None = None
    conf: float | None = None


class BlankInlineIn(_OpenIn):
    """빈칸 네모. v는 네모 안에 들어갈 이름((가), (나) 등). 웹은 테두리 있는 글자로, 한글은 글자처럼 취급하는 사각형으로 낸다."""
    t: Literal["blank"]
    v: str = ""
    conf: float | None = None


InlineIn = Annotated[Union[TextInlineIn, MathInlineIn, ImageInlineIn, BlankInlineIn], Field(discriminator="t")]


class BoxLineIn(_OpenIn):
    inlines: list[InlineIn] = Field(default_factory=list)


class StemBlockIn(_OpenIn):
    """type: paragraph(inlines) · box(title, paragraphs) · table(rows: 행 → 칸 → 조각 목록)."""
    type: str = "paragraph"
    inlines: list[InlineIn] = Field(default_factory=list)
    title: str | None = None
    paragraphs: list[BoxLineIn] | None = None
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


class ChoicesIn(_OpenIn):
    items: list[list[InlineIn]] = Field(default_factory=list)
    header: list[InlineIn] = Field(default_factory=list)
    layout: str = "auto"


class FigureEditIn(_OpenIn):
    """그림은 서버가 만든 것만 있다. 요청에서는 use·placement·width_mm만 바뀐다(나머지는 받은 값 그대로 돌려 보내도 된다)."""
    id: str | None = None
    raw_ref: str | None = None
    clean_ref: str | None = None
    use: Literal["raw", "clean"] | None = None
    placement: Literal["after_stem", "after_choices"] | None = None
    width_mm: float | None = None
    caption: list[InlineIn] | None = None
    caption_pos: Literal["top", "bottom"] | None = None
    caption_align: Literal["left", "center", "right"] | None = None


class ContentPutBody(_OpenIn):
    stem: list[StemBlockIn] = Field(default_factory=list)
    choices: ChoicesIn | None = None
    figures: list[FigureEditIn] = Field(default_factory=list)


class ContentPutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: ContentPutBody
    points: float | None = Field(None, ge=0, le=1000)


class FigureRedrawIn(BaseModel):
    """그림 AI 복원 요청. memo는 선생님 한 줄 메모(색칠할 영역 등). 비워도 된다."""
    model_config = ConfigDict(extra="forbid")
    memo: str | None = Field("", max_length=300)   # 웹이 메모를 비우면 null로 온다. 비어도 기본 프롬프트로 만든다


class FigureAddIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bbox: list[float] = Field(min_length=4, max_length=4)
    placement: Literal["after_stem", "after_choices"] = "after_stem"
    width_mm: float | None = Field(None, ge=5, le=400)
    after: int | None = Field(None, ge=0, le=200)   # 본문 블록 번호. 이 블록 바로 아래에 그림 자리를 만든다(없으면 본문 맨 끝)
    box_block: int | None = Field(None, ge=0, le=200)   # 상자 블록 번호. 지정하면 그 상자 안에 그림 줄을 넣는다
    box_after: int | None = Field(None, ge=0, le=200)   # 상자 안 줄 번호. 이 줄 바로 아래에 넣는다(없으면 상자 맨 끝)


class ChoiceSplitIn(BaseModel):
    """그림 한 장을 선택지 그림으로 나눈다. boxes는 그림 안 비율 좌표 [x0,y0,x1,y1]이고 선택지 순서(①부터)다."""
    model_config = ConfigDict(extra="forbid")
    boxes: list[list[float]] = Field(min_length=2, max_length=10)
    width_mm: float | None = Field(None, ge=5, le=400)   # 비우면 내보낼 때 두 칸에 맞는 폭
    target: Literal["choices", "box", "sub"] = "choices"  # box = <보기>의 ㄱ·ㄴ…, sub = 소문항 (1)(2)…


class FigureCleanLevelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: int = Field(ge=0, le=4)   # 0 = 원본, 1~4 = 정리 세기
    color: Literal["keep", "erase"] | None = None   # 색 처리. 안 보내면 지금 값을 그대로 둔다


class FigureEraseColorsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: int = Field(ge=1, le=4)                         # 정리 세기
    hues: list[int] = Field(min_length=1, max_length=6)    # 지울 색의 색상 값(그림의 palette에 있는 것만)


class FigureRegionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bbox: list[float] = Field(min_length=4, max_length=4)


class ProblemMergeIn(BaseModel):
    """같은 시험지의 다른 문제 내용(문단·소문항·상자·표·그림)을 이 문제 뒤에 이어 붙인다."""
    model_config = ConfigDict(extra="forbid")
    source_ids: list[str] = Field(min_length=1, max_length=20)
    as_sub: bool = True            # 가져온 문제의 첫 문단을 소문항으로 바꾸고 배점도 함께 옮긴다
    remove_sources: bool = True    # 합친 뒤 원본 문제를 목록에서 뺀다(휴지통에서 복구 가능)
