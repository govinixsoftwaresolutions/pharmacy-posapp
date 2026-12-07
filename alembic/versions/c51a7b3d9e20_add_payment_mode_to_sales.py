"""add payment mode to sales

Revision ID: c51a7b3d9e20
Revises: 2a41d8c6b7e9
Create Date: 2026-11-08 23:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c51a7b3d9e20"
down_revision: Union[str, Sequence[str], None] = "2a41d8c6b7e9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "sales",
        sa.Column(
            "payment_mode",
            sa.String(length=20),
            server_default="CASH",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_sale_payment_mode",
        "sales",
        "payment_mode IN ('CASH', 'UPI', 'CARD', 'BANK_TRANSFER', 'CREDIT')",
    )
    op.drop_constraint("ck_payment_method", "payments", type_="check")
    op.create_check_constraint(
        "ck_payment_method",
        "payments",
        "payment_method IN ('cash', 'upi', 'card', 'bank_transfer', "
        "'mobile_money', 'insurance', 'other')",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE payments SET payment_method = 'mobile_money' "
        "WHERE payment_method = 'upi'"
    )
    op.drop_constraint("ck_payment_method", "payments", type_="check")
    op.create_check_constraint(
        "ck_payment_method",
        "payments",
        "payment_method IN ('cash', 'card', 'bank_transfer', "
        "'mobile_money', 'insurance', 'other')",
    )
    op.drop_constraint("ck_sale_payment_mode", "sales", type_="check")
    op.drop_column("sales", "payment_mode")
