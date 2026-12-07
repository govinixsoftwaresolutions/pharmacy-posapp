"""Add permission for organization-wide leave visibility

Revision ID: c36f40a1d287
Revises: b4e3a9c172d6
Create Date: 2026-11-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c36f40a1d287"
down_revision: Union[str, Sequence[str], None] = "b4e3a9c172d6"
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
                "code": "hrms.leave.view_all",
                "description": "View leave requests and balances for all employees.",
            }
        ],
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM role_permissions
        WHERE permission_id IN (
            SELECT id FROM permissions WHERE code = 'hrms.leave.view_all'
        )
        """
    )
    op.execute("DELETE FROM permissions WHERE code = 'hrms.leave.view_all'")
