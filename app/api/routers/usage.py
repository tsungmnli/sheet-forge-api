"""토큰 사용량·비용 조회."""
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..usage import usage_service as svc
from ...db.ids import is_valid_id
from ...db.models import Problem
from ..core.deps import (ROLE_DEVELOPER, current_role, current_user, get_now, get_session, get_settings, get_store,
                         require_developer)
from ..core.errors import ApiError
from ..core.schemas_common import ERR_COMMON, _err
from ..usage.edit_cases import build_cases, mark_ignored, mark_resolved
from ..usage.edit_report import build_report
from ..usage.schemas_usage import (EditCasesOut, EditIgnoreIn, EditReportOut, EditResolveIn, EditResolveOut, ExamCompareOut, ExamUsageOut, FigureRedrawUsageOut, LedgerOut, PricesOut, TodayUsageOut,
                             UserUsageOut)
from ..core.settings import Settings

router = APIRouter()


def _for_role(body: dict, role: str) -> dict:
    """선생님 계정이면 금액 필드를 null로 내린다(svc.hide_costs)."""
    return body if role == ROLE_DEVELOPER else svc.hide_costs(body)


@router.get("/exams/{exam_id}/usage", response_model=ExamUsageOut, responses=ERR_COMMON)
def get_exam_usage(exam_id: str, owner: str = Depends(current_user), session: Session = Depends(get_session),
                   settings: Settings = Depends(get_settings), role: str = Depends(current_role)):
    """이 시험지가 쓴 LLM 토큰과 추정 비용: 전체, 사진별, 호출 종류·모델별, 결과별(실패 포함). 문제 읽기 토큰은 그 문제가 있던 사진에 더한다.
    서버가 기록한 호출만 합산하므로 공급자 청구액과 다를 수 있다(coverage=partial). 단가를 모르는 호출은 unpriced_calls로 센다."""
    return _for_role(svc.exam_usage(session, settings, owner, exam_id), role)


@router.get("/problems/{pid}/figures/{fid}/redraw/usage", response_model=FigureRedrawUsageOut, responses=ERR_COMMON)
def get_figure_redraw_usage(pid: str, fid: str, owner: str = Depends(current_user),
                            session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
                            role: str = Depends(current_role)):
    """이 그림을 AI로 만들 때마다 쓴 토큰·추정 비용(생성 한 번 = 한 줄)과 합계. 이미지 출력 토큰은 따로 나온다.
    실패한 호출도 포함한다(응답을 못 받은 호출은 토큰 0으로 남아 실제보다 적을 수 있다)."""
    return _for_role(svc.figure_redraw_usage(session, settings, owner, pid, fid), role)


@router.get("/usage/today", response_model=TodayUsageOut)
def get_today_usage(owner: str = Depends(current_user), session: Session = Depends(get_session),
                    settings: Settings = Depends(get_settings), now: datetime = Depends(get_now),
                    role: str = Depends(current_role)):
    """오늘(한국 시간) 남은 그림 AI 복원·읽기 횟수, 그림 한 장 예상 비용, 오늘 쓴 토큰·추정 비용.
    웹은 그림 버튼 옆에 '오늘 n번 남음'을 보여 줄 때 쓴다. 금액은 개발자 계정에만 나오고 선생님 계정에는 null이다."""
    return _for_role(svc.today_usage(session, settings, owner, now), role)


@router.get("/usage/exams", response_model=ExamCompareOut)
def compare_exam_usage(days: int = Query(30, ge=1, le=365), sort: Literal["cost", "tokens", "recent"] = "cost",
                       limit: int = Query(50, ge=1, le=200), owner: str = Depends(current_user),
                       session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
                       now: datetime = Depends(get_now), role: str = Depends(current_role)):
    """최근 days일 동안 토큰을 쓴 시험지끼리 비교(비용·토큰·최근 순). 사진 한 장당 비용과 호출 종류별 합계를 함께 준다.
    기간 안에 쓴 것만 센다. limit 밖의 시험지는 others로 합쳐 total이 항상 맞는다. 휴지통·영구 삭제된 시험지도 쓴 만큼 나온다."""
    return _for_role(svc.exam_comparison(session, settings, owner, days, sort, limit, now), role)


_FORBIDDEN = {403: _err("개발자 계정이 아님 (FORBIDDEN)")}


