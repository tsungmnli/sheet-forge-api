"""계정 역할을 바꾼다. 개발자(developer)는 호출 원장·CSV·단가표·프롬프트 미리 보기를 쓸 수 있다. 화면에서는 바꿀 수 없다.

  uv run python scripts/set_role.py 개발자@example.com developer
  uv run python scripts/set_role.py 개발자@example.com teacher     # 되돌리기
  uv run python scripts/set_role.py --list                         # 개발자 계정 목록

가입한 계정만 바꿀 수 있다. 바꾸면 다음 요청부터 바로 적용된다(서버를 다시 시작하지 않아도 된다).
저장소 루트의 .env(또는 환경 변수)에서 DB 주소를 읽는다. 운영 DB를 바꾸려면 그 DB 주소가 들어 있어야 한다.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.api.accounts.schemas_auth import normalize_email  # noqa: E402
from app.api.core.settings import Settings  # noqa: E402
from app.db.database import Database  # noqa: E402
from app.db.models import User  # noqa: E402

ROLES = ("teacher", "developer")


def main() -> int:
    ap = argparse.ArgumentParser(description="계정 역할 바꾸기")
    ap.add_argument("email", nargs="?", help="가입한 이메일 주소")
    ap.add_argument("role", nargs="?", choices=ROLES, help="teacher(기본) 또는 developer")
    ap.add_argument("--list", action="store_true", help="개발자 계정 목록을 보여 준다")
    args = ap.parse_args()
    settings = Settings.from_env()
    if not settings.database_url:
        print("SHEET_FORGE_DATABASE_URL이 없어요. .env를 확인해 주세요.")
        return 1
    if not args.list and not (args.email and args.role):
        ap.print_usage()
        print("이메일과 역할(teacher | developer)을 함께 적어 주세요.")
        return 1
    db = Database(settings.database_url, "", 1, settings.db_connect_timeout_s)
    try:
        with db.session() as session:
            if args.list:
                rows = session.execute(select(User.email).where(User.role == "developer").order_by(User.email)).scalars().all()
                print("\n".join(rows) if rows else "개발자 계정이 없어요.")
                return 0
            try:
                email = normalize_email(args.email)
            except ValueError as exc:
                print(exc)
                return 1
            user = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
            if user is None:
                print(f"가입한 계정이 아니에요: {email}")
                return 1
            if user.role == args.role:
                print(f"이미 {args.role}예요: {email}")
                return 0
            before, user.role = user.role, args.role
            session.commit()
            print(f"{email}: {before} -> {args.role}")
    finally:
        db.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
