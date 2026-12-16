"""문제(Problem) 서비스: 읽기 시작, 조회, 자동 저장, 상태 전이, 그림 (웹 REST API 설계 4·5.4·5.5). 커밋은 여기서 한다.

상태를 바꾸는 함수는 행을 FOR UPDATE로 잠근 채 version·status를 확인하고 바꾼다(작업자·다른 탭과 겹쳐도 안전).
"""
import copy
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, select
from sqlalchemy import func, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ...db.ids import new_id
from ...db.models import Page, Problem, ReadUsage, Segment
from ...jobs import enqueue
from ...export.hwpx.list_marks import list_marks
from .crop_stale import REREAD_UNITS, is_stale, stale_rows
from .edit_stats import count_edits
from ..core.errors import ApiError
from ..core.clock import kst_today
from .choice_split import (check_boxes, choice_refs, is_box_block, is_box_piece, is_whole_figure_inline, line_inlines,
                           map_inlines, put_box_lines, put_sub_pieces, split_figure, split_target, stem_piece_inlines, strip_split)
from .figure_erase import erase_base_ref, prepare_erased
from ..core.messages import friendly
from .problem_logic import (MAX_FIGURES, MAX_STEM_BLOCKS, analyze, empty_content, heal_content, normalize_content, preview, preview_tex, search_text)
from .problem_merge import clone_crop_ref, has_busy_figures, merge_source_content, merged_points
from ..core.repo import alive, soft_delete
from ..exams.segment_service import check_bbox, has_problem
from ..core.serialize import POLL_MS, image_url
from ..exams.web_service import _require_exam, touch_exam
from ...storage.images import StorageError

EDITABLE = ("needs_review", "failed")


def _load(session, owner: str, pid: str, lock: bool = False) -> Problem:
    stmt = select(Problem).where(Problem.id == pid, *alive(Problem, owner))
    if lock:
        stmt = stmt.with_for_update()
    p = session.execute(stmt).scalar_one_or_none()
    if p is None:
        raise ApiError(404, "NOT_FOUND")
    return p


def _bump(p: Problem) -> None:
    """행을 잠근 상태에서만 부른다."""
    p.version = p.version + 1
    p.updated_at = func.now()


def _check_version(p: Problem, version: int) -> None:
    if p.version != version:
        raise ApiError(412, "VERSION_CONFLICT")


def _require_editable(p: Problem) -> None:
    if p.status == "recognizing":
        raise ApiError(409, "PROBLEM_BUSY")
    if p.status == "confirmed":
        raise ApiError(409, "PROBLEM_CONFIRMED")


def _fail_reason(p: Problem) -> str | None:
    """읽기에 실패한 문제는 왜 실패했는지, 다시 읽기만 실패해 이전 결과를 남긴 문제는 그 사유를 쉬운 문장으로 알려 준다."""
    key = {"failed": "fail", "needs_review": "reread_fail"}.get(p.status)
    return ((p.ocr_meta or {}).get(key) or {}).get("message") or None if key else None


def _clear_fail(p: Problem) -> None:
    meta = p.ocr_meta or {}
    if "fail" in meta or "reread_fail" in meta:
        p.ocr_meta = {k: v for k, v in meta.items() if k not in ("fail", "reread_fail")}


def _redraw_running(content) -> bool:
    return any((f.get("redraw") or {}).get("state") == "running" for f in (content or {}).get("figures") or [])


def _with_choice_urls(content):
    """선택지 안 그림에 보여 주기용 url을 붙여 돌려준다(저장된 값은 바꾸지 않는다).
    상자 조각(fig·box)은 그 그림의 지금 화면 그림 주소(url)와 상자 비율(rect)을 붙이고, 웹이 rect만큼 잘라 보여 준다."""
    items = ((content or {}).get("choices") or {}).get("items") or []
    if not (choice_refs(content) or any(is_box_piece(il) for il in
                                        [*(x for it in items for x in it or []), *stem_piece_inlines(content)])):
        return content
    figs = {f.get("id"): f for f in content.get("figures") or []}

    def with_url(il):
        if not isinstance(il, dict) or il.get("t") != "image":
            return il
        if is_box_piece(il):
            fig = figs.get(il["fig"]) or {}
            cs = fig.get("choice_split")
            boxes = (cs.get("boxes") if isinstance(cs, dict) else None) or []
            i = il.get("box")
            rect = boxes[i] if isinstance(i, int) and 0 <= i < len(boxes) else None
            return dict(il, url=image_url(erase_base_ref(fig)), rect=rect)
        return dict(il, url=image_url(il.get("ref"))) if il.get("ref") else il

    return map_inlines(content, with_url)


def _export_marks(content: dict) -> list:
    """한글로 내보낼 때 목록이 되는 문단. 표시용이라 계산이 실패해도 문제 화면은 열려야 한다(로그만 남긴다)."""
    try:
        return list_marks(content)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("list_marks failed")
        return []


def _with_view_urls(content):
    """응답 표시용 url을 붙여 돌려준다(저장된 값은 바꾸지 않는다):
    - 선택지·상자 조각(fig·box)의 url·rect, 옛 ref 조각의 url
    - 다른 문제에서 합쳐 온 그림의 원본 크롭 주소(crop_url)"""
    out = _with_choice_urls(content)
    figs = (out or {}).get("figures") or []
    if any(isinstance(f, dict) and f.get("crop_ref") for f in figs):
        out = {**out, "figures": [
            dict(f, crop_url=image_url(f["crop_ref"])) if isinstance(f, dict) and f.get("crop_ref") else f
            for f in figs
        ]}
    return out


