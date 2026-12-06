"""segments.ai_bbox: AI가 처음 잡은 영역을 따로 남긴다(고친 영역과 비교용).

값은 좌표 숫자뿐이다. 이미 있는 칸과 선생님이 직접 추가한 칸은 null로 둔다(소급 불가, 값을 채워 넣지 않는다).

Revision ID: 0019
Revises: 0018
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("segments", sa.Column("ai_bbox", JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("segments", "ai_bbox")
