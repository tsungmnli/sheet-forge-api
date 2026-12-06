"""토큰 사용량 응답 모델."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class TokenTotalOut(BaseModel):
    calls: int
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    total_tokens: int
    image_output_tokens: int  # output_tokens 중 이미지 몫(더하지 않는다)
    latency_ms: int          # 호출 시간의 합(동시에 돈 호출이 있으면 실제 기다린 시간과 다르다)
    failed_calls: int        # calls 중 status가 ok가 아닌 호출
    failed_tokens: int       # total_tokens 중 그 호출들의 토큰
    unknown_calls: int       # failed_calls 중 토큰 수를 알 수 없는 호출(시간 초과·연결 끊김 등)
    cost_usd: float | None   # 추정 비용(단가를 아는 호출만). 청구액은 공급자 콘솔이 기준이다. 선생님 계정에는 null
    unpriced_calls: int      # calls 중 단가를 몰라 cost_usd에 빠진 호출. 0보다 크면 "이상"으로 보여 줄 것


class CallTotalOut(TokenTotalOut):
    call: str                # segment(문제 칸 나누기) | read(읽기) | repair(수식 고치기) | redraw(그림 AI 복원)


class ModelTotalOut(CallTotalOut):
    model: str


class StatusTotalOut(TokenTotalOut):
    status: str   # ok, unusable, timeout, network, rate_limit, server, bad_request, auth, blocked, empty, bad_response, error


class PageUsageOut(BaseModel):
    page_id: str
    order: int | None        # 지운 사진은 null
    deleted: bool
    total: TokenTotalOut
    by_call: list[CallTotalOut]


class RedrawCallOut(BaseModel):
    """그림 AI 복원 호출 한 번(= 이미지 모델 생성 1회)."""
    id: int
    created_at: str
    model: str
    status: str               # ok, blocked, timeout … (ok가 아니어도 토큰을 썼을 수 있다)
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    image_output_tokens: int  # output_tokens 중 이미지 몫(더하지 않는다)
    total_tokens: int
    latency_ms: int
    cost_usd: float | None    # 이 생성의 추정 비용. 모델 단가를 모르면 null


class FigureRedrawUsageOut(BaseModel):
    figure_id: str
    total: TokenTotalOut
    calls: list[RedrawCallOut]   # 오래된 것부터. 다시 만들 때마다 한 줄씩 늘어난다


class ExamUsageOut(BaseModel):
    exam_id: str
    total: TokenTotalOut
    pages: list[PageUsageOut]
    unassigned: TokenTotalOut         # 사진을 알 수 없는 기록
    by_model: list[ModelTotalOut]     # 개발자용: 호출 종류·모델별
    by_status: list[StatusTotalOut]   # 개발자용: 어떤 실패가 토큰을 썼는지
    coverage: Literal["partial"]      # 서버가 아는 것만 센 값이라 청구액과 다를 수 있다
    last_recorded_at: str | None      # 개발자용: 기록이 들어오는지 확인


class QuotaOut(BaseModel):
    limit: int
    used: int
    remaining: int


class RedrawEstimateOut(BaseModel):
    """그림 한 장 예상 비용. 실제 값은 그림·메모에 따라 달라진다."""
    model: str
    basis: Literal["history", "default"]   # history: 최근 성공한 생성의 평균, default: 기록이 없어 대략값(1K 이미지 기준)
    sample_size: int
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    image_output_tokens: int
    total_tokens: int
    cost_usd: float | None     # 모델 단가를 모르면 null


class RedrawQuotaOut(QuotaOut):
    estimate: RedrawEstimateOut


class TodayUsageOut(BaseModel):
    day: str                   # 한국 시간 기준 날짜
    resets_at: str             # 한도가 다시 차는 시각(다음 날 한국 시간 0시)
    redraw: RedrawQuotaOut     # 그림 AI 복원 횟수
    read: QuotaOut             # 문제 읽기(다시 읽기는 2로 센다)
    total: TokenTotalOut       # 오늘 쓴 토큰·추정 비용


class OthersOut(BaseModel):
    exam_count: int
    total: TokenTotalOut


class ExamCompareItemOut(BaseModel):
    exam_id: str
    title: str | None          # 영구 삭제된 시험지는 null
    student: str | None
    state: Literal["active", "trash", "purged"]
    page_count: int            # 지금 남아 있는 사진 수
    total: TokenTotalOut
    by_call: list[CallTotalOut]
    cost_per_page_usd: float | None   # 사진 한 장당 추정 비용(사진이 없으면 null)
    last_used_at: str | None


class ExamCompareOut(BaseModel):
    days: int
    since: str
    sort: Literal["cost", "tokens", "recent"]
    total: TokenTotalOut        # 기간 전체 = exams 합 + others + unassigned
    exams: list[ExamCompareItemOut]
    others: OthersOut           # limit 밖의 시험지
    unassigned: TokenTotalOut   # 시험지를 알 수 없는 기록
    coverage: Literal["partial"]


class UserUsageItemOut(BaseModel):
    owner_id: str
    email: str | None           # 계정 행이 없는 기록(로그인을 끈 개발 구성 등)은 null
    role: Literal["teacher", "developer"] | None
    total: TokenTotalOut        # 비용은 total.cost_usd. 단가를 모르는 호출은 빠진 값이다(total.unpriced_calls)
    redraw_calls: int           # 그림 AI 복원 호출 수(실패 포함)
    last_used_at: str | None


class UnpricedModelOut(BaseModel):
    call: str
    model: str
    calls: int                  # 단가가 없어 합계에서 빠진 호출 수


class UserUsageOut(BaseModel):
    days: int
    since: str
    total: TokenTotalOut        # 기간 전체(모든 계정). users + others_users의 합과 같다
    users: list[UserUsageItemOut]
    others_users: int           # limit 밖의 계정 수
    unpriced: list[UnpricedModelOut]   # 비어 있지 않으면 total.cost_usd는 실제보다 작다
    coverage: Literal["partial"]


class PriceOut(BaseModel):
    model: str
    input: float
    output: float               # 글·생각 출력
    image_output: float | None  # null이면 output 단가를 쓴다
    source: Literal["default", "env"]


class ModelPricedOut(BaseModel):
    use: str                    # segment | read | reread | redraw
    model: str
    priced: bool                # false면 이 호출의 비용은 계산에서 빠진다


class PricesOut(BaseModel):
    unit: str
    prices: list[PriceOut]
    models: list[ModelPricedOut]
    config_error: str | None    # SHEET_FORGE_MODEL_PRICES 형식 오류(이때는 코드 기본값만 쓴다)


class LedgerItemOut(BaseModel):
    """LLM 호출 한 번(usage_events 한 줄). 문제 내용·프롬프트·그림은 담지 않는다."""
    id: int
    created_at: str
    job_kind: str             # 작업 종류(page_process·problem_read·problem_reread·figure_redraw…)
    call: str                 # segment | read | repair | redraw
    model: str
    status: str
    exam_id: str | None
    page_id: str | None
    target_id: str
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    image_output_tokens: int
    total_tokens: int
    latency_ms: int
    cost_usd: float | None    # 모델 단가를 모르면 null


class LedgerOut(BaseModel):
    items: list[LedgerItemOut]    # 최신순
    next_cursor: int | None       # 다음 쪽은 ?cursor=이 값
    total: TokenTotalOut          # 거른 조건 전체의 합계(쪽과 상관없음)


class PromptImageOut(BaseModel):
    ref: str
    bytes: int
    mime_type: str
    width: int | None
    height: int | None


class RedrawPromptOut(BaseModel):
    """과금 없이 보는 '지금 누르면 보낼 내용'."""
    engine: str                   # fake | real
    model: str
    prompt_version: str
    memo: str                     # 정리된 메모(줄바꿈·연속 공백은 한 칸)
    prompt: str                   # 모델에 보낼 글 전체
    prompt_chars: int
    image: PromptImageOut | None  # 함께 보낼 그림 = 화면에 보이는 편집본(없으면 null)
    would_bill: bool              # real일 때만 과금
    can_request: bool
    blockers: list[str]           # 지금 요청하면 막히는 이유(FIGURE_NOT_READY·REDRAW_BUSY·REDRAW_APPLIED·REDRAW_LIMIT)
    remaining_today: int
    estimate: RedrawEstimateOut



class EditBucketOut(BaseModel):
    key: str                      # same | high | mid | low | far
    label: str
    count: int


class EditSegmentsOut(BaseModel):
    ai_total: int                 # AI가 처음 잡은 칸(지운 칸 포함)
    removed: int                  # 그중 선생님이 지운 칸
    kept: int                     # 그중 남은 칸
    buckets: list[EditBucketOut]  # 남은 칸의 AI 영역↔지금 영역 겹침 비율 구간(kept의 합)
    no_ai: int                    # ai_bbox가 없는 칸(옛 칸·직접 추가한 칸)


class EditKindOut(BaseModel):
    kind: str                     # text | math | choices | paragraphs
    edited: int
    of: int


class EditConvertedOut(BaseModel):
    problems: int                 # 전환 횟수가 집계된 문제(A-1 이후 확인한 문제)
    problems_with: int            # 그중 전환이 있었던 문제
    math_to_text: int
    text_to_math: int


class EditProblemsOut(BaseModel):
    read: int                     # 읽은 문제
    confirmed: int                # 확인해서 고친 조각 수가 집계된 문제
    touched: int                  # 그중 하나라도 고친 문제
    kinds: list[EditKindOut]
    converted: EditConvertedOut


class EditReportOut(BaseModel):
    since: datetime | None
    segments: EditSegmentsOut
    problems: EditProblemsOut


class EditCaseOut(BaseModel):
    pattern: str                  # text→blank | blank→text | text→math | math→text | math_split | math_merge | math_boundary | space_fix | points_moved | para_split | para_merge | text_moved | ai_missed | ai_extra | math_edit | text_edit | mixed_edit | block_type | choice_split | choice_merge | choice_edit | other
    where: str                    # stem/<블록 번호> 또는 choices/<번호>
    block: str                    # 블록 종류
    label: bool                   # 바뀐 글이 (가)·①·1. 같은 번호·라벨
    chars: int | None = None      # math_edit·text_edit에서 달라진 글자 수
    diff: dict | None = None      # 바뀐 곳만 {pre, b, a, post}(표시용 문자열, 수식은 $…$). 한쪽이 비면 null
    before: list[dict]            # AI가 읽은 조각 [{t, v}]
    after: list[dict]             # 선생님이 확인한 조각
    moved_to: dict | None = None  # text_moved만: 도착 쪽 {where, block, segs}(출발 쪽은 위 segs)
    segs: list[dict] = []         # 화면용 diff 조각 [{k: eq|del|add, t: text|math|blank|image|br|space|cut, v}] (공백은 비교에서 뺌, 띄어쓰기만 다르면 space 표시)
    ctx_before: str               # 고친 곳 앞 조각 3개(확인한 쪽 기준, 빈칸은 □)
    ctx_after: str
    resolved: bool = False        # 프롬프트에 반영했다고 표시한 사례(옛 패턴 표시 포함. 그 뒤 문제가 바뀌었으면 false)
    ignored: bool = False         # 선생님 실수로 보고 제외한 사례
    idx: int = 0                  # 이 문제 사례 목록에서의 자리(제외 표시에 쓴다)


class EditPatternOut(BaseModel):
    pattern: str
    count: int                    # 바뀐 구간 수
    problems: int                 # 그 패턴이 있는 문제 수
    by_prompt: dict[str, int]     # 읽기 프롬프트 버전별 구간 수


class EditProblemCasesOut(BaseModel):
    problem_id: str
    exam_id: str
    crop_ref: str | None          # 원본 사진 crop
    crop_url: str | None = None   # 개발자 전용 crop 이미지 주소(GET /usage/edits/crop/{ref})
    updated_at: datetime
    model: str | None
    prompt: str | None            # 읽기 프롬프트 버전(ocr_meta.prompt)
    repair_prompt: str | None
    tier: str | None
    segment_origin: str | None = None   # 칸 출처: ai(AI가 잡음) | manual(직접 추가) | null(옛 칸 등 모름)
    cases: list[EditCaseOut]      # 이 문제에서 바뀐 구간 전부(pattern으로 걸러도 같은 문제의 다른 사례는 함께 나온다)


class EditCasesOut(BaseModel):
    since: datetime | None
    scanned: int                  # 살펴본 확인 문제 수(최근순, 최대 3000)
    truncated: bool               # 3000을 넘어 오래된 것을 뺐는지
    patterns: list[EditPatternOut]  # 구간 수 많은 순. prompt로 거른 살펴본 전체(pattern과 무관)
    resolved_cases: int           # 살펴본 전체(prompt로 거른)에서 반영 완료로 표시된 구간 수
    ignored_cases: int            # 그중 반영 완료는 아니고 선생님 실수로 제외된 구간 수
    total_problems: int           # pattern·prompt·resolved에 맞는 문제 수
    page: int
    page_size: int
    problems: list[EditProblemCasesOut]


class EditResolveItemIn(BaseModel):
    problem_id: str = Field(max_length=40)
    idxs: list[int] = Field(default_factory=list, max_length=100)       # 사례(idx) 단위(권장)
    patterns: list[str] = Field(default_factory=list, max_length=30)    # 옛 방식: 패턴 단위(그 문제의 같은 패턴 사례가 모두 걸린다)

    @model_validator(mode="after")
    def _need_one(self):
        if not self.idxs and not self.patterns:
            raise ValueError("idxs 또는 patterns 중 하나는 있어야 합니다")
        return self


class EditResolveIn(BaseModel):
    items: list[EditResolveItemIn] = Field(min_length=1, max_length=50)
    resolved: bool = True         # false면 반영 완료 표시를 푼다


class EditResolveOut(BaseModel):
    updated: int                  # 처리한 문제 수(없거나 확인하지 않은 문제는 건너뜀)


class EditIgnoreItemIn(BaseModel):
    problem_id: str = Field(max_length=40)
    idxs: list[int] = Field(min_length=1, max_length=100)


class EditIgnoreIn(BaseModel):
    items: list[EditIgnoreItemIn] = Field(min_length=1, max_length=50)
    ignored: bool = True          # false면 제외를 푼다