def _extra_crops(p: Problem) -> list:
    out = []
    for c in (p.ocr_meta or {}).get("merged_crops") or []:
        if isinstance(c, dict) and c.get("ref"):
            url = image_url(c["ref"])
            if url:
                out.append({"url": url, "label": str(c.get("label") or "")})
    return out


def problem_view(session, p: Problem) -> dict:
    seg = session.get(Segment, p.segment_id)
    content = heal_content(p.content)
    hints, blockers, has = analyze(content, p.ocr_meta)
    if not has:
        blockers = [{"path": "", "code": "EMPTY_PROBLEM", "message": friendly("EMPTY_PROBLEM")}] + blockers
    return {"id": p.id, "exam_id": p.exam_id, "status": p.status, "version": p.version,
            "source": {"page_id": seg.page_id, "segment_id": seg.id, "bbox": list(seg.bbox), "number": seg.number,
                       "kind": seg.kind, "crop_url": image_url(p.crop_ref), "extra_crops": _extra_crops(p),
                       "crop_stale": is_stale(p, seg)},
            "content": _with_view_urls(content), "points": p.points, "ocr": {"has_recognized": p.recognized is not None},
            "hints": hints, "export_marks": _export_marks(p.content),
            "removed_figures": (p.ocr_meta or {}).get("removed_figures") or [],
            "fail_reason": _fail_reason(p),
            "checks": {"can_confirm": p.status in EDITABLE and not blockers, "blockers": blockers},
            "poll_after_ms": POLL_MS if p.status == "recognizing" or _redraw_running(p.content) else None}


def get_problem(session, owner: str, pid: str) -> dict:
    return problem_view(session, _load(session, owner, pid))


# ---------- 읽기 ----------
def consume_reads(session, owner: str, units: int, limit: int, now) -> None:
    """하루 읽기 한도에서 units만큼 쓴다(다시 읽기는 2배 가중). 넘으면 429 READ_LIMIT. 커밋은 호출자."""
    if units <= 0:
        return
    if units > limit:
        raise ApiError(429, "READ_LIMIT")
    stmt = (pg_insert(ReadUsage).values(owner_id=owner, day=kst_today(now), units=units)
            .on_conflict_do_update(index_elements=["owner_id", "day"], set_={"units": ReadUsage.units + units},
                                   where=(ReadUsage.units + units <= limit))
            .returning(ReadUsage.units))
    if session.execute(stmt).first() is None:
        raise ApiError(429, "READ_LIMIT")


def refund_reads(session, owner: str, units: int, now) -> None:
    """읽기에 끝내 실패했을 때 미리 차감한 한도를 돌려준다(0 밑으로는 내리지 않는다). 커밋은 호출자."""
    if units <= 0:
        return
    session.execute(update(ReadUsage).where(ReadUsage.owner_id == owner, ReadUsage.day == kst_today(now))
                    .values(units=func.greatest(ReadUsage.units - units, 0)))


def read_segments(session, owner: str, exam_id: str, segment_ids, settings, now) -> dict:
    """고른(또는 지정한) 칸을 읽는다. 이미 문제가 있는 칸은 건너뛴다(중복 비용 방지)."""
    _require_exam(session, owner, exam_id)
    base = (select(Segment).join(Page, Page.id == Segment.page_id)
            .where(Segment.exam_id == exam_id, *alive(Segment, owner), Page.deleted_at.is_(None))
            .order_by(Page.position, Segment.position, Segment.id))
    skipped, targets = [], []
    if segment_ids is None:
        targets = list(session.execute(base.where(Segment.marked.is_(True), ~has_problem(Segment.id))).scalars())
    else:
        by_id = {s.id: s for s in session.execute(base.where(Segment.id.in_(segment_ids))).scalars()}
        read_ids = set(session.execute(select(Problem.segment_id).where(
            Problem.segment_id.in_(list(by_id)), Problem.deleted_at.is_(None))).scalars())
        for sid in dict.fromkeys(segment_ids):  # 중복 제거, 요청 순서 유지
            seg = by_id.get(sid)
            if seg is None:
                skipped.append({"segment_id": sid, "reason": "not_found"})
            elif sid in read_ids:
                skipped.append({"segment_id": sid, "reason": "already_read"})
            elif not seg.marked:
                skipped.append({"segment_id": sid, "reason": "not_picked"})
            else:
                targets.append(seg)
    if len(targets) > settings.max_read_batch:
        raise ApiError(422, "TOO_MANY_SEGMENTS")
    consume_reads(session, owner, len(targets), settings.daily_read_limit, now)
    created = []
    for seg in targets:
        pid = new_id("prob")
        stmt = (pg_insert(Problem)
                .values(id=pid, owner_id=owner, exam_id=exam_id, segment_id=seg.id, status="recognizing",
                        content=empty_content(), search_text="")
                .on_conflict_do_nothing(index_elements=["segment_id"], index_where=text("deleted_at IS NULL"))
                .returning(Problem.id))
        if session.execute(stmt).first() is None:  # 그 사이 다른 요청이 먼저 읽기 시작함
            skipped.append({"segment_id": seg.id, "reason": "already_read"})
            continue
        enqueue(session, owner, "problem_read", "problem", pid)
        created.append({"id": pid, "segment_id": seg.id, "status": "recognizing"})
    if created:
        touch_exam(session, exam_id)
    session.commit()
    return {"requested": len(created), "skipped": skipped, "problems": created,
            "poll_after_ms": POLL_MS if created else None}


