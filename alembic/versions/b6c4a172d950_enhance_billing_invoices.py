"""enhance billing invoices and idempotent checkout

Revision ID: b6c4a172d950
Revises: d2e7a9c14b63
Create Date: 2026-11-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b6c4a172d950"
down_revision: Union[str, Sequence[str], None] = "d2e7a9c14b63"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("sales", sa.Column("patient_name", sa.String(length=200), nullable=True))
    op.add_column(
        "sales",
        sa.Column(
            "bill_discount_amount",
            sa.Numeric(precision=12, scale=2),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column(
        "sales",
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "sales",
        sa.Column("idempotency_fingerprint", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "sales", sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("sales", sa.Column("cancellation_reason", sa.Text(), nullable=True))
    op.add_column(
        "sales",
        sa.Column(
            "refund_status",
            sa.String(length=20),
            server_default="not_refunded",
            nullable=False,
        ),
    )
    op.create_unique_constraint(
        "uq_sales_idempotency_key", "sales", ["idempotency_key"]
    )
    op.create_check_constraint(
        "ck_sale_refund_status",
        "sales",
        "refund_status IN ('not_refunded', 'pending', 'refunded')",
    )
    op.add_column(
        "sale_items",
        sa.Column(
            "mrp",
            sa.Numeric(precision=12, scale=2),
            server_default="0",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("sale_items", "mrp")
    op.drop_constraint("ck_sale_refund_status", "sales", type_="check")
    op.drop_constraint("uq_sales_idempotency_key", "sales", type_="unique")
    op.drop_column("sales", "refund_status")
    op.drop_column("sales", "cancellation_reason")
    op.drop_column("sales", "cancelled_at")
    op.drop_column("sales", "idempotency_fingerprint")
    op.drop_column("sales", "idempotency_key")
    op.drop_column("sales", "bill_discount_amount")
    op.drop_column("sales", "patient_name")
