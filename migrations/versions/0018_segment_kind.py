"""구간 종류(segments.kind): essay(논술형) | normal | null(모름).

문제 번호(number)는 숫자만 두고 "논술형"인지는 따로 저장한다. 내보낼 때 종류에 맞춰 [논술형 N]으로 조립한다.
이미 있는 구간은 null로 두고, 내보낼 때 글 모양으로 가려내는 폴백을 쓴다(되돌리기 쉽게 값을 채워 넣지 않는다).

Revision ID: 0018
Revises: 0017
"""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("segments", sa.Column("kind", sa.String(10), nullable=True))


def downgrade() -> None:
    op.drop_column("segments", "kind")