def list_exam_problems(session, owner: str, exam_id: str, state) -> dict:
    """시험지 '문제' 탭. 항목은 고른 칸이고, 읽기 전 칸도 not_read로 나온다."""
    _require_exam(session, owner, exam_id)
    rows = session.execute(
        select(Segment, Problem).select_from(Segment).join(Page, Page.id == Segment.page_id)
        .outerjoin(Problem, and_(Problem.segment_id == Segment.id, Problem.deleted_at.is_(None)))
        .where(Segment.exam_id == exam_id, *alive(Segment, owner), Segment.marked.is_(True), Page.deleted_at.is_(None))
        .order_by(Page.position, Segment.position, Segment.id)).all()
    items, active = [], False
    for seg, prob in rows:
        st = prob.status if prob is not None else "not_read"
        if state and st != state:
            continue
        badges, text_preview, text_preview_tex = [], "", ""
        if prob is not None:
            _, blockers, _ = analyze(prob.content)
            if blockers:
                badges.append("수식 변환 안 됨")
            if prob.status == "failed":
                badges.append("읽지 못했어요")
            text_preview = preview(prob.content)
            text_preview_tex = preview_tex(prob.content)
        active = active or st == "recognizing"
        items.append({"segment_id": seg.id, "page_id": seg.page_id, "number": seg.number, "kind": seg.kind, "bbox": list(seg.bbox),
                      "crop_url": image_url(prob.crop_ref) if prob is not None else None, "state": st,
                      "problem_id": prob.id if prob is not None else None, "preview": text_preview,
                      "preview_tex": text_preview_tex, "badges": badges,
                      "fail_reason": _fail_reason(prob) if prob is not None else None})
    return {"items": items, "poll_after_ms": POLL_MS if active else None}


def neighbors(session, owner: str, pid: str, exam_id, state) -> dict:
    p = _load(session, owner, pid)
    if exam_id is not None and exam_id != p.exam_id:
        raise ApiError(404, "NOT_FOUND")
    rows = session.execute(
        select(Problem.id, Problem.status).join(Segment, Segment.id == Problem.segment_id)
        .join(Page, Page.id == Segment.page_id)
        .where(Problem.exam_id == p.exam_id, *alive(Problem, owner))
        .order_by(Page.position, Segment.position, Segment.id)).all()
    ids = [i for i, st in rows if state is None or st == state or i == pid]  # 방금 확인한 문제 자신은 목록에 남긴다
    idx = ids.index(pid)
    return {"index": idx + 1, "total": len(ids), "prev_id": ids[idx - 1] if idx > 0 else None,
            "next_id": ids[idx + 1] if idx + 1 < len(ids) else None}


# ---------- 내용 저장과 상태 전이 ----------
KEEP_POINTS = object()  # points를 보내지 않았다는 표시(null로 지우는 것과 구분한다)


def put_content(session, owner: str, pid: str, version: int, content_in, points=KEEP_POINTS) -> dict:
    p = _load(session, owner, pid, lock=True)
    _check_version(p, version)
    _require_editable(p)
    content = normalize_content(content_in, (p.content or {}).get("figures") or [], choice_refs(p.content))
    p.content, p.search_text = content, search_text(content)
    if points is not KEEP_POINTS:
        p.points = points
    _bump(p)
    session.commit()
    return problem_view(session, p)


def confirm(session, owner: str, pid: str, version: int) -> dict:
    p = _load(session, owner, pid, lock=True)
    _check_version(p, version)
    if p.status == "confirmed":  # 두 번 눌러도 같은 결과
        return problem_view(session, p)
    if p.status == "recognizing":
        raise ApiError(409, "PROBLEM_BUSY")
    _, blockers, has = analyze(p.content)
    if not has:
        raise ApiError(422, "EMPTY_PROBLEM")
    if blockers:
        raise ApiError(409, "MATH_UNSUPPORTED", details=[{"path": b["path"], "message": b["message"]} for b in blockers])
    if p.recognized is not None:  # B5-4a: 고친 조각 수(숫자만). 직접 입력한 문제는 기준이 없어 건너뜀
        p.ocr_meta = {**(p.ocr_meta or {}), "edits": count_edits(p.recognized, p.content)}
    _clear_fail(p)
    p.status = "confirmed"
    _bump(p)
    touch_exam(session, p.exam_id)
    session.commit()
    return problem_view(session, p)


def reopen(session, owner: str, pid: str) -> dict:
    p = _load(session, owner, pid, lock=True)
    if p.status == "recognizing":
        raise ApiError(409, "PROBLEM_BUSY")
    if p.status != "confirmed":
        raise ApiError(409, "PROBLEM_STATE")
    p.status = "needs_review"
    _bump(p)
    touch_exam(session, p.exam_id)
    session.commit()
    return problem_view(session, p)


