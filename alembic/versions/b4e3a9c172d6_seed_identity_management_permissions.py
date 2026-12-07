"""Seed role and user management permissions

Revision ID: b4e3a9c172d6
Revises: a7c914e2b6f0
Create Date: 2026-11-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b4e3a9c172d6"
down_revision: Union[str, Sequence[str], None] = "a7c914e2b6f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.bulk_insert(
        sa.table(
            "permissions",
            sa.column("code", sa.String),
            sa.column("description", sa.Text),
        ),
        [
            {
                "code": "system.identity.view",
                "description": "View user and role information.",
            },
            {
                "code": "system.identity.manage",
                "description": "Create, update, and delete users and roles.",
            },
        ],
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM role_permissions
        WHERE permission_id IN (
            SELECT id FROM permissions
            WHERE code IN ('system.identity.view', 'system.identity.manage')
        )
        """
    )
    op.execute(
        "DELETE FROM permissions WHERE code IN ('system.identity.view', 'system.identity.manage')"
    )
