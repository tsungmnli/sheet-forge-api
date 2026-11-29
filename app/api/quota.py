"""그림 AI 복원 하루 한도(redraw_usage). 읽기 한도(problem_service.consume_reads)와 같은 방식이다.
'하루'는 한국 시간 기준이고, 요청할 때 미리 세며(동시에 눌러도 넘지 않게 한 줄 upsert), 호출하지 못하고 끝나면 돌려준다.
커밋은 호출하는 쪽이 한다(요청·작업과 같은 트랜잭션)."""
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ..db.models import ReadUsage, RedrawUsage
from .errors import ApiError
from .problem_service import _today

KST = timezone(timedelta(hours=9))


def consume_redraw(session, owner: str, limit: int, now) -> int:
    """한 번 쓴다. 넘으면 429 REDRAW_LIMIT. 쓴 뒤의 오늘 사용 횟수를 돌려준다."""
    if limit <= 0:
        raise ApiError(429, "REDRAW_LIMIT")
    stmt = (pg_insert(RedrawUsage).values(owner_id=owner, day=_today(now), units=1)
            .on_conflict_do_update(index_elements=["owner_id", "day"], set_={"units": RedrawUsage.units + 1},
                                   where=(RedrawUsage.units + 1 <= limit))
            .returning(RedrawUsage.units))
    row = session.execute(stmt).first()
    if row is None:
        raise ApiError(429, "REDRAW_LIMIT")
    return int(row[0])


def refund_redraw(session, owner: str, day_of) -> None:
    """이미지 모델을 부르지 못하고 끝난 요청의 한 번을 돌려준다. day_of는 요청 시각(그날 몫에서 뺀다). 0 밑으로는 내리지 않는다."""
    session.execute(update(RedrawUsage).where(RedrawUsage.owner_id == owner, RedrawUsage.day == _today(day_of))
                    .values(units=func.greatest(RedrawUsage.units - 1, 0)))


def used_today(session, owner: str, now) -> dict:
    """오늘 쓴 횟수: {"redraw": n, "read": n}."""
    day = _today(now)
    out = {}
    for key, table in (("redraw", RedrawUsage), ("read", ReadUsage)):
        out[key] = int(session.execute(select(table.units).where(table.owner_id == owner, table.day == day))
                       .scalar_one_or_none() or 0)
    return out


def day_start(now) -> datetime:
    """오늘(한국 시간) 0시. 오늘 사용량 집계의 시작점."""
    return datetime.combine(_today(now), time(0), KST)


def resets_at(now) -> datetime:
    """한도가 다시 차는 시각(다음 날 한국 시간 0시)."""
    return day_start(now) + timedelta(days=1)