def revert(session, owner: str, pid: str) -> dict:
    """처음 읽은 결과로 되돌린다. 그림은 서버가 관리하므로 지금 것을 유지한다."""
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    if p.recognized is None:
        raise ApiError(409, "PROBLEM_STATE")
    content = copy.deepcopy(p.recognized)
    content["figures"] = (p.content or {}).get("figures") or []
    p.content, p.search_text = content, search_text(content)
    _bump(p)
    session.commit()
    return problem_view(session, p)


def reread(session, owner: str, pid: str, settings, now) -> dict:
    p = _load(session, owner, pid, lock=True)
    if p.status == "recognizing":
        raise ApiError(409, "PROBLEM_BUSY")
    consume_reads(session, owner, REREAD_UNITS, settings.daily_read_limit, now)  # 다시 읽기는 2배 가중
    _clear_fail(p)
    p.status = "recognizing"
    _bump(p)
    enqueue(session, owner, "problem_reread", "problem", p.id)
    touch_exam(session, p.exam_id)
    session.commit()
    return problem_view(session, p)


def reread_stale_page(session, owner: str, page_id: str, settings, now) -> dict:
    """사진 작업실에서 칸 영역을 고친 문제를 한꺼번에 다시 읽는다. 문제마다 다시 읽기와 같이 읽기 한도를 2배로 쓴다."""
    page = session.execute(select(Page).where(Page.id == page_id, *alive(Page, owner))).scalar_one_or_none()
    if page is None:
        raise ApiError(404, "NOT_FOUND")
    ids = [p.id for p, _ in stale_rows(session, owner, page_id)]
    if len(ids) > settings.max_read_batch:
        raise ApiError(422, "TOO_MANY_SEGMENTS")
    targets = session.execute(select(Problem).where(
        Problem.id.in_(ids), Problem.deleted_at.is_(None), Problem.status != "recognizing")
        .order_by(Problem.id).with_for_update()).scalars().all() if ids else []
    if not targets:
        return {"requested": 0, "problem_ids": [], "poll_after_ms": None}
    consume_reads(session, owner, REREAD_UNITS * len(targets), settings.daily_read_limit, now)
    for p in targets:
        _clear_fail(p)
        p.status = "recognizing"
        _bump(p)
        enqueue(session, owner, "problem_reread", "problem", p.id)
    touch_exam(session, page.exam_id)
    session.commit()
    return {"requested": len(targets), "problem_ids": [p.id for p in targets], "poll_after_ms": POLL_MS}


def delete_problem(session, owner: str, pid: str, unpick: bool = False) -> None:
    """문제를 휴지통으로 보낸다. unpick이면 그 칸의 '고름'도 풀어, 목록에서 빠지고 다음 '읽기'에도 다시 읽히지 않게 한다."""
    p = _load(session, owner, pid)
    soft_delete(session, Problem, pid, owner)
    if unpick:
        seg = session.get(Segment, p.segment_id)
        if seg is not None and seg.deleted_at is None and seg.marked:
            seg.marked = False
            seg.updated_at = func.now()
    touch_exam(session, p.exam_id)
    session.commit()


def _source_label_for_crop(seg: Segment | None) -> str:
    if seg is None:
        return ""
    num = (seg.number or "").strip()
    if not num:
        return "논술형" if seg.kind == "essay" else ""
    return f"논술형 {num}" if seg.kind == "essay" and "논술" not in num else f"{num}번"


def merge_problems(session, store, owner: str, pid: str, version: int, source_ids: list[str],
                   as_sub: bool = True, remove_sources: bool = True) -> dict:
    """같은 시험지의 다른 문제들(source_ids 순서대로)을 pid 뒤에 이어 붙인다.
    문단·소문항·상자·표·그림·선택지를 모두 옮기고, 원본 크롭도 ocr_meta.merged_crops에 보관해 대조할 수 있게 한다."""
    deduped = list(dict.fromkeys(source_ids))
    if not deduped or pid in deduped:
        raise ApiError(422, "REQUEST_INVALID", "합칠 다른 문제를 골라 주세요.")
    all_ids = sorted({pid, *deduped})
    locked = {
        row.id: row for row in session.execute(
            select(Problem).where(Problem.id.in_(all_ids), *alive(Problem, owner)).order_by(Problem.id).with_for_update()
        ).scalars().all()
    }
    target = locked.get(pid)
    if target is None:
        raise ApiError(404, "NOT_FOUND")
    _check_version(target, version)
    _require_editable(target)
    sources = []
    for sid in deduped:
        src = locked.get(sid)
        if src is None or src.exam_id != target.exam_id:
            raise ApiError(404, "NOT_FOUND")
        if src.status == "recognizing":
            raise ApiError(409, "PROBLEM_BUSY")
        busy = has_busy_figures(src.content)
        if busy:
            raise ApiError(409, busy)
        sources.append(src)

    segs = {
        s.id: s for s in session.execute(
            select(Segment).where(Segment.id.in_([p.segment_id for p in sources]))
        ).scalars().all()
    }
    created: list[str] = []
    try:
        content = target.content or empty_content()
        extra_crops = list((target.ocr_meta or {}).get("merged_crops") or [])
        for src in sources:
            seg = segs.get(src.segment_id)
            src_crop_ref = clone_crop_ref(store, src.crop_ref, created)
            if src_crop_ref:
                extra_crops.append({"ref": src_crop_ref, "label": _source_label_for_crop(seg)})
            for prev_extra in (src.ocr_meta or {}).get("merged_crops") or []:
                if isinstance(prev_extra, dict) and prev_extra.get("ref"):
                    cloned = clone_crop_ref(store, prev_extra["ref"], created)
                    if cloned:
                        extra_crops.append({"ref": cloned, "label": prev_extra.get("label") or ""})
            content = merge_source_content(
                content, src.content or empty_content(),
                source_points=src.points,
                source_number=seg.number if seg else None,
                source_crop_ref=src_crop_ref,
                as_sub=as_sub,
                store=store,
                created=created,
            )
        if len(content.get("stem") or []) > MAX_STEM_BLOCKS:
            raise ApiError(422, "REQUEST_INVALID", "합치면 본문 블록이 너무 많아져요.")
        if len(content.get("figures") or []) > MAX_FIGURES:
            raise ApiError(422, "REQUEST_INVALID", "합치면 한 문제에 넣을 수 있는 그림 수를 넘어요.")
        target.content = content
        target.search_text = search_text(content)
        target.points = merged_points(target.points, content.get("stem") or [])
        if extra_crops:
            target.ocr_meta = {**(target.ocr_meta or {}), "merged_crops": extra_crops}
        _bump(target)
        if remove_sources:
            for src in sources:
                soft_delete(session, Problem, src.id, owner)
                seg = segs.get(src.segment_id)
                if seg is not None and seg.deleted_at is None and seg.marked:
                    seg.marked = False
                    seg.updated_at = func.now()
        touch_exam(session, target.exam_id)
        session.commit()
    except Exception:
        session.rollback()
        _drop_files(store, *created)
        raise
    return problem_view(session, target)


