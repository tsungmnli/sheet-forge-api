"""문제 확인 화면 응답 모델 (웹 REST API 설계 5.4~5.5). OpenAPI 스펙에 응답 모양을 넣기 위한 것이다.

problem_view()가 만드는 dict와 키가 같다. content는 ContentOut으로 선언한다(README 6.3·6.4). 모르는 키는 그대로 통과시킨다.
"""
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_serializer

from ..core.schemas_common import ERR_COMMON, ErrorOut, _err

ProblemStatus = Literal["recognizing", "needs_review", "confirmed", "failed"]


# ---- 문제 내용(content) 응답 모델 (README 6.3·6.4) ----
class _OpenOut(BaseModel):
    """저장된 값에 모르는 키가 있어도 응답이 깨지지 않게 통과시킨다."""
    model_config = ConfigDict(extra="allow")


class TextInlineOut(_OpenOut):
    t: Literal["text"]
    v: str = ""
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    strike: bool | None = None
    conf: float | None = None


class MathInlineOut(_OpenOut):
    t: Literal["math"]
    latex: str = ""
    breaks: list[int] | None = None
    conf: float | None = None


class ImageInlineOut(_OpenOut):
    t: Literal["image"]
    ref: str | None = None
    conf: float | None = None


class BlankInlineOut(_OpenOut):
    """빈칸 네모. v는 네모 안에 들어갈 이름((가), (나) 등). 웹은 테두리 있는 글자로, 한글은 글자처럼 취급하는 사각형으로 낸다."""
    t: Literal["blank"]
    v: str = ""
    conf: float | None = None


InlineOut = Annotated[Union[TextInlineOut, MathInlineOut, ImageInlineOut, BlankInlineOut], Field(discriminator="t")]


class BoxLineOut(_OpenOut):
    inlines: list[InlineOut] = []


class StemBlockOut(_OpenOut):
    """type: paragraph(inlines) · box(title, paragraphs) · table(rows: 행 → 칸 → 조각 목록)."""
    type: str = "paragraph"
    inlines: list[InlineOut] = []
    title: str | None = None
    paragraphs: list[BoxLineOut] | None = None
    rows: list[list[list[InlineOut]]] | None = None

    @model_serializer(mode="wrap")
    def _tidy(self, handler):
        d = handler(self)
        for k in ("title", "paragraphs", "rows"):
            if d.get(k) is None:
                d.pop(k, None)
        if d.get("type") in ("box", "table", "figure") and not d.get("inlines"):
            d.pop("inlines", None)
        return d


class ChoicesOut(_OpenOut):
    items: list[list[InlineOut]] = []
    header: list[InlineOut] = []   # 표 모양 선택지의 열 머리글 한 줄(번호 없음)
    layout: str = "auto"


class PaletteColorOut(_OpenOut):
    hue: int                                  # 색상(0~179). 지울 색으로 고를 때 이 값을 보낸다
    rgb: str                                  # 견본 색 #rrggbb
    share: float = 0.0                        # 그림에서 차지하는 비율


class RedrawUsageOut(_OpenOut):
    """이번 생성 한 번이 쓴 토큰. total_tokens = 입력 + 출력 + 생각(image_output_tokens는 출력의 일부라 더하지 않는다)."""
    model: str | None = None
    status: str = "ok"
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    image_output_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0


class RedrawErrorOut(_OpenOut):
    code: str
    message: str                                  # 선생님께 보일 쉬운 문장
    detail: str | None = None                     # 차단 종류 이름(SAFETY 등)


