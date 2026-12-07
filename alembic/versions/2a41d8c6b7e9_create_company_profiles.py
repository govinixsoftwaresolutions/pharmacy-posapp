"""create company profiles

Revision ID: 2a41d8c6b7e9
Revises: 8df4c531b1a2
Create Date: 2026-11-08 13:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "2a41d8c6b7e9"
down_revision: Union[str, Sequence[str], None] = "8df4c531b1a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "company_profiles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=False),
        sa.Column("company_display_name", sa.String(length=200), nullable=True),
        sa.Column("company_logo", sa.String(length=500), nullable=True),
        sa.Column("address_line1", sa.String(length=250), nullable=True),
        sa.Column("address_line2", sa.String(length=250), nullable=True),
        sa.Column("city", sa.String(length=100), nullable=True),
        sa.Column("district", sa.String(length=100), nullable=True),
        sa.Column("state", sa.String(length=100), nullable=True),
        sa.Column("country", sa.String(length=100), nullable=True),
        sa.Column("pincode", sa.String(length=10), nullable=True),
        sa.Column("phone_number", sa.String(length=32), nullable=True),
        sa.Column("mobile_number", sa.String(length=32), nullable=True),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("website", sa.String(length=255), nullable=True),
        sa.Column("gstin", sa.String(length=15), nullable=True),
        sa.Column("pan_number", sa.String(length=10), nullable=True),
        sa.Column("drug_license_number_1", sa.String(length=100), nullable=True),
        sa.Column("drug_license_number_2", sa.String(length=100), nullable=True),
        sa.Column("fssai_license_number", sa.String(length=100), nullable=True),
        sa.Column("invoice_prefix", sa.String(length=30), nullable=True),
        sa.Column("invoice_footer", sa.Text(), nullable=True),
        sa.Column("terms_and_conditions", sa.Text(), nullable=True),
        sa.Column(
            "default_print_format",
            sa.String(length=10),
            server_default="A4",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("id = 1", name="ck_company_profiles_singleton"),
        sa.CheckConstraint(
            "default_print_format IN ('A4', 'A5', '80mm', '58mm')",
            name="ck_company_profiles_print_format",
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("company_profiles")