@router.get("/usage/prices", response_model=PricesOut, responses=_FORBIDDEN)
def get_prices(owner: str = Depends(require_developer), settings: Settings = Depends(get_settings)):
    """개발자 전용(아니면 403): 비용 계산에 쓰는 단가표(100만 토큰당 USD)와, 지금 설정된 모델 중 단가가 없어 비용이 빠지는 것."""
    return svc.prices_info(settings)


@router.get("/usage/users", response_model=UserUsageOut, responses=_FORBIDDEN)
def get_user_usage(days: int = Query(30, ge=1, le=365), limit: int = Query(100, ge=1, le=500),
                   owner: str = Depends(require_developer), session: Session = Depends(get_session),
                   settings: Settings = Depends(get_settings), now: datetime = Depends(get_now)):
    """개발자 전용(아니면 403): 최근 days일 계정(선생님)별 AI 사용량과 추정 비용(USD). 모든 계정이 대상이고, 비용 큰 순이다.
    단가를 모르는 모델은 unpriced에 따로 나오며 그만큼 total.cost_usd가 작다."""
    return svc.user_usage(session, settings, days, limit, now)


@router.get("/usage/edits", response_model=EditReportOut, responses=_FORBIDDEN)
def get_edit_report(days: int | None = Query(None, ge=1, le=3650), owner: str = Depends(require_developer),
                    session: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """개발자 전용(아니면 403): 선생님이 고친 양. 영역은 AI가 처음 잡은 칸과 지금 칸의 겹침 비율, 내용은 조각 종류별 고친 비율과 수식↔글자 전환.
    days를 빼면 전체 기간이다. 모든 계정을 합친 숫자만 나오고 문제 내용·계정은 없다. ai_bbox·converted는 기능이 들어간 뒤 만든 것부터 있다."""
    since = now - timedelta(days=days) if days else None
    return build_report(session, since)


@router.get("/usage/edits/cases", response_model=EditCasesOut, responses=_FORBIDDEN)
def get_edit_cases(days: int | None = Query(None, ge=1, le=3650), pattern: str | None = Query(None, max_length=20),
                   prompt: str | None = Query(None, max_length=40), page: int = Query(1, ge=1),
                   page_size: int = Query(10, ge=1, le=50), resolved: Literal["hide", "all"] = Query("hide"),
                   origin: Literal["ai", "manual", "unknown"] | None = Query(None),
                   owner: str = Depends(require_developer), session: Session = Depends(get_session),
                   now: datetime = Depends(get_now)):
    """개발자 전용(아니면 403): 선생님이 고친 사례. AI가 읽은 결과와 확인한 결과를 비교해 바뀐 구간마다 패턴을 붙인다.
    patterns는 살펴본 전체(최근 확인 문제 최대 3000개)의 패턴별 건수, problems는 pattern을 가진 문제를 문제 단위로 묶어 page_size개씩 준다.
    resolved=hide(기본)면 프롬프트에 반영했다고 표시한 구간은 뺀다. all이면 resolved 표시를 달아 함께 준다.
    origin으로 칸 출처(ai | manual | unknown)를 거른다. 문제마다 segment_origin이 붙는다.
    모든 계정이 대상이고 문제 내용이 나온다. 확인한 문제만 본다."""
    return build_cases(session, now - timedelta(days=days) if days else None, pattern, prompt, page, page_size, resolved, origin)


@router.get("/usage/edits/crop/{ref}", responses={**_FORBIDDEN, 404: _err("사진 없음 (NOT_FOUND)")})
def get_edit_crop(ref: str, request: Request, owner: str = Depends(require_developer),
                  session: Session = Depends(get_session), store=Depends(get_store)):
    """개발자 전용(아니면 403): 수정 사례에 붙은 문제 사진(crop). 모든 계정의 살아 있는 문제 것이 열린다(소유자 확인 없음)."""
    if not is_valid_id(ref, "img"):
        raise ApiError(404, "NOT_FOUND")
    if session.execute(select(Problem.id).where(Problem.deleted_at.is_(None), Problem.crop_ref == ref).limit(1)).first() is None:
        raise ApiError(404, "NOT_FOUND")
    cache, tag = "private, max-age=86400, immutable", f'"{ref}"'   # ref는 한 번 만들면 바뀌지 않는다
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers={"ETag": tag, "Cache-Control": cache})
    obj = store.get(ref)
    if obj is None:
        raise ApiError(404, "NOT_FOUND")
    return Response(obj[0], media_type=obj[1], headers={"ETag": tag, "Cache-Control": cache})


