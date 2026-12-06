"""problems.edit_resolved: 개발자가 프롬프트에 반영했다고 표시한 수정 패턴(수정 사례에서 가린다).

값은 {"stamp": 표시할 때의 updated_at, "patterns": [...]}. 표시 뒤 문제가 바뀌면 stamp가 달라져 표시가 풀린다.
이미 있는 문제는 null로 둔다.

Revision ID: 0020
Revises: 0019
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("problems", sa.Column("edit_resolved", JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("problems", "edit_resolved")
