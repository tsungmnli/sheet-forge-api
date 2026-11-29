"""사용량 기록에 비용 저장(usage_events.cost_usd). 단가가 바뀌어도 과거 비용이 다시 계산되지 않게 한다.

기존 기록은 2026-11 가격표(유료 Standard, 100만 토큰당 USD)로 한 번 채운다. 마이그레이션에 값을 박아 두는 것은
나중에 코드 기본 단가가 바뀌어도 이 시점의 계산이 달라지지 않게 하려는 것이다. 그 밖의 모델은 null로 둔다(조회할 때 지금 단가).

Revision ID: 0017
Revises: 0016
"""
import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

# 모델: (입력, 글·생각 출력, 이미지 출력)
PRICES_2026_11 = {
    "gemini-3-pro-image": (2.0, 12.0, 120.0),
    "gemini-3.5-flash-lite": (0.30, 2.50, 2.50),
    "gemini-3.8-flash": (0.75, 3.75, 3.75),
}


def upgrade() -> None:
    op.add_column("usage_events", sa.Column("cost_usd", sa.Float(), nullable=True))
    # image_output_tokens는 output_tokens의 일부, 생각 토큰은 출력 단가(pricing.cost_of와 같은 계산)
    stmt = sa.text(
        "UPDATE usage_events SET cost_usd = ROUND(CAST((input_tokens * :pin"
        " + GREATEST(output_tokens - image_output_tokens + thinking_tokens, 0) * :pout"
        " + image_output_tokens * :pimg) / 1000000.0 AS numeric), 8)"
        " WHERE model = :model AND cost_usd IS NULL")
    for model, (pin, pout, pimg) in PRICES_2026_11.items():
        op.execute(stmt.bindparams(model=model, pin=pin, pout=pout, pimg=pimg))


def downgrade() -> None:
    op.drop_column("usage_events", "cost_usd")