@router.post("/usage/edits/cases/resolved", response_model=EditResolveOut, responses=_FORBIDDEN)
def post_edit_cases_resolved(body: EditResolveIn, owner: str = Depends(require_developer),
                             session: Session = Depends(get_session)):
    """개발자 전용(아니면 403): 문제별 사례(idxs)를 "프롬프트에 반영 완료"로 표시한다(resolved=false면 표시를 푼다).
    patterns는 옛 방식(그 문제의 같은 패턴 사례가 모두 걸린다)이라 화면은 idxs를 쓴다. 옛 방식으로 표시된 것도 계속 읽힌다.
    표시한 뒤 그 문제를 다시 고치면(updated_at이 바뀌면) 표시는 저절로 풀려 다시 사례에 나온다."""
    return {"updated": mark_resolved(session, body.items, body.resolved)}


@router.post("/usage/edits/cases/ignored", response_model=EditResolveOut, responses=_FORBIDDEN)
def post_edit_cases_ignored(body: EditIgnoreIn, owner: str = Depends(require_developer),
                            session: Session = Depends(get_session)):
    """개발자 전용(아니면 403): 선생님이 잘못 고친 사례(idx)를 제외한다(ignored=false면 제외를 푼다). 기본 조회에서 빠진다.
    제외한 뒤 그 문제를 다시 고치면(updated_at이 바뀌면) 표시는 저절로 풀린다."""
    return {"updated": mark_ignored(session, body.items, body.ignored)}


def ledger_filters(since: datetime | None = Query(None, description="이 시각부터(포함). ISO 8601"),
                   until: datetime | None = Query(None, description="이 시각 전까지"),
                   exam_id: str | None = Query(None, max_length=40), page_id: str | None = Query(None, max_length=40),
                   call: str | None = Query(None, max_length=10), status: str | None = Query(None, max_length=20),
                   model: str | None = Query(None, max_length=64),
                   job_kind: str | None = Query(None, max_length=20)) -> dict:
    return {"since": since, "until": until, "exam_id": exam_id, "page_id": page_id, "call": call, "status": status,
            "model": model, "job_kind": job_kind}


@router.get("/usage/events", response_model=LedgerOut, responses=_FORBIDDEN)
def get_ledger(filters: dict = Depends(ledger_filters), limit: int = Query(100, ge=1, le=500),
               cursor: int | None = Query(None, ge=1), owner: str = Depends(require_developer),
               session: Session = Depends(get_session), settings: Settings = Depends(get_settings)):
    """개발자 전용(아니면 403) 호출 원장: LLM 호출 한 번이 한 줄(실패 포함), 최신순. 기간·시험지·사진·호출 종류·결과·모델로 거른다.
    total은 거른 조건 전체의 합계다. 본인 기록만 나온다."""
    return svc.ledger(session, settings, owner, filters, limit, cursor)


@router.get("/usage/events.csv", response_class=Response,
            responses={**_FORBIDDEN, 200: {"content": {"text/csv": {}}, "description": "호출 원장 CSV(UTF-8 BOM)",
                             "headers": {"X-Usage-Truncated": {"description": "최대 줄 수에서 잘렸으면 true",
                                                               "schema": {"type": "string"}}}}})
def get_ledger_csv(filters: dict = Depends(ledger_filters), owner: str = Depends(require_developer),
                   session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
                   now: datetime = Depends(get_now)):
    """개발자 전용(아니면 403). 호출 원장을 CSV로 내려받는다(조건은 /usage/events와 같다, 최신순). 엑셀에서 바로 열린다.
    SHEET_FORGE_MAX_USAGE_CSV_ROWS(기본 5만 줄)를 넘으면 잘리고 X-Usage-Truncated: true가 붙는다. 기간을 나눠 받으면 된다."""
    body, truncated = svc.ledger_csv(session, settings, owner, filters)
    name = f"sheet-forge-usage-{now.strftime('%Y%m%d')}.csv"
    return Response(body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"',
                             "X-Usage-Truncated": "true" if truncated else "false"})