# ---------- 그림 ----------
def _figure(p: Problem, fid: str) -> dict:
    for f in (p.content or {}).get("figures") or []:
        if f.get("id") == fid:
            return f
    raise ApiError(404, "NOT_FOUND")


def _clear_applied(f: dict) -> dict:
    """그림의 clean_ref가 AI 복원 결과가 아니게 되는 변경(정리 세기·색 고르기·지우개·되돌리기) 뒤에 쓴다.
    적용된 복원 기록과 표시를 지운다. 만드는 중·미리보기·실패 기록은 그대로 둔다."""
    out = dict(f, redrawn=False)
    if (out.get("redraw") or {}).get("state") == "applied":
        out.pop("redraw")
    return out


def _require_not_redrawing(fig: dict) -> None:
    """AI가 이 그림을 만드는 중이면 고칠 수 없다(보낸 그림이 바뀌지 않게). 취소하면 다시 고칠 수 있다."""
    if (fig.get("redraw") or {}).get("state") == "running":
        raise ApiError(409, "REDRAW_BUSY")


def _undo_file(fig: dict) -> str | None:
    """적용된 AI 복원을 되돌릴 때 돌아갈 지운 결과 파일. 되돌릴 수 없게 되는 때(새로 고침·삭제) 함께 지운다."""
    rd = fig.get("redraw") or {}
    undo = rd.get("undo") or {}
    return undo.get("clean_ref") if rd.get("state") == "applied" and undo.get("erased") else None


def add_figure(session, owner: str, pid: str, bbox, placement: str, width_mm: float | None, after: int | None = None,
               box_block: int | None = None, box_after: int | None = None) -> dict:
    """그림 추가. bbox는 문제 크롭 안 비율 좌표. 크롭·정리는 작업자가 하므로 state=processing으로 돌려준다.

    본문 뒤 그림(after_stem)이면 본문에 그림 자리표시도 함께 넣는다(after 블록 바로 아래, 없으면 맨 끝).
    box_block이 상자 블록을 가리키면 그 상자 안(box_after 줄 바로 아래, 없으면 맨 끝)에 그림 줄을 넣는다.
    선택지 뒤 그림(after_choices)은 본문에 넣지 않는다. 클라이언트가 따로 저장하면 etag가 어긋나서 서버에서 한 번에 한다."""
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    figures = list((p.content or {}).get("figures") or [])
    if len(figures) >= MAX_FIGURES:
        raise ApiError(422, "REQUEST_INVALID", "한 문제에 넣을 수 있는 그림 수를 넘었어요.")
    fig = {"id": new_id("fig"), "kind": "crop", "bbox": check_bbox(bbox), "raw_ref": None, "clean_ref": None,
           "use": "clean", "placement": placement, "width_mm": width_mm, "state": "processing"}
    content = {**p.content, "figures": figures + [fig]}
    if placement == "after_stem":
        stem = list(content.get("stem") or [])
        if box_block is not None and 0 <= box_block < len(stem) and is_box_block(stem[box_block]):
            blk = dict(stem[box_block])
            paras = list(blk.get("paragraphs") or [])
            at = len(paras) if box_after is None else min(box_after + 1, len(paras))
            blk["paragraphs"] = [*paras[:at], {"inlines": [{"t": "image", "fig": fig["id"]}]}, *paras[at:]]
            stem[box_block] = blk
            content["stem"] = stem
        else:
            at = len(stem) if after is None else min(after + 1, len(stem))
            content["stem"] = [*stem[:at], {"type": "figure", "fig": fig["id"]}, *stem[at:]]
    p.content = content
    _bump(p)
    enqueue(session, owner, "figure_clean", "figure", fig["id"])
    session.commit()
    return problem_view(session, p)


