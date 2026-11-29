"""그림 AI 복원 하루 횟수(redraw_usage). 읽기 한도(read_usage)와 같은 모양이다.

Revision ID: 0015
Revises: 0014
"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "redraw_usage",
        sa.Column("owner_id", sa.String(64), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("units", sa.Integer(), nullable=False, server_default="0"),
        sa.PrimaryKeyConstraint("owner_id", "day", name="pk_redraw_usage"))


def downgrade() -> None:
    op.drop_table("redraw_usage")
