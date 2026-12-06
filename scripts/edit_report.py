"""A-2: 선생님이 고친 양을 숫자로 집계한다(읽기 전용). 개발자 도구 > 수정 현황 화면과 같은 집계다.

  uv run python scripts/edit_report.py                    # 전체
  uv run python scripts/edit_report.py --since 2026-12-07  # 이 날짜(포함) 이후에 만든 것만

저장소 루트의 .env(또는 환경 변수)에서 DB 주소를 읽는다. 문제 내용·글자·계정은 읽지 않는다.
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.api.core.settings import Settings  # noqa: E402
from app.api.usage.edit_report import build_report  # noqa: E402
from app.db.database import Database  # noqa: E402


def pct(n: int, d: int) -> str:
    return f"{n}/{d} ({n / d * 100:.1f}%)" if d else f"{n}/0"


def main() -> int:
    ap = argparse.ArgumentParser(description="고친 양 집계(읽기 전용)")
    ap.add_argument("--since", help="YYYY-MM-DD, 이 날짜 이후에 만든 것만")
    args = ap.parse_args()
    since = datetime.strptime(args.since, "%Y-%m-%d").replace(tzinfo=timezone.utc) if args.since else None
    settings = Settings.from_env()
    if not settings.database_url:
        print("SHEET_FORGE_DATABASE_URL이 없어요. .env를 확인해 주세요.")
        return 1
    db = Database(settings.database_url, settings.database_url_ro, 1, settings.db_connect_timeout_s)
    with db.ro_session() as s:
        r = build_report(s, since)
    sg, pr = r["segments"], r["problems"]
    print("== 영역(AI가 처음 잡은 칸 기준) ==")
    print(f"AI 칸 {sg['ai_total']}개 중 지운 칸 {pct(sg['removed'], sg['ai_total'])}, 남은 칸 {sg['kept']}개")
    for b in sg["buckets"]:
        print(f"  겹침 {b['label']:<8} {pct(b['count'], sg['kept'])}")
    print(f"ai_bbox 없는 칸(옛 칸 또는 직접 추가): {sg['no_ai']}개")
    print("\n== 내용(확인한 문제 기준) ==")
    print(f"읽은 문제 {pr['read']}개, 확인해서 집계된 문제 {pr['confirmed']}개, 그중 고친 문제 {pct(pr['touched'], pr['confirmed'])}")
    for k in pr["kinds"]:
        print(f"  {k['kind']:<11} 고친 조각 {pct(k['edited'], k['of'])}")
    c = pr["converted"]
    print(f"수식↔글자 전환(집계 {c['problems']}개 문제, 전환 있는 문제 {c['problems_with']}개): "
          f"수식→글자 {c['math_to_text']}, 글자→수식 {c['text_to_math']}")
    print("  ※ 전환 수는 대략적인 값이고, AI 오류와 선생님 취향 수정이 섞여 있어요.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