def split_choices(session, store, owner: str, pid: str, fid: str, boxes, width_mm, target: str = "choices") -> dict:
    """그림(fid)에 상자(비율 좌표, ①부터 순서)를 저장하고 선택지 ①~를 그 상자 조각으로 채운다(AI 호출·파일 생성 없음).
    선택지 내용은 통째로 바뀌고, 그림에는 choice_split={boxes, width_mm}가 붙어 내보내기에서 빠진다.
    내보낼 때 그 시점의 그림에서 잘라 넣으므로 그림을 고치면 선택지가 따라간다. 다시 나누면 상자만 바뀐다."""
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    fig = _figure(p, fid)
    _require_not_redrawing(fig)
    if fig.get("state") != "ready":
        raise ApiError(409, "FIGURE_NOT_READY")
    boxes = [check_bbox(b) for b in boxes]
    src = erase_base_ref(fig)
    obj = store.get(src) if store is not None and src else None
    if obj is None:
        raise ApiError(404, "NOT_FOUND")
    check_boxes(obj[0], boxes)
    old = choice_refs(p.content) if target == "choices" else []   # 옛 방식(잘린 파일)으로 나눈 적이 있으면 그 파일은 지운다
    content = p.content
    for f in p.content["figures"]:
        cs = f.get("choice_split")
        if not cs:
            continue
        same = split_target(f) == target
        if (f.get("id") == fid) != same:   # 같은 자리를 쓰던 다른 그림, 또는 이 그림이 쓰던 다른 자리를 비운다
            content = strip_split(content, f.get("id"))
    split = {"boxes": boxes, "target": target, **({"width_mm": width_mm} if width_mm else {})}
    figures = [dict(f, choice_split=split) if f.get("id") == fid else f for f in content["figures"]]
    content = {**content, "figures": figures}
    if target == "box":
        content["stem"] = put_box_lines(content.get("stem") or [], fid, len(boxes), width_mm)
    elif target == "sub":
        content["stem"] = put_sub_pieces(content.get("stem") or [], fid, len(boxes), width_mm)
    else:
        items = [[{"t": "image", "fig": fid, "box": i, **({"width_mm": width_mm} if width_mm else {})}]
                 for i in range(len(boxes))]
        content["choices"] = {**(content.get("choices") or {}), "items": items}
    p.content = content
    p.search_text = search_text(p.content)
    _bump(p)
    session.commit()
    _drop_files(store, *old)
    return problem_view(session, p)


def clear_choice_split(session, store, owner: str, pid: str, fid: str | None = None) -> dict:
    """나누기를 푼다: 선택지·<보기> 상자의 그림 조각을 비우고 원래 그림이 다시 내보내기에 나가게 한다.
    fid가 없으면 모두 푼다."""
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    if fid is not None:
        _figure(p, fid)
    old = choice_refs(p.content) if fid is None or split_target(_figure(p, fid)) == "choices" else []
    if not old and not any(f.get("choice_split") for f in p.content.get("figures") or []
                           if fid is None or f.get("id") == fid):
        return problem_view(session, p)
    p.content = strip_split(p.content, fid)
    p.search_text = search_text(p.content)
    _bump(p)
    session.commit()
    _drop_files(store, *old)
    return problem_view(session, p)


def set_figure_region(session, owner: str, pid: str, fid: str, bbox) -> dict:
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    _require_not_redrawing(_figure(p, fid))
    box = check_bbox(bbox)
    figures = [dict(f, bbox=box, state="processing", use="clean") if f.get("id") == fid else f
               for f in p.content["figures"]]
    p.content = {**p.content, "figures": figures}
    _bump(p)
    enqueue(session, owner, "figure_clean", "figure", fid)  # 이미 진행 중이면 작업자가 끝에서 범위 변경을 알아채 다시 한다
    session.commit()
    return problem_view(session, p)


def _level_key(level: int, color: str | None) -> str:
    """levels 안의 키: 색 유지본은 'k1'~'k4', 색 필기를 지운 본은 '1'~'4'."""
    return f"k{level}" if color == "keep" else str(level)


def set_figure_clean_level(session, owner: str, pid: str, fid: str, level: int, store=None, color: str | None = None,
                           cleaner=None) -> dict:
    """그림 정리 세기(0 = 정리 안 한 원본)와 색 처리를 고른다. keep·erase는 이미 만들어 둔 단계 중에서 고르고,
    지울 색을 골라 둔 그림(pick)은 같은 색으로 새 세기를 그때 만든다."""
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    fig = _figure(p, fid)
    _require_not_redrawing(fig)
    if fig.get("state") != "ready":
        raise ApiError(409, "PROBLEM_BUSY")
    color = color or fig.get("clean_color") or "erase"   # 안 보내면 지금 값(옛 그림은 erase)
    pick_ref, hues = None, None
    if color == "pick":
        hues = fig.get("clean_hues") or []
        if level and (not hues or cleaner is None):
            raise ApiError(422, "REQUEST_INVALID", "그 정리 세기는 쓸 수 없어요.")
        ref = pick_ref = _render_pick(store, cleaner, fig, level, hues) if level else None
    else:
        ref = (fig.get("levels") or {}).get(_level_key(level, color)) if level else None
        if level and not ref:
            raise ApiError(422, "REQUEST_INVALID", "그 정리 세기는 쓸 수 없어요.")
    p.content = {**p.content, "figures": [
        _clear_applied(dict(f, clean_level=level, clean_color=color, clean_ref=ref, pick_ref=pick_ref, clean_hues=hues,
                            use="clean" if ref else "raw", erased=False))
        if f.get("id") == fid else f for f in p.content["figures"]]}
    _bump(p)
    session.commit()
    _drop_stale(store, fig, ref, pick_ref)   # 바꾸면 지운 결과와 이전 색 고르기 결과는 버린다(웹이 먼저 확인을 받는다)
    return problem_view(session, p)


