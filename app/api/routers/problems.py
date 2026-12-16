"""문제(확인 화면) 라우트 (웹 REST API 설계 5.4~5.6). 로직은 problem_service·problem_logic에 있다."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ..problems import figure_redraw_service as redraw_svc
from ..problems import problem_service as svc
from ..usage import quota
from ..core.concurrency import etag, require_if_match
from ..core.deps import current_user, get_now, get_session, get_settings, get_store, require_developer
from ..core.errors import ApiError
from ...recognition.factory import build_cleaner
from ..problems.problem_logic import check_math
from ..problems.schemas_math import MathCheckOut
from ..problems.schemas_problem import (ERR_COMMON, ERR_LOCKED, ERR_WRITE, ETAG_HEADER, NeighborsOut, ProblemOut, _err,
                               ok)
from ..exams.schemas_web import (ChoiceSplitIn, ContentPutIn, FigureAddIn, FigureCleanLevelIn, FigureEraseColorsIn, FigureRedrawIn,
                           FigureRegionIn, ProblemMergeIn)
from ..usage.schemas_usage import RedrawPromptOut
from ..core.settings import Settings

router = APIRouter()

State = Literal["not_read", "recognizing", "needs_review", "confirmed", "failed"]


def _with_etag(out: dict, response: Response) -> dict:
    response.headers["ETag"] = etag(out["version"])
    return out


@router.get("/problems/{pid}", response_model=ProblemOut, responses={**ok(), **ERR_COMMON})
def get_problem(pid: str, response: Response, owner: str = Depends(current_user),
                session: Session = Depends(get_session)):
    return _with_etag(svc.get_problem(session, owner, pid), response)


@router.get("/problems/{pid}/neighbors", response_model=NeighborsOut, responses=ERR_COMMON)
def get_neighbors(pid: str, exam_id: str | None = Query(None, max_length=40), state: State | None = Query(None),
                  owner: str = Depends(current_user), session: Session = Depends(get_session)):
    return svc.neighbors(session, owner, pid, exam_id, state)


@router.put("/problems/{pid}/content", response_model=ProblemOut, responses={**ok(), **ERR_LOCKED})
def put_content(pid: str, body: ContentPutIn, response: Response, version: int = Depends(require_if_match),
                owner: str = Depends(current_user), session: Session = Depends(get_session)):
    """자동 저장. If-Match 필수. 상태는 바뀌지 않는다."""
    return _with_etag(svc.put_content(
        session, owner, pid, version, body.content,
        body.points if "points" in body.model_fields_set else svc.KEEP_POINTS,
    ), response)


@router.post("/problems/{pid}/confirm", response_model=ProblemOut, responses={**ok(), **ERR_LOCKED})
def confirm(pid: str, response: Response, version: int = Depends(require_if_match),
            owner: str = Depends(current_user), session: Session = Depends(get_session)):
    return _with_etag(svc.confirm(session, owner, pid, version), response)


@router.post("/problems/{pid}/reopen", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
def reopen(pid: str, response: Response, owner: str = Depends(current_user),
           session: Session = Depends(get_session)):
    return _with_etag(svc.reopen(session, owner, pid), response)


@router.post("/problems/{pid}/revert", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
def revert(pid: str, response: Response, owner: str = Depends(current_user),
           session: Session = Depends(get_session)):
    return _with_etag(svc.revert(session, owner, pid), response)


@router.post("/problems/{pid}/reread", status_code=202, response_model=ProblemOut,
             responses={**ok(202), **ERR_WRITE, 429: {"description": "하루 읽기 한도 (READ_LIMIT)"}})
def reread(pid: str, response: Response, owner: str = Depends(current_user),
           session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
           now: datetime = Depends(get_now)):
    return _with_etag(svc.reread(session, owner, pid, settings, now), response)


@router.delete("/problems/{pid}", status_code=204, response_class=Response)
def delete_problem(pid: str, unpick: bool = False, owner: str = Depends(current_user),
                   session: Session = Depends(get_session)):
    """unpick=true면 칸의 '고름'도 함께 푼다(읽기 실패한 문제를 목록에서 빼는 용도)."""
    svc.delete_problem(session, owner, pid, unpick)
    return Response(status_code=204)


@router.post("/problems/{pid}/merge", response_model=ProblemOut, responses={**ok(), **ERR_LOCKED})
def merge_problems(pid: str, body: ProblemMergeIn, response: Response, version: int = Depends(require_if_match),
                   owner: str = Depends(current_user), session: Session = Depends(get_session),
                   store=Depends(get_store)):
    """같은 시험지의 다른 문제 내용(문단·소문항·상자·표·그림)을 이 문제 뒤에 이어 붙인다."""
    return _with_etag(svc.merge_problems(
        session, store, owner, pid, version, body.source_ids, body.as_sub, body.remove_sources,
    ), response)


@router.post("/problems/{pid}/figures", status_code=202, response_model=ProblemOut, responses={**ok(202), **ERR_WRITE})
def add_figure(pid: str, body: FigureAddIn, response: Response, owner: str = Depends(current_user),
               session: Session = Depends(get_session)):
    return _with_etag(svc.add_figure(session, owner, pid, body.bbox, body.placement, body.width_mm,
                                     body.after, body.box_block, body.box_after), response)


@router.put("/problems/{pid}/figures/{fid}/choice-split", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
def split_figure_into_choices(pid: str, fid: str, body: ChoiceSplitIn, response: Response,
                              owner: str = Depends(current_user), session: Session = Depends(get_session),
                              store=Depends(get_store)):
    """그림 한 장을 상자(비율 좌표, ①부터 순서) 여러 개로 잘라 선택지 그림으로 넣는다. AI를 부르지 않는다.
    선택지 내용은 통째로 바뀌고, 원래 그림은 내보내기에서 빠진다."""
    return _with_etag(svc.split_choices(session, store, owner, pid, fid, body.boxes, body.width_mm, body.target), response)


@router.delete("/problems/{pid}/choice-split", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
def clear_choice_split(pid: str, response: Response, fid: str | None = None, owner: str = Depends(current_user),
                       session: Session = Depends(get_session), store=Depends(get_store)):
    """나누기를 푼다(잘린 선택지 그림을 지우고 원래 그림을 되살린다)."""
    return _with_etag(svc.clear_choice_split(session, store, owner, pid, fid), response)


@router.put("/problems/{pid}/figures/{fid}/region", status_code=202, response_model=ProblemOut,
            responses={**ok(202), **ERR_WRITE})
def set_figure_region(pid: str, fid: str, body: FigureRegionIn, response: Response,
                      owner: str = Depends(current_user), session: Session = Depends(get_session)):
    return _with_etag(svc.set_figure_region(session, owner, pid, fid, body.bbox), response)


def get_cleaner(request: Request, settings: Settings = Depends(get_settings)):
    """그림 정리기(색 고르기 미리보기용). 처음 쓸 때 한 번 만들어 둔다(테스트는 app.state.cleaner를 바꿔 끼운다)."""
    cleaner = getattr(request.app.state, "cleaner", None)
    if cleaner is None:
        cleaner = request.app.state.cleaner = build_cleaner(settings)
    return cleaner


@router.put("/problems/{pid}/figures/{fid}/clean-level", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
def set_figure_clean_level(pid: str, fid: str, body: FigureCleanLevelIn, response: Response,
                           owner: str = Depends(current_user), session: Session = Depends(get_session),
                           store=Depends(get_store), cleaner=Depends(get_cleaner)):
    return _with_etag(svc.set_figure_clean_level(session, owner, pid, fid, body.level, store, body.color, cleaner), response)


@router.put("/problems/{pid}/figures/{fid}/erase-colors", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
def set_figure_erase_colors(pid: str, fid: str, body: FigureEraseColorsIn, response: Response,
                            owner: str = Depends(current_user), session: Session = Depends(get_session),
                            store=Depends(get_store), cleaner=Depends(get_cleaner)):
    """지울 색을 골라(palette의 hue 목록) 그 색만 지운 정리본으로 바꾼다. 다른 색은 남는다."""
    return _with_etag(svc.set_figure_erase_colors(session, store, cleaner, owner, pid, fid, body.level, body.hues), response)


@router.put("/problems/{pid}/figures/{fid}/erased", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
async def set_figure_erased(pid: str, fid: str, response: Response, image: UploadFile = File(...),
                            owner: str = Depends(current_user), session: Session = Depends(get_session),
                            store=Depends(get_store), settings: Settings = Depends(get_settings)):
    """낙서 지우개 결과 저장(multipart, 필드 이름 `image`, PNG). 지운 결과가 이 그림의 정리본이 된다."""
    data = await image.read(settings.max_image_bytes + 1)
    if len(data) > settings.max_image_bytes:
        raise ApiError(413, "FIGURE_IMAGE_TOO_LARGE")
    out = await run_in_threadpool(svc.set_figure_erased, session, store, settings, owner, pid, fid, data)
    return _with_etag(out, response)


@router.delete("/problems/{pid}/figures/{fid}/erased", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
def reset_figure_erased(pid: str, fid: str, response: Response, owner: str = Depends(current_user),
                        session: Session = Depends(get_session), store=Depends(get_store)):
    """지운 결과를 버리고 고른 정리 단계로 되돌린다."""
    return _with_etag(svc.reset_figure_erased(session, store, owner, pid, fid), response)


_REDRAW_ERR = {**ERR_WRITE, 409: {"description": "그림 준비 전·이미 만드는 중·적용할 그림 없음 (FIGURE_NOT_READY·REDRAW_BUSY·REDRAW_APPLIED·REDRAW_NOT_READY·REDRAW_STALE)"}}


_REDRAW_REMAINING = {"X-Redraw-Remaining": {"description": "오늘 남은 그림 AI 복원 횟수", "schema": {"type": "integer"}}}


@router.post("/problems/{pid}/figures/{fid}/redraw", status_code=202, response_model=ProblemOut,
             responses={202: {"description": "문제 전체", "headers": {**ETAG_HEADER, **_REDRAW_REMAINING}},
                        **_REDRAW_ERR, 429: _err("오늘 그림 AI 복원 횟수를 다 씀 (REDRAW_LIMIT)")})
def request_figure_redraw(pid: str, fid: str, response: Response, body: FigureRedrawIn = FigureRedrawIn(),
                          owner: str = Depends(current_user), session: Session = Depends(get_session),
                          store=Depends(get_store), settings: Settings = Depends(get_settings),
                          now: datetime = Depends(get_now)):
    """그림 AI 복원을 요청한다(이미지 모델 1회, 과금). 그림의 redraw.state가 running → preview/failed로 바뀐다(poll_after_ms 동안 다시 불러 확인).
    결과는 미리보기일 뿐이며 자동으로 적용되지 않는다. 같은 그림은 동시에 하나만 만들고, 실패해도 자동으로 다시 하지 않는다.
    하루 횟수 한도가 있다(429 REDRAW_LIMIT). 모델을 부르지 못하고 끝나면(취소·공급자 거절) 한 번을 돌려준다. 예상 비용은 GET /usage/today."""
    out = redraw_svc.request_redraw(session, store, settings, owner, pid, fid, body.memo, now)
    used = quota.used_today(session, owner, now)["redraw"]
    response.headers["X-Redraw-Remaining"] = str(max(settings.daily_redraw_limit - used, 0))
    return _with_etag(out, response)


@router.get("/problems/{pid}/figures/{fid}/redraw/prompt", response_model=RedrawPromptOut,
            responses={**ERR_COMMON, 403: _err("개발자 계정이 아님 (FORBIDDEN)"),
                       422: _err("메모가 너무 김 (REQUEST_INVALID)")})
def preview_figure_redraw_prompt(pid: str, fid: str, memo: str | None = Query(None, max_length=2000),
                                 owner: str = Depends(require_developer), session: Session = Depends(get_session),
                                 store=Depends(get_store), settings: Settings = Depends(get_settings),
                                 now: datetime = Depends(get_now)):
    """개발자 전용(아니면 403): 과금 없이 '지금 누르면 보낼 내용'을 본다(모델·프롬프트 전문·보낼 그림 크기·예상 비용·막히는 이유).
    작업을 만들지 않고 하루 한도도 쓰지 않는다. 그림을 지금 요청할 수 없어도 프롬프트는 보여 준다(blockers 참고)."""
    return redraw_svc.preview_prompt(session, store, settings, owner, pid, fid, memo, now)


@router.post("/problems/{pid}/figures/{fid}/redraw/apply", response_model=ProblemOut, responses={**ok(), **_REDRAW_ERR})
def apply_figure_redraw(pid: str, fid: str, response: Response, owner: str = Depends(current_user),
                        session: Session = Depends(get_session), store=Depends(get_store)):
    """미리보기를 그림으로 적용한다. 원본 그림은 그대로이고, 되돌리기(…/redraw/undo)로 적용 직전의 편집본(지우개 작업 포함)으로 돌아갈 수 있다. AI에 보낸 그림은 redraw.source_ref. 미리보기를 만든 뒤 그림을 고쳤으면 409 REDRAW_STALE."""
    return _with_etag(redraw_svc.apply_redraw(session, store, owner, pid, fid), response)


@router.delete("/problems/{pid}/figures/{fid}/redraw", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
def discard_figure_redraw(pid: str, fid: str, response: Response, owner: str = Depends(current_user),
                          session: Session = Depends(get_session), store=Depends(get_store)):
    """미리보기·실패 기록을 버린다. 만드는 중이면 취소로 본다(이미 부른 호출은 과금되고 결과만 버려진다). 적용된 그림은 그대로다."""
    return _with_etag(redraw_svc.discard_redraw(session, store, owner, pid, fid), response)


@router.post("/problems/{pid}/figures/{fid}/redraw/undo", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
def undo_figure_redraw(pid: str, fid: str, response: Response, owner: str = Depends(current_user),
                       session: Session = Depends(get_session), store=Depends(get_store)):
    """적용한 AI 복원을 버리고 적용 직전의 편집본으로 돌아간다(복원한 그림이 아니면 아무 일도 없다)."""
    return _with_etag(redraw_svc.undo_redraw(session, store, owner, pid, fid), response)


@router.delete("/problems/{pid}/figures/{fid}", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
def delete_figure(pid: str, fid: str, response: Response, owner: str = Depends(current_user),
                  session: Session = Depends(get_session)):
    return _with_etag(svc.delete_figure(session, owner, pid, fid), response)


@router.delete("/problems/{pid}/removed-figures/{fid}", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
def discard_removed_figure(pid: str, fid: str, response: Response, owner: str = Depends(current_user),
                           session: Session = Depends(get_session), store=Depends(get_store)):
    """지운 그림을 보관 목록에서 완전히 없앤다(되살릴 수 없음)."""
    return _with_etag(svc.discard_removed_figure(session, store, owner, pid, fid), response)


@router.post("/problems/{pid}/figures/{fid}/restore", response_model=ProblemOut, responses={**ok(), **ERR_WRITE})
def restore_figure(pid: str, fid: str, response: Response, owner: str = Depends(current_user),
                   session: Session = Depends(get_session)):
    """지운 그림 되살리기(문제당 최근 10개까지 보관)."""
    return _with_etag(svc.restore_figure(session, owner, pid, fid), response)


# ---- 수식 점검 (5.6): 무상태, DB 없음 ----
class _MathItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    latex: str = Field("", max_length=2000)


class MathCheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[_MathItem] = Field(max_length=200)


@router.post("/math/check", response_model=MathCheckOut)
def math_check(body: MathCheckIn):
    return {"results": [check_math(i.latex) for i in body.items]}
