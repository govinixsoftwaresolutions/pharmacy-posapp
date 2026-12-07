"""Keep refresh sessions active until explicitly revoked.

Revision ID: d3e6f4a91c72
Revises: a6d9f3b2c701, c36f40a1d287
Create Date: 2026-11-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d3e6f4a91c72"
down_revision: Union[str, Sequence[str], None] = (
    "a6d9f3b2c701",
    "c36f40a1d287",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "auth_sessions",
        "expires_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=True,
    )
    op.add_column(
        "auth_sessions",
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE auth_sessions SET expires_at = CURRENT_TIMESTAMP "
            "WHERE expires_at IS NULL"
        )
    )
    op.drop_column("auth_sessions", "last_used_at")
    op.alter_column(
        "auth_sessions",
        "expires_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
    )
