"""토큰 사용량·비용 조회. 원장(usage_events)과 하루 한도 표를 읽기만 한다."""
import csv
import io
import logging
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...db.models import Exam, Page, Problem, UsageEvent, User
from . import pricing
from ..core.errors import ApiError
from .quota import day_start, resets_at, used_today
from ..core.repo import alive
from ..core.serialize import iso
from .usage_summary import build_exam_comparison, build_exam_usage, sum_rows

_log = logging.getLogger("sheet_forge.api")
_SUMS = (func.count().label("calls"),
         func.sum(UsageEvent.input_tokens).label("input_tokens"),
         func.sum(UsageEvent.output_tokens).label("output_tokens"),
         func.sum(UsageEvent.thinking_tokens).label("thinking_tokens"),
         func.sum(UsageEvent.image_output_tokens).label("image_output_tokens"),
         func.sum(UsageEvent.latency_ms).label("latency_ms"),
         # 비용: 기록할 때 저장한 값의 합 + 저장값이 없는 호출의 토큰(조회할 때 지금 단가로 계산). pricing.pricer 참고
         func.sum(UsageEvent.cost_usd).label("recorded_cost"),
         func.count().filter(UsageEvent.cost_usd.is_(None)).label("open_calls"),
         *(func.sum(getattr(UsageEvent, k)).filter(UsageEvent.cost_usd.is_(None)).label(f"open_{k}")
           for k in ("input_tokens", "output_tokens", "thinking_tokens", "image_output_tokens")))
ESTIMATE_SAMPLE = 10   # 예상 비용에 쓰는 최근 성공 생성 수


_COST_KEYS = ("cost_usd", "cost_per_page_usd")


