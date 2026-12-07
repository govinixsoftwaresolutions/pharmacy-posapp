"""add missing lookup indexes

Revision ID: f1a9c6d42b80
Revises: 3dbd68174cae
Create Date: 2026-11-13

"""
from typing import Sequence, Union

from alembic import op


revision: str = "f1a9c6d42b80"
down_revision: Union[str, Sequence[str], None] = "3dbd68174cae"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_cash_transactions_transaction_type",
        "cash_transactions",
        ["transaction_type"],
    )
    op.create_index(
        "ix_employee_leaves_end_date",
        "employee_leaves",
        ["end_date"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_employee_leaves_end_date",
        table_name="employee_leaves",
    )
    op.drop_index(
        "ix_cash_transactions_transaction_type",
        table_name="cash_transactions",
    )
