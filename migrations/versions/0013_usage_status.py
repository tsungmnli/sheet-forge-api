"""usage_events에 호출 결과(status)를 남긴다. 예전 기록은 ok로 둔다.

Revision ID: 0013
Revises: 0012
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("usage_events", sa.Column("status", sa.String(20), nullable=False, server_default="ok"))


def downgrade() -> None:
    op.drop_column("usage_events", "status")
