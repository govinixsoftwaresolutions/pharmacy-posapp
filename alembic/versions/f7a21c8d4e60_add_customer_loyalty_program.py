"""add branch-scoped customer loyalty program

Revision ID: f7a21c8d4e60
Revises: d3e6f4a91c72
Create Date: 2026-11-23
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f7a21c8d4e60"
down_revision: Union[str, Sequence[str], None] = "d3e6f4a91c72"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "sales",
        sa.Column("loyalty_redeemed_points", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "sales",
        sa.Column("loyalty_earned_points", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        "ck_sale_loyalty_redeemed_nonnegative",
        "sales",
        "loyalty_redeemed_points >= 0",
    )
    op.create_check_constraint(
        "ck_sale_loyalty_earned_nonnegative",
        "sales",
        "loyalty_earned_points >= 0",
    )
    op.create_check_constraint(
        "ck_customer_loyalty_points_nonnegative", "customers", "loyalty_points >= 0"
    )
    op.create_table(
        "loyalty_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "warehouse_id",
            sa.Integer(),
            sa.ForeignKey("warehouses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "points_per_currency",
            sa.Numeric(12, 4),
            server_default="0.0100",
            nullable=False,
        ),
        sa.Column(
            "redemption_value",
            sa.Numeric(12, 4),
            server_default="1.0000",
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "points_per_currency > 0",
            name="ck_loyalty_points_per_currency_positive",
        ),
        sa.CheckConstraint(
            "redemption_value > 0", name="ck_loyalty_redemption_value_positive"
        ),
        sa.UniqueConstraint("warehouse_id", name="uq_loyalty_settings_warehouse"),
    )
    op.create_index(
        "ix_loyalty_settings_warehouse_id", "loyalty_settings", ["warehouse_id"]
    )
    op.create_table(
        "loyalty_transactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "customer_id",
            sa.Integer(),
            sa.ForeignKey("customers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "warehouse_id",
            sa.Integer(),
            sa.ForeignKey("warehouses.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "sale_id",
            sa.Integer(),
            sa.ForeignKey("sales.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "sales_return_id",
            sa.Integer(),
            sa.ForeignKey("sales_returns.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("transaction_type", sa.String(length=32), nullable=False),
        sa.Column("points_delta", sa.Integer(), nullable=False),
        sa.Column("reference_key", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("points_delta != 0", name="ck_loyalty_points_delta_nonzero"),
        sa.CheckConstraint(
            "transaction_type IN ('earn', 'redeem', 'earn_reversal', "
            "'redeem_reversal', 'return_earn_reversal', 'return_redeem_reversal')",
            name="ck_loyalty_transaction_type",
        ),
        sa.CheckConstraint(
            "(transaction_type IN ('earn', 'redeem_reversal', "
            "'return_redeem_reversal') AND points_delta > 0) OR "
            "(transaction_type IN ('redeem', 'earn_reversal', "
            "'return_earn_reversal') AND points_delta < 0)",
            name="ck_loyalty_transaction_sign",
        ),
        sa.UniqueConstraint("reference_key", name="uq_loyalty_reference_key"),
    )
    for column in ("customer_id", "warehouse_id", "sale_id", "sales_return_id", "created_at"):
        op.create_index(
            f"ix_loyalty_transactions_{column}",
            "loyalty_transactions",
            [column],
        )


def downgrade() -> None:
    for column in ("created_at", "sales_return_id", "sale_id", "warehouse_id", "customer_id"):
        op.drop_index(f"ix_loyalty_transactions_{column}", table_name="loyalty_transactions")
    op.drop_table("loyalty_transactions")
    op.drop_index("ix_loyalty_settings_warehouse_id", table_name="loyalty_settings")
    op.drop_table("loyalty_settings")
    op.drop_constraint(
        "ck_customer_loyalty_points_nonnegative", "customers", type_="check"
    )
    op.drop_constraint(
        "ck_sale_loyalty_earned_nonnegative", "sales", type_="check"
    )
    op.drop_constraint(
        "ck_sale_loyalty_redeemed_nonnegative", "sales", type_="check"
    )
    op.drop_column("sales", "loyalty_earned_points")
    op.drop_column("sales", "loyalty_redeemed_points")
