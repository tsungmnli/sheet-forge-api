"""그림 AI 복원(요청 → 미리보기 → 적용 → 되돌리기). 커밋은 여기서 한다.

그림(figure)의 `redraw`에 상태를 둔다: running(만드는 중) → preview(미리보기, preview_ref) | failed(error) → applied(적용됨).
- 이미지 모델은 돈이 드는 호출이라 요청은 작업자가 처리한다(app/worker/redraw.py). 결과는 자동으로 적용되지 않는다.
- AI에 보내는 그림은 원본이 아니라 화면에 보이는 편집본(범위·지우개·정리 단계가 반영된 그림)이다.
  요청할 때 그 그림의 ref를 redraw.source_ref에 고정한다(만드는 중에 고칠 수 없게 막기도 한다).
- 적용하면 미리보기 파일이 그림의 정리본(clean_ref)이 된다(erased=True, redrawn=True). 적용 직전의 상태는 redraw.undo에
  적어 두고 그 파일을 지우지 않는다: 되돌리기는 그 편집본(지우개 작업 포함)으로 돌아간다.
  편집본 파일은 새로 고치거나 그림을 지울 때 함께 지운다(problem_service._undo_file).
- 원본(raw_ref)은 건드리지 않는다.
- 하루 횟수 한도(daily_redraw_limit)가 있다. 요청할 때 한 번을 미리 쓰고, 작업자가 모델을 부르지 못하고 끝나면 돌려준다.
"""
import io
import uuid
from datetime import datetime, timezone

from PIL import Image

from ...jobs import enqueue
from ...recognition.llm.figure_redraw import PROMPT_VERSION, build_prompt, clean_memo
from ..core.errors import ApiError
from .figure_erase import figure_source_ref
from ..usage.quota import consume_redraw, used_today
from ..usage.usage_service import redraw_estimate
from .problem_service import (_bump, _drop_files, _figure, _load, _require_editable, problem_view,
                              reset_figure_erased)

KIND = "figure_redraw"


def _redraw(fig: dict) -> dict:
    return fig.get("redraw") or {}


def _replace(p, fid: str, make) -> None:
    p.content = {**p.content, "figures": [make(f) if f.get("id") == fid else f for f in p.content["figures"]]}


def request_redraw(session, store, settings, owner: str, pid: str, fid: str, memo: str | None, now) -> dict:
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    fig = _figure(p, fid)
    source = figure_source_ref(fig)   # 화면에 보이는 편집본. 요청 때 고정해 둔다
    if fig.get("state") != "ready" or not fig.get("raw_ref") or not source:
        raise ApiError(409, "FIGURE_NOT_READY")
    if fig.get("redrawn"):   # AI가 그린 그림을 다시 AI에 보내지 않는다. 되돌린 뒤에 다시 만든다
        raise ApiError(409, "REDRAW_APPLIED")
    try:
        text = clean_memo(memo)
    except ValueError as exc:
        raise ApiError(422, "REQUEST_INVALID", str(exc)) from None
    old = _redraw(fig)
    if old.get("state") == "running":
        raise ApiError(409, "REDRAW_BUSY")
    new = {"id": uuid.uuid4().hex[:16], "state": "running", "memo": text, "source_ref": source,
           "requested_at": datetime.now(timezone.utc).isoformat()}
    consume_redraw(session, owner, settings.daily_redraw_limit, now)   # 넘으면 429. 아래 실패 시 rollback으로 함께 되돌아간다
    _replace(p, fid, lambda f: dict(f, redraw=new))
    _bump(p)
    if not enqueue(session, owner, KIND, "figure", fid):   # 취소한 요청의 작업이 아직 돌고 있으면 끝난 뒤에 다시 누르게 한다
        session.rollback()
        raise ApiError(409, "REDRAW_BUSY")
    session.commit()
    _drop_files(store, old.get("preview_ref"))   # 예전 미리보기는 새 요청이 대신한다
    return problem_view(session, p)


def apply_redraw(session, store, owner: str, pid: str, fid: str) -> dict:
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    fig = _figure(p, fid)
    rd = _redraw(fig)
    ref = rd.get("preview_ref")
    if rd.get("state") != "preview" or not ref:
        raise ApiError(409, "REDRAW_NOT_READY")
    pinned = rd.get("source_ref")
    if pinned and figure_source_ref(fig) != pinned:   # 미리보기를 만든 뒤 그림을 고쳤다: 보낸 그림과 달라 쓰지 않는다
        raise ApiError(409, "REDRAW_STALE")
    applied = {k: v for k, v in rd.items() if k not in ("preview_ref",)}
    applied.update(state="applied", applied_at=datetime.now(timezone.utc).isoformat(),
                   undo={"clean_ref": fig.get("clean_ref"), "use": fig.get("use"), "erased": bool(fig.get("erased"))})
    _replace(p, fid, lambda f: dict(f, clean_ref=ref, erased=True, redrawn=True, use="clean", redraw=applied))
    _bump(p)
    session.commit()   # 이전 정리본(지우개 결과 포함)은 되돌리기 위해 지우지 않는다
    return problem_view(session, p)


