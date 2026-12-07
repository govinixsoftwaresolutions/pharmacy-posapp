"""Add actor and quantity snapshots to stock transactions.

Revision ID: f4a8d97c2e61
Revises: e71d0d24bf8a
Create Date: 2026-07-14
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f4a8d97c2e61"
down_revision: Union[str, Sequence[str], None] = "e71d0d24bf8a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "stock_transactions",
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_stock_transactions_actor_user_id_users",
        "stock_transactions",
        "users",
        ["actor_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_stock_transactions_actor_user_id",
        "stock_transactions",
        ["actor_user_id"],
    )
    op.add_column(
        "stock_transactions",
        sa.Column("previous_quantity", sa.Numeric(12, 3), nullable=True),
    )
    op.add_column(
        "stock_transactions",
        sa.Column("new_quantity", sa.Numeric(12, 3), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("stock_transactions", "new_quantity")
    op.drop_column("stock_transactions", "previous_quantity")
    op.drop_index(
        "ix_stock_transactions_actor_user_id", table_name="stock_transactions"
    )
    op.drop_constraint(
        "fk_stock_transactions_actor_user_id_users",
        "stock_transactions",
        type_="foreignkey",
    )
    op.drop_column("stock_transactions", "actor_user_id")