class RedrawOut(_OpenOut):
    """그림 AI 복원 상태. running(만드는 중, 문제를 다시 불러 확인) · preview(미리보기, preview_ref) · failed(error) · applied(적용됨)."""
    id: str
    state: Literal["running", "preview", "failed", "applied"]
    memo: str = ""
    requested_at: str | None = None
    source_ref: str | None = None                 # AI에 보낸 그림(요청 때 화면에 보이던 편집본). /images/{ref}로 본다. 적용 뒤에도 되돌리기 위해 남는다
    preview_ref: str | None = None                # preview일 때만. /images/{ref}로 본다
    ratio_drift: float | None = None              # 원본과 가로세로 비율 차이(%). 크면 모양이 달라졌을 수 있다
    line_match: int | None = None                 # 보낸 그림과 선이 겹치는 정도(0~100). 낮으면 도형이 달라졌을 수 있다
    image_count: int | None = None                # 응답에 그림이 여러 장이면 마지막 것을 쓴다
    usage: RedrawUsageOut | None = None
    error: RedrawErrorOut | None = None


class FigureOut(_OpenOut):
    id: str
    kind: str = "crop"                       # crop(지금) · scene(후속)
    raw_ref: str | None = None
    clean_ref: str | None = None
    levels: dict[str, str | None] | None = None   # 정리 세기별 미리보기(1~4) → 이미지 ref
    clean_level: int | None = None                # 고른 세기(0 = 원본)
    clean_color: Literal["keep", "erase", "pick"] | None = None   # 색 처리: keep = 색 유지, erase = 색 필기 지움(없으면 erase), pick = 고른 색만 지움
    clean_hues: list[int] | None = None           # pick일 때 지운 색의 색상 값
    pick_ref: str | None = None                   # pick일 때 고른 색을 지운 정리본(지우개로 고쳐도 남는다)
    palette: list[PaletteColorOut] | None = None  # 그림의 주요 색 견본(없으면 색을 고를 수 없다)
    erased: bool = False                          # 낙서 지우개로 고치거나 AI로 복원한 그림이면 True(clean_ref가 그 결과)
    redrawn: bool = False                         # AI로 복원해 적용한 그림이면 True(erased도 True). 되돌리기는 POST …/redraw/undo
    redraw: RedrawOut | None = None               # 그림 AI 복원 상태(없으면 요청한 적 없음)
    use: Literal["raw", "clean"] = "clean"
    placement: Literal["after_stem", "after_choices"] = "after_stem"
    auto_placed: bool = False                     # 읽을 때 서버가 본문 속 자리를 정한 그림이면 True(사용자가 확인하거나 옮기면 해제)
    width_mm: float | None = None
    bbox: list[float] | None = None
    crop_url: str | None = None                   # 다른 문제에서 합쳐 온 그림의 원본 크롭 주소(범위 고치기용)
    caption: list[InlineOut] | None = None        # 그림 캡션(없으면 캡션 없음). 위치·정렬은 없으면 아래·가운데
    caption_pos: Literal["top", "bottom"] | None = None
    caption_align: Literal["left", "center", "right"] | None = None


class RemovedFigureOut(FigureOut):
    removed_at: str | None = None            # 지운 시각(ISO). 되살리기 목록 표시용


class ContentOut(_OpenOut):
    stem: list[StemBlockOut] = []
    choices: ChoicesOut = ChoicesOut()
    figures: list[FigureOut] = []


class ExtraCropOut(BaseModel):
    url: str
    label: str = ""


class ProblemSourceOut(BaseModel):
    page_id: str
    segment_id: str
    bbox: list[float]
    number: str | None = None
    kind: Literal["essay", "normal"] | None = None
    crop_url: str | None = None
    extra_crops: list[ExtraCropOut] = []   # 다른 문제를 합쳐 가져온 추가 원본 크롭
    crop_stale: bool = False   # 원본을 자른 뒤에 칸 영역을 고쳤다(다시 읽기로 새 범위를 반영)


class OcrOut(BaseModel):
    has_recognized: bool


class HintOut(BaseModel):
    path: str
    kind: Literal["low_confidence", "math_warning", "hwp_fix", "figure_choices", "figure_box",
                  "choices_table", "bogi_missing"]
    message: str | None = None


