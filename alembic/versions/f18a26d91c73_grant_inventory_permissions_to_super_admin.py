"""Grant Inventory permissions to the configured Super Admin role.

Revision ID: f18a26d91c73
Revises: d5c7a19e84b2
Create Date: 2026-11-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f18a26d91c73"
down_revision: Union[str, Sequence[str], None] = "d5c7a19e84b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SUPER_ADMIN_ROLE_NAME = "Ashok"


def upgrade() -> None:
    op.get_bind().execute(
        sa.text(
            """
            INSERT INTO role_permissions (role_id, permission_id)
            SELECT role.id, permission.id
            FROM roles AS role
            CROSS JOIN permissions AS permission
            WHERE role.name = :role_name
              AND role.is_active IS TRUE
              AND permission.code LIKE 'inventory.%'
            ON CONFLICT (role_id, permission_id) DO NOTHING
            """
        ),
        {"role_name": SUPER_ADMIN_ROLE_NAME},
    )


def downgrade() -> None:
    # Keep permission data and grants intact to avoid revoking live RBAC assignments.
    pass