def _drop_files(store, *refs) -> None:
    """저장소에서 파일을 지운다. 실패해도 요청은 성공으로 둔다(작업자의 _drop과 같은 정책)."""
    for ref in refs:
        if ref and store is not None:
            try:
                store.delete(ref)
            except StorageError:
                pass


def _render_pick(store, cleaner, fig: dict, level: int, hues) -> str:
    """원본 그림에서 hues(색상 값) 근처 색만 지운 정리본을 만들어 저장하고 ref를 돌려준다."""
    obj = store.get(fig.get("raw_ref")) if store is not None and fig.get("raw_ref") else None
    if obj is None or cleaner is None:
        raise ApiError(404, "NOT_FOUND")
    try:
        res = cleaner.clean(obj[0], level, erase_hues=list(hues))
    except Exception:  # noqa: BLE001 — 이미지를 못 읽는 등
        raise ApiError(422, "REQUEST_INVALID", "이 색은 지울 수 없어요.") from None
    if res.clean is None:
        raise ApiError(422, "REQUEST_INVALID", "이 색은 지울 수 없어요.")
    ref = new_id("img")
    store.put(ref, res.clean, res.content_type or "image/png")
    return ref


def _drop_stale(store, fig: dict, *keep) -> None:
    """바꾸기 전 그림(fig)이 가리키던 파일 중, 단계별 미리보기(levels)도 새 값(keep)도 아닌 것을 지운다(지운 결과, 색 고르기 결과)."""
    live = set((fig.get("levels") or {}).values()) | set(keep)
    _drop_files(store, *({fig.get("clean_ref"), fig.get("pick_ref"), _undo_file(fig)} - live - {None}))


def set_figure_erase_colors(session, store, cleaner, owner: str, pid: str, fid: str, level: int, hues) -> dict:
    """지울 색을 골라 그 색만 지운 정리본을 만든다(색 견본 fig.palette 안의 색만). 고른 색·세기는 그림에 기억한다."""
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    fig = _figure(p, fid)
    _require_not_redrawing(fig)
    if fig.get("state") != "ready":
        raise ApiError(409, "PROBLEM_BUSY")
    hues = sorted(set(hues))
    allowed = {c.get("hue") for c in fig.get("palette") or []}
    if not hues or not set(hues) <= allowed:
        raise ApiError(422, "REQUEST_INVALID", "고를 수 없는 색이에요.")
    new_ref = _render_pick(store, cleaner, fig, level, hues)
    try:
        p.content = {**p.content, "figures": [
            _clear_applied(dict(f, clean_level=level, clean_color="pick", clean_hues=hues, clean_ref=new_ref,
                                pick_ref=new_ref, use="clean", erased=False))
            if f.get("id") == fid else f for f in p.content["figures"]]}
        _bump(p)
        session.commit()
    except Exception:
        session.rollback()
        _drop_files(store, new_ref)
        raise
    _drop_stale(store, fig, new_ref)
    return problem_view(session, p)


def set_figure_erased(session, store, settings, owner: str, pid: str, fid: str, data: bytes) -> dict:
    """낙서 지우개로 지운 결과(PNG)를 그림의 정리본으로 저장한다. 원래 정리 단계(levels)는 그대로 남는다."""
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    fig = _figure(p, fid)
    _require_not_redrawing(fig)
    if fig.get("state") != "ready":
        raise ApiError(409, "PROBLEM_BUSY")
    base_ref = erase_base_ref(fig)   # 정리 단계를 고르지 않은 원본 그림도 지울 수 있다
    if not base_ref:
        raise ApiError(409, "FIGURE_NOT_CLEANED")
    base = store.get(base_ref)
    if base is None:
        raise ApiError(404, "NOT_FOUND")
    png = prepare_erased(data, base[0], settings.max_image_bytes)
    new_ref = new_id("img")
    store.put(new_ref, png, "image/png")
    try:
        p.content = {**p.content, "figures": [
            _clear_applied(dict(f, clean_ref=new_ref, erased=True, use="clean")) if f.get("id") == fid else f
            for f in p.content["figures"]]}
        _bump(p)
        session.commit()
    except Exception:
        session.rollback()
        _drop_files(store, new_ref)   # 저장은 됐는데 기록이 실패하면 방금 올린 파일을 치운다
        raise
    if fig.get("erased"):
        _drop_files(store, fig.get("clean_ref"))  # 이전에 지운 결과는 더 쓰지 않는다(바탕이 원본이어도 지운 결과는 clean_ref다)
    _drop_files(store, _undo_file(fig))   # AI 복원 위에 지우면 되돌릴 곳이 없어진다
    return problem_view(session, p)


