"""계정 역할(users.role): teacher(기본) | developer. 개발자 전용 API(호출 원장·CSV·단가표·프롬프트 미리 보기)를 가른다.

Revision ID: 0016
Revises: 0015
"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("role", sa.String(16), nullable=False, server_default="teacher"))
    op.create_check_constraint("ck_users_role", "users", "role IN ('teacher', 'developer')")


def downgrade() -> None:
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.drop_column("users", "role")
