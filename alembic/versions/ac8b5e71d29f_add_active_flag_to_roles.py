"""add active flag to roles and seed public registration role

Revision ID: ac8b5e71d29f
Revises: f1a9c6d42b80
Create Date: 2026-11-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "ac8b5e71d29f"
down_revision: Union[str, Sequence[str], None] = "f1a9c6d42b80"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "roles",
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
    )
    roles = sa.table(
        "roles",
        sa.column("name", sa.String(length=50)),
        sa.column("description", sa.Text()),
        sa.column("is_active", sa.Boolean()),
    )
    op.bulk_insert(
        roles,
        [
            {
                "name": "public-registration",
                "description": "Restricted role assigned to public account registrations.",
                "is_active": True,
            }
        ],
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM roles WHERE name = 'public-registration' "
            "AND NOT EXISTS (SELECT 1 FROM users WHERE users.role_id = roles.id)"
        )
    )
    op.drop_column("roles", "is_active")