class ListMarkOut(BaseModel):
    """한글로 내보낼 때 목록 번호가 되는 문단(웹이 표시만 한다). path는 그 문단의 첫 조각."""
    path: str
    kind: Literal["list"]
    label: str = ""   # 사진에서 읽은 표식 글자: (i) 1. 가. ㄱ.
    group: int        # 같은 목록은 같은 번호(1부터)


class BlockerOut(BaseModel):
    path: str
    code: str
    message: str


class ChecksOut(BaseModel):
    can_confirm: bool
    blockers: list[BlockerOut]


class ProblemOut(BaseModel):
    id: str
    exam_id: str
    status: ProblemStatus
    version: int
    source: ProblemSourceOut
    content: ContentOut
    points: float | None = None
    ocr: OcrOut
    hints: list[HintOut]
    export_marks: list[ListMarkOut] = []           # 한글로 내보낼 때 목록이 되는 문단(저장하지 않고 읽을 때마다 계산)
    removed_figures: list[RemovedFigureOut] = []   # 지웠지만 되살릴 수 있는 그림
    checks: ChecksOut
    fail_reason: str | None = None                 # 읽기에 실패했을 때만: 왜 실패했는지 쉬운 문장
    poll_after_ms: int | None = None


class NeighborsOut(BaseModel):
    index: int
    total: int
    prev_id: str | None = None
    next_id: str | None = None


# 라우터 데코레이터용 공통 문서
ETAG_HEADER = {"ETag": {"description": "현재 version. 다음 수정 때 If-Match로 되돌려 보낸다.",
                        "schema": {"type": "string"}}}


ERR_WRITE = {**ERR_COMMON,
             409: _err("지금 상태에서는 할 수 없음 (PROBLEM_CONFIRMED, PROBLEM_BUSY, MATH_UNSUPPORTED)"),
             422: _err("요청 형식 오류 (REQUEST_INVALID, FIGURE_REF_INVALID, EMPTY_PROBLEM)")}
ERR_LOCKED = {**ERR_WRITE,
              412: _err("version이 낡음 (VERSION_CONFLICT)"),
              428: _err("If-Match 헤더 없음 (VERSION_REQUIRED)")}


def ok(code: int = 200) -> dict:
    """응답 헤더(ETag)를 스펙에 선언한다."""
    return {code: {"description": "문제 전체", "headers": ETAG_HEADER}}


# ---- 시험지 문제 탭 · 읽기 요청 · 한꺼번에 고르기 (설계 5.3~5.4) ----
ListState = Literal["not_read", "recognizing", "needs_review", "confirmed", "failed"]


class ProblemListItemOut(BaseModel):
    """시험지 '문제' 탭의 한 항목. 고른 칸 기준이라 읽기 전 칸도 not_read로 나온다."""
    segment_id: str
    page_id: str
    number: str | None = None
    kind: Literal["essay", "normal"] | None = None
    bbox: list[float]
    crop_url: str | None = None
    state: ListState
    problem_id: str | None = None
    preview: str
    preview_tex: str = ""
    badges: list[str]
    fail_reason: str | None = None                 # state가 failed일 때만


class ProblemListOut(BaseModel):
    items: list[ProblemListItemOut]
    poll_after_ms: int | None = None


class ReadSkippedOut(BaseModel):
    segment_id: str
    reason: Literal["not_found", "already_read", "not_picked"]


class ReadCreatedOut(BaseModel):
    id: str
    segment_id: str
    status: Literal["recognizing"]


class ReadOut(BaseModel):
    requested: int
    skipped: list[ReadSkippedOut]
    problems: list[ReadCreatedOut]
    poll_after_ms: int | None = None


class MarkOut(BaseModel):
    changed: int
    skipped: int
    picked_count: int


ERR_READ = {**ERR_COMMON,
            422: _err("요청 형식 오류 (REQUEST_INVALID, TOO_MANY_SEGMENTS)"),
            429: _err("하루 읽기 한도 (READ_LIMIT)")}
ERR_MARK = {**ERR_COMMON, 422: _err("칸 목록과 사진을 함께 지정함 (REQUEST_INVALID)")}
