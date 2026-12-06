"""segments.origin: 칸이 어디서 생겼는지(ai = AI가 잡음, manual = 선생님이 직접 추가). 수정 사례에서 출처를 가를 때 쓴다.

AI가 잡은 칸은 ai_bbox가 항상 있으므로 'ai'로 채운다. ai_bbox가 없는 칸은 옛 칸과 직접 추가한 칸을 가를 수 없어 null로 둔다(소급 불가).
이 뒤에 만들어지는 칸부터 출처가 기록된다.

Revision ID: 0021
Revises: 0020
"""
import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("segments", sa.Column("origin", sa.String(10), nullable=True))
    op.execute("UPDATE segments SET origin = 'ai' WHERE ai_bbox IS NOT NULL")


def downgrade() -> None:
    op.drop_column("segments", "origin")
