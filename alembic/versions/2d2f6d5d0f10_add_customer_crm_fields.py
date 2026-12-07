"""Add customer CRM fields and lookup aliases

Revision ID: 2d2f6d5d0f10
Revises: b6c4a172d950
Create Date: 2026-11-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "2d2f6d5d0f10"
down_revision: Union[str, Sequence[str], None] = "b6c4a172d950"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "customers",
        sa.Column("customer_code", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "customers",
        sa.Column("customer_name", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "customers",
        sa.Column("mobile_number", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "customers",
        sa.Column("alternate_mobile", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "customers",
        sa.Column("gender", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "customers",
        sa.Column("date_of_birth", sa.Date(), nullable=True),
    )
    op.add_column(
        "customers",
        sa.Column("city", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "customers",
        sa.Column("state", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "customers",
        sa.Column("pincode", sa.String(length=10), nullable=True),
    )
    op.add_column(
        "customers",
        sa.Column("gst_number", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "customers",
        sa.Column(
            "customer_type",
            sa.String(length=30),
            server_default="Normal",
            nullable=True,
        ),
    )
    op.add_column(
        "customers",
        sa.Column(
            "credit_limit",
            sa.Numeric(precision=12, scale=2),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column(
        "customers",
        sa.Column(
            "opening_balance",
            sa.Numeric(precision=12, scale=2),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column(
        "customers",
        sa.Column(
            "current_balance",
            sa.Numeric(precision=12, scale=2),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column(
        "customers",
        sa.Column(
            "loyalty_points",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column(
        "customers",
        sa.Column("membership_id", sa.String(length=50), nullable=True),
    )

    op.execute(
        """
        UPDATE customers
        SET customer_code = 'CUST-' || LPAD(CAST(id AS TEXT), 4, '0'),
            customer_name = name,
            mobile_number = phone,
            customer_type = 'Normal',
            credit_limit = 0,
            opening_balance = 0,
            current_balance = 0,
            loyalty_points = 0
        WHERE customer_code IS NULL
        """
    )
    op.alter_column("customers", "customer_code", nullable=False)
    op.create_index(
        op.f("ix_customers_customer_code"),
        "customers",
        ["customer_code"],
        unique=True,
    )
    op.create_index(
        op.f("ix_customers_customer_name"),
        "customers",
        ["customer_name"],
        unique=False,
    )
    op.create_index(
        op.f("ix_customers_mobile_number"),
        "customers",
        ["mobile_number"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_customers_mobile_number"), table_name="customers")
    op.drop_index(op.f("ix_customers_customer_name"), table_name="customers")
    op.drop_index(op.f("ix_customers_customer_code"), table_name="customers")
    op.drop_column("customers", "membership_id")
    op.drop_column("customers", "loyalty_points")
    op.drop_column("customers", "current_balance")
    op.drop_column("customers", "opening_balance")
    op.drop_column("customers", "credit_limit")
    op.drop_column("customers", "customer_type")
    op.drop_column("customers", "gst_number")
    op.drop_column("customers", "pincode")
    op.drop_column("customers", "state")
    op.drop_column("customers", "city")
    op.drop_column("customers", "date_of_birth")
    op.drop_column("customers", "gender")
    op.drop_column("customers", "alternate_mobile")
    op.drop_column("customers", "mobile_number")
    op.drop_column("customers", "customer_name")
    op.drop_column("customers", "customer_code")
