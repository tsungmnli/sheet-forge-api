"""토큰 사용량·비용 조회."""
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from ..usage import usage_service as svc
from ..core.deps import ROLE_DEVELOPER, current_role, current_user, get_now, get_session, get_settings, require_developer
from ..core.schemas_common import ERR_COMMON, _err
from ..usage.edit_report import build_report
from ..usage.schemas_usage import (EditReportOut, ExamCompareOut, ExamUsageOut, FigureRedrawUsageOut, LedgerOut, PricesOut, TodayUsageOut,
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