def hide_costs(obj):
    """선생님 계정 응답에서 금액을 지운다(null). 선생님에게는 횟수·토큰만 보이고 금액은 개발자만 본다는 방침을
    화면이 아니라 응답에서 지킨다. 정렬(sort=cost) 같은 순서는 그대로 둔다."""
    if isinstance(obj, dict):
        return {k: None if k in _COST_KEYS else hide_costs(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [hide_costs(v) for v in obj]
    return obj


def prices(settings) -> tuple[dict, str | None]:
    """적용 중인 단가표와 설정 오류. 환경 변수 형식이 틀리면 코드 기본값만 쓰고 오류 문장을 돌려준다(조회가 깨지지 않게)."""
    try:
        return pricing.load_prices(settings.model_prices), None
    except ValueError as exc:
        _log.warning("MODEL_PRICES 무시: %s", exc)
        return dict(pricing.DEFAULT_PRICES), str(exc)


def figure_redraw_usage(session: Session, settings, owner: str, pid: str, fid: str) -> dict:
    """그림 한 장의 AI 복원 호출 기록. 문제가 본인 것이어야 하고, 그림이 지워졌어도 기록은 남아 있다."""
    p = session.execute(select(Problem.exam_id).where(Problem.id == pid, *alive(Problem, owner))).first()
    if p is None:
        raise ApiError(404, "NOT_FOUND")
    price = pricing.pricer(prices(settings)[0])
    events = session.execute(
        select(UsageEvent).where(UsageEvent.owner_id == owner, UsageEvent.job_kind == "figure_redraw",
                                 UsageEvent.target_id == fid, UsageEvent.exam_id == p.exam_id)
        .order_by(UsageEvent.id)).scalars().all()
    calls = []
    for e in events:
        c = {"id": e.id, "created_at": iso(e.created_at), "model": e.model, "status": e.status,
             "input_tokens": e.input_tokens, "output_tokens": e.output_tokens, "thinking_tokens": e.thinking_tokens,
             "image_output_tokens": e.image_output_tokens,
             "total_tokens": e.input_tokens + e.output_tokens + e.thinking_tokens, "latency_ms": e.latency_ms}
        c["cost_usd"] = pricing.usd(price({**c, "recorded_cost": e.cost_usd}))
        calls.append(c)
    total = sum_rows(({**c, "calls": 1, "recorded_cost": c["cost_usd"]} for c in calls), price)
    return {"figure_id": fid, "total": total, "calls": calls}


def exam_usage(session: Session, settings, owner: str, exam_id: str) -> dict:
    if session.execute(select(Exam.id).where(Exam.id == exam_id, *alive(Exam, owner))).first() is None:
        raise ApiError(404, "NOT_FOUND")
    pages = session.execute(
        select(Page.id, Page.position, Page.deleted_at).where(Page.exam_id == exam_id, Page.owner_id == owner)
        .order_by(Page.deleted_at.is_not(None), Page.position, Page.id)).all()
    mine = (UsageEvent.owner_id == owner, UsageEvent.exam_id == exam_id)
    keys = (UsageEvent.page_id, UsageEvent.call, UsageEvent.model, UsageEvent.status)
    rows = session.execute(select(*keys, *_SUMS).where(*mine).group_by(*keys)).mappings().all()
    last = session.execute(select(func.max(UsageEvent.created_at)).where(*mine)).scalar_one()
    out = build_exam_usage(
        exam_id, [(pid, None if deleted else position, deleted is not None) for pid, position, deleted in pages], rows,
        pricing.pricer(prices(settings)[0]))
    out["last_recorded_at"] = iso(last) if last else None
    return out


def redraw_estimate(session: Session, settings, owner: str) -> dict:
    """그림 한 장을 만들 때의 예상 비용. 지금 그림 모델로 성공한 최근 생성(최대 10번)의 평균, 없으면 대략값(1K 이미지 기준)."""
    model = settings.figure_model
    table, _ = prices(settings)
    recent = (select(UsageEvent.input_tokens, UsageEvent.output_tokens, UsageEvent.thinking_tokens,
                     UsageEvent.image_output_tokens)
              .where(UsageEvent.owner_id == owner, UsageEvent.call == "redraw", UsageEvent.model == model,
                     UsageEvent.status == "ok", UsageEvent.output_tokens > 0)
              .order_by(UsageEvent.id.desc()).limit(ESTIMATE_SAMPLE)).subquery()
    n, *avg = session.execute(select(func.count(), *(func.coalesce(func.avg(c), 0) for c in (
        recent.c.input_tokens, recent.c.output_tokens, recent.c.thinking_tokens, recent.c.image_output_tokens))
    )).one()
    keys = ("input_tokens", "output_tokens", "thinking_tokens", "image_output_tokens")
    tokens = dict(zip(keys, (round(float(v)) for v in avg))) if n else dict(pricing.DEFAULT_REDRAW_TOKENS)
    cost = pricing.usd(pricing.cost_of(tokens, table.get(model)))
    return {"model": model, "basis": "history" if n else "default", "sample_size": int(n), **tokens,
            "total_tokens": tokens["input_tokens"] + tokens["output_tokens"] + tokens["thinking_tokens"],
            "cost_usd": cost}


def today_usage(session: Session, settings, owner: str, now) -> dict:
    """오늘(한국 시간) 쓴 양과 남은 한도, 그림 한 장 예상 비용. 웹은 그림 버튼 옆 안내에, 개발자는 하루 비용 확인에 쓴다."""
    used = used_today(session, owner, now)
    start = day_start(now)
    keys = (UsageEvent.call, UsageEvent.model, UsageEvent.status)
    rows = session.execute(select(*keys, *_SUMS).where(UsageEvent.owner_id == owner, UsageEvent.created_at >= start)
                           .group_by(*keys)).mappings().all()
    total = sum_rows(rows, pricing.pricer(prices(settings)[0]))

    def quota(limit: int, n: int) -> dict:
        return {"limit": limit, "used": n, "remaining": max(limit - n, 0)}

    return {"day": start.date().isoformat(), "resets_at": iso(resets_at(now)),
            "redraw": {**quota(settings.daily_redraw_limit, used["redraw"]),
                       "estimate": redraw_estimate(session, settings, owner)},
            "read": quota(settings.daily_read_limit, used["read"]),   # 다시 읽기는 2로 센다
            "total": total}


def exam_comparison(session: Session, settings, owner: str, days: int, sort: str, limit: int, now) -> dict:
    """최근 days일 동안 토큰을 쓴 시험지끼리 비교. 휴지통·영구 삭제된 시험지도 쓴 만큼은 보여 준다(합계가 맞아야 한다)."""
    since = now - timedelta(days=days)
    keys = (UsageEvent.exam_id, UsageEvent.call, UsageEvent.model, UsageEvent.status)
    rows = session.execute(
        select(*keys, *_SUMS, func.max(UsageEvent.created_at).label("last_at"))
        .where(UsageEvent.owner_id == owner, UsageEvent.created_at >= since).group_by(*keys)).mappings().all()
    rows = [{**r, "last_at": iso(r["last_at"]) if r["last_at"] else None} for r in rows]
    ids = sorted({r["exam_id"] for r in rows if r["exam_id"]})
    meta = {}
    if ids:
        for e in session.execute(select(Exam.id, Exam.title, Exam.student, Exam.deleted_at)
                                 .where(Exam.id.in_(ids), Exam.owner_id == owner)):
            meta[e.id] = {"title": e.title, "student": e.student, "state": "trash" if e.deleted_at else "active"}
        for exam_id, n in session.execute(select(Page.exam_id, func.count(Page.id)).where(
                Page.exam_id.in_(ids), Page.owner_id == owner, Page.deleted_at.is_(None)).group_by(Page.exam_id)):
            meta.setdefault(exam_id, {})["page_count"] = n
    out = build_exam_comparison(rows, meta, pricing.pricer(prices(settings)[0]), sort, limit)
    return {**out, "days": days, "since": iso(since), "coverage": "partial"}


def user_usage(session: Session, settings, days: int, limit: int, now) -> dict:
    """개발자용: 최근 days일 동안 계정(선생님)별 AI 사용량과 원화 환산. 모든 계정을 센다.
    단가를 모르는 모델은 합계에서 빠지므로 unpriced로 따로 알려, 합계가 실제보다 작을 수 있음을 숨기지 않는다."""
    since = now - timedelta(days=days)
    keys = (UsageEvent.owner_id, UsageEvent.call, UsageEvent.model, UsageEvent.status)
    rows = session.execute(
        select(*keys, *_SUMS, func.max(UsageEvent.created_at).label("last_at"))
        .where(UsageEvent.created_at >= since).group_by(*keys)).mappings().all()
    price = pricing.pricer(prices(settings)[0])
    by_owner: dict = {}
    for r in rows:
        by_owner.setdefault(r["owner_id"], []).append(r)
    who = {u.id: u for u in session.execute(select(User.id, User.email, User.role).where(User.id.in_(list(by_owner)))
                                           ).all()} if by_owner else {}
    items = []
    for owner_id, mine in by_owner.items():
        total = sum_rows(mine, price)
        lasts = [r["last_at"] for r in mine if r["last_at"]]
        u = who.get(owner_id)
        items.append({"owner_id": owner_id, "email": u.email if u else None, "role": u.role if u else None,
                      "total": total,
                      "redraw_calls": sum(int(r["calls"]) for r in mine if r["call"] == "redraw"),
                      "last_used_at": iso(max(lasts)) if lasts else None})
    items.sort(key=lambda i: (-i["total"]["cost_usd"], -i["total"]["total_tokens"], i["owner_id"]))
    shown, rest = items[:limit], items[limit:]
    unpriced: dict = {}
    for r in rows:
        if price(r) is None:
            k = (r["call"], r["model"])
            unpriced[k] = unpriced.get(k, 0) + int(r["calls"] or 0)
    total = sum_rows(rows, price)
    return {"days": days, "since": iso(since), "total": total, "users": shown, "others_users": len(rest),
            "unpriced": [{"call": c, "model": m, "calls": n} for (c, m), n in sorted(unpriced.items())],
            "coverage": "partial"}


def prices_info(settings) -> dict:
    """개발자용: 적용 중인 단가표와, 지금 설정된 모델 중 단가가 없는 것(비용이 빠지는 곳)."""
    table, error = prices(settings)
    configured = {"segment": settings.segment_model, "read": settings.read_model,
                  "reread": settings.reread_model, "redraw": settings.figure_model}
    return {"unit": "USD per 1M tokens",
            "prices": [{"model": m, "input": p.input, "output": p.output, "image_output": p.image_output,
                        "source": p.source} for m, p in sorted(table.items())],
            "models": [{"use": use, "model": m, "priced": m in table} for use, m in configured.items()],
            "config_error": error}


# ---------- 호출 원장(개발자용) ----------
LEDGER_FIELDS = ("id", "created_at", "job_kind", "call", "model", "status", "exam_id", "page_id", "target_id",
                 "input_tokens", "output_tokens", "thinking_tokens", "image_output_tokens", "total_tokens",
                 "latency_ms", "cost_usd")


def _ledger_where(owner: str, f: dict) -> list:
    """f: since·until(datetime), exam_id·page_id·call·status·model·job_kind(문자열). 빈 값은 거르지 않는다."""
    cond = [UsageEvent.owner_id == owner]
    if f.get("since"):
        cond.append(UsageEvent.created_at >= f["since"])
    if f.get("until"):
        cond.append(UsageEvent.created_at < f["until"])
    for key in ("exam_id", "page_id", "call", "status", "model", "job_kind"):
        if f.get(key):
            cond.append(getattr(UsageEvent, key) == f[key])
    return cond


def _ledger_row(e, price) -> dict:
    r = {k: getattr(e, k) for k in LEDGER_FIELDS if k not in ("created_at", "total_tokens", "cost_usd")}
    r["created_at"] = iso(e.created_at)
    r["total_tokens"] = e.input_tokens + e.output_tokens + e.thinking_tokens
    r["cost_usd"] = pricing.usd(price({**r, "recorded_cost": e.cost_usd}))
    return r


def ledger(session: Session, settings, owner: str, filters: dict, limit: int, before: int | None) -> dict:
    """호출 원장을 최신순으로(한 줄 = LLM 호출 한 번). before(앞 쪽의 next_cursor)보다 오래된 것부터 limit개.
    total은 커서와 상관없이 거른 조건 전체의 합계다."""
    price = pricing.pricer(prices(settings)[0])
    cond = _ledger_where(owner, filters)
    page_cond = cond + ([UsageEvent.id < before] if before else [])
    events = session.execute(select(UsageEvent).where(*page_cond).order_by(UsageEvent.id.desc())
                             .limit(limit + 1)).scalars().all()
    more, events = len(events) > limit, events[:limit]
    keys = (UsageEvent.call, UsageEvent.model, UsageEvent.status)
    rows = session.execute(select(*keys, *_SUMS).where(*cond).group_by(*keys)).mappings().all()
    return {"items": [_ledger_row(e, price) for e in events],
            "next_cursor": events[-1].id if more and events else None, "total": sum_rows(rows, price)}


def ledger_csv(session: Session, settings, owner: str, filters: dict) -> tuple[str, bool]:
    """원장을 CSV로(최신순, 최대 max_usage_csv_rows줄). 엑셀에서 한글이 깨지지 않게 BOM을 붙인다. (본문, 잘렸는지)"""
    price = pricing.pricer(prices(settings)[0])
    cap = settings.max_usage_csv_rows
    events = session.execute(select(UsageEvent).where(*_ledger_where(owner, filters))
                             .order_by(UsageEvent.id.desc()).limit(cap + 1)).scalars()
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=LEDGER_FIELDS, lineterminator="\r\n")
    w.writeheader()
    n = 0
    for e in events:
        if n == cap:
            return "\ufeff" + buf.getvalue(), True
        w.writerow(_ledger_row(e, price))
        n += 1
    return "\ufeff" + buf.getvalue(), False

