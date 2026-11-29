"""usage_events에 시험지·사진 id를 남긴다(시험지별·사진별 토큰 조회).

예전 기록은 아직 남아 있는 사진·문제를 따라 채운다. 이미 영구 삭제된 대상의 기록은 비워 둔다.

Revision ID: 0012
Revises: 0011
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

_BACKFILL_PAGES = """
UPDATE usage_events AS u SET exam_id = p.exam_id, page_id = p.id
FROM pages AS p
WHERE u.job_kind = 'page_process' AND u.target_id = p.id AND u.owner_id = p.owner_id
"""

_BACKFILL_PROBLEMS = """
UPDATE usage_events AS u SET exam_id = pr.exam_id, page_id = s.page_id
FROM problems AS pr JOIN segments AS s ON s.id = pr.segment_id
WHERE u.job_kind IN ('problem_read', 'problem_reread') AND u.target_id = pr.id AND u.owner_id = pr.owner_id
"""


def upgrade() -> None:
    op.add_column("usage_events", sa.Column("exam_id", sa.String(40), nullable=True))
    op.add_column("usage_events", sa.Column("page_id", sa.String(40), nullable=True))
    op.execute(_BACKFILL_PAGES)
    op.execute(_BACKFILL_PROBLEMS)
    op.create_index("ix_usage_events_owner_exam", "usage_events", ["owner_id", "exam_id"])


def downgrade() -> None:
    op.drop_index("ix_usage_events_owner_exam", table_name="usage_events")
    op.drop_column("usage_events", "page_id")
    op.drop_column("usage_events", "exam_id")