def discard_redraw(session, store, owner: str, pid: str, fid: str) -> dict:
    """미리보기·실패 기록을 버린다. 만드는 중이면 취소로 본다(이미 부른 호출은 과금되고 결과만 버려진다). 적용된 것은 건드리지 않는다."""
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    fig = _figure(p, fid)
    rd = _redraw(fig)
    if rd.get("state") not in ("running", "preview", "failed"):
        return problem_view(session, p)
    _replace(p, fid, lambda f: {k: v for k, v in f.items() if k != "redraw"})
    _bump(p)
    session.commit()
    _drop_files(store, rd.get("preview_ref"))
    return problem_view(session, p)


def undo_redraw(session, store, owner: str, pid: str, fid: str) -> dict:
    """적용한 복원을 버리고 적용 직전의 편집본(지우개 작업 포함)으로 돌아간다(복원한 그림이 아니면 아무것도 안 한다).
    적용 직전 상태가 기록돼 있지 않은 그림(이 기능 전에 적용한 것)은 고른 정리 단계의 그림으로 돌아간다."""
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    fig = _figure(p, fid)
    if not fig.get("redrawn"):
        return problem_view(session, p)
    undo = _redraw(fig).get("undo")
    if not undo:
        return reset_figure_erased(session, store, owner, pid, fid)
    if fig.get("state") != "ready":
        raise ApiError(409, "PROBLEM_BUSY")
    _replace(p, fid, lambda f: {**{k: v for k, v in f.items() if k != "redraw"}, "clean_ref": undo.get("clean_ref"),
                                "use": undo.get("use") or "clean", "erased": bool(undo.get("erased")), "redrawn": False})
    _bump(p)
    session.commit()
    _drop_files(store, fig.get("clean_ref"))   # AI가 그린 결과는 더 쓰지 않는다
    return problem_view(session, p)


def preview_prompt(session, store, settings, owner: str, pid: str, fid: str, memo: str | None, now) -> dict:
    """과금 없이 '지금 누르면 무엇을 보내는지' 보여 준다(개발자용). 작업·한도·그림은 건드리지 않는다.
    보낼 그림은 화면에 보이는 편집본(요청하면 redraw.source_ref가 되는 그림)이며, 크기만 알려 준다(그림 파일은 기존 이미지 주소로 본다)."""
    p = _load(session, owner, pid)
    fig = _figure(p, fid)
    try:
        text = clean_memo(memo)
    except ValueError as exc:
        raise ApiError(422, "REQUEST_INVALID", str(exc)) from None
    image, source = None, figure_source_ref(fig)
    if source:
        obj = store.get(source) if store is not None else None
        if obj is not None:
            image = {"ref": source, "bytes": len(obj[0]), "mime_type": obj[1], **_size(obj[0])}
    engine = (settings.figure_engine or settings.recognition_engine or "fake").strip().lower()
    used = used_today(session, owner, now)["redraw"]
    blockers = []
    if fig.get("state") != "ready" or not fig.get("raw_ref"):
        blockers.append("FIGURE_NOT_READY")
    if _redraw(fig).get("state") == "running":
        blockers.append("REDRAW_BUSY")
    if fig.get("redrawn"):
        blockers.append("REDRAW_APPLIED")
    if used >= settings.daily_redraw_limit:
        blockers.append("REDRAW_LIMIT")
    prompt = build_prompt(text)
    return {"engine": engine, "model": settings.figure_model if engine == "real" else "fake",
            "prompt_version": PROMPT_VERSION, "memo": text, "prompt": prompt, "prompt_chars": len(prompt),
            "image": image, "would_bill": engine == "real", "can_request": not blockers, "blockers": blockers,
            "remaining_today": max(settings.daily_redraw_limit - used, 0),
            "estimate": redraw_estimate(session, settings, owner)}


def _size(data: bytes) -> dict:
    try:
        with Image.open(io.BytesIO(data)) as im:
            return {"width": im.size[0], "height": im.size[1]}
    except OSError:
        return {"width": None, "height": None}

