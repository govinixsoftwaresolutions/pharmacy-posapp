"""add prescription details to sales

Revision ID: d2e7a9c14b63
Revises: c51a7b3d9e20
Create Date: 2026-11-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d2e7a9c14b63"
down_revision: Union[str, Sequence[str], None] = "c51a7b3d9e20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("sales", sa.Column("doctor_name", sa.String(length=200), nullable=True))
    op.add_column(
        "sales", sa.Column("prescription_number", sa.String(length=100), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("sales", "prescription_number")
    op.drop_column("sales", "doctor_name")