def reset_figure_erased(session, store, owner: str, pid: str, fid: str) -> dict:
    """지운 결과를 버리고 고른 정리 단계의 그림으로 되돌린다(지운 적이 없으면 아무것도 안 한다)."""
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    fig = _figure(p, fid)
    _require_not_redrawing(fig)
    if fig.get("state") != "ready":
        raise ApiError(409, "PROBLEM_BUSY")
    if not fig.get("erased"):
        return problem_view(session, p)
    level = fig.get("clean_level") or 0
    if fig.get("clean_color") == "pick":   # 색을 골라 지운 그림은 그 결과(pick_ref)로 돌아간다
        ref = fig.get("pick_ref") if level else None
    else:
        ref = (fig.get("levels") or {}).get(_level_key(level, fig.get("clean_color"))) if level else None
    p.content = {**p.content, "figures": [
        _clear_applied(dict(f, clean_ref=ref, use="clean" if ref else "raw", erased=False)) if f.get("id") == fid else f
        for f in p.content["figures"]]}
    _bump(p)
    session.commit()
    _drop_files(store, fig.get("clean_ref"), _undo_file(fig))
    return problem_view(session, p)


MAX_REMOVED_FIGURES = 10   # 되살릴 수 있게 보관하는 지운 그림 수(문제당)


def delete_figure(session, owner: str, pid: str, fid: str) -> dict:
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    fig = _figure(p, fid)
    # 파일은 지우지 않고 그림 정보만 보관해 두면 언제든 되살릴 수 있다.
    # content 안에 두면 자동 저장이 content를 새로 만들 때 사라지므로 ocr_meta에 둔다.
    meta = dict(p.ocr_meta or {})
    kept = {k: v for k, v in fig.items() if k != "choice_split"}   # 되살릴 때 선택지에서 빠진 채 숨지 않게 표시를 뗀다
    removed = [dict(kept, removed_at=datetime.now(timezone.utc).isoformat())] + [
        r for r in meta.get("removed_figures") or [] if r.get("id") != fid]
    p.ocr_meta = {**meta, "removed_figures": removed[:MAX_REMOVED_FIGURES]}
    content = strip_split(p.content, fid) if split_figure(p.content, fid) else p.content
    def _strip_box_fig(b):
        if not is_box_block(b):
            return b
        paras = b.get("paragraphs") or []
        kept = []
        changed = False
        for para in paras:
            inls = line_inlines(para)
            if any(is_whole_figure_inline(il) and il.get("fig") == fid for il in inls):
                changed = True
                rest = [il for il in inls if not (is_whole_figure_inline(il) and il.get("fig") == fid)]
                if rest:
                    kept.append({"inlines": rest})
            else:
                kept.append(para)
        return {**b, "paragraphs": kept or [{"inlines": []}]} if changed else b

    content = {**content, "stem": [_strip_box_fig(b) for b in content.get("stem") or []   # 이 그림의 자리표시(본문·상자 안)도 함께 뺀다
                                   if not (isinstance(b, dict) and b.get("type") == "figure" and b.get("fig") == fid)]}
    p.content = {**content, "figures": [f for f in content["figures"] if f.get("id") != fid]}
    p.search_text = search_text(p.content)
    _bump(p)
    session.commit()
    return problem_view(session, p)


def discard_removed_figure(session, store, owner: str, pid: str, fid: str) -> dict:
    """지운 그림 보관 목록에서 그림을 완전히 없앤다(되살릴 수 없다). 그 그림의 파일도 지운다."""
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    meta = dict(p.ocr_meta or {})
    removed = list(meta.get("removed_figures") or [])
    fig = next((r for r in removed if r.get("id") == fid), None)
    if fig is None:
        raise ApiError(404, "NOT_FOUND")
    p.ocr_meta = {**meta, "removed_figures": [r for r in removed if r.get("id") != fid]}
    _bump(p)
    session.commit()
    _drop_files(store, *{fig.get("raw_ref"), fig.get("clean_ref"), fig.get("pick_ref"),
                         (fig.get("redraw") or {}).get("preview_ref"), _undo_file(fig),
                         *(fig.get("levels") or {}).values()} - {None})
    return problem_view(session, p)


def restore_figure(session, owner: str, pid: str, fid: str) -> dict:
    """지운 그림을 되살린다(보관 중인 것만). 한 문제의 그림 수 한도는 그대로 지킨다."""
    p = _load(session, owner, pid, lock=True)
    _require_editable(p)
    meta = dict(p.ocr_meta or {})
    removed = list(meta.get("removed_figures") or [])
    fig = next((r for r in removed if r.get("id") == fid), None)
    if fig is None:
        raise ApiError(404, "NOT_FOUND")
    figures = list((p.content or {}).get("figures") or [])
    if len(figures) >= MAX_FIGURES:
        raise ApiError(422, "REQUEST_INVALID", "한 문제에 넣을 수 있는 그림 수를 넘었어요.")
    fig = {k: v for k, v in fig.items() if k != "removed_at"}
    if (fig.get("redraw") or {}).get("state") == "running":   # 지우는 사이 작업 결과는 버려졌다
        fig["redraw"] = None
    p.ocr_meta = {**meta, "removed_figures": [r for r in removed if r.get("id") != fid]}
    p.content = {**p.content, "figures": figures + [fig]}
    p.search_text = search_text(p.content)
    _bump(p)
    if fig.get("state") == "processing":  # 정리 도중 지웠다면 그 작업은 버려졌으므로 다시 시킨다
        enqueue(session, owner, "figure_clean", "figure", fid)
    session.commit()
    return problem_view(session, p)
