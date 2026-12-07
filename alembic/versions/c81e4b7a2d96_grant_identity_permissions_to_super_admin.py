"""Grant identity management permissions to the configured Super Admin role.

Revision ID: c81e4b7a2d96
Revises: f18a26d91c73
Create Date: 2026-11-17
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c81e4b7a2d96"
down_revision: Union[str, Sequence[str], None] = "f18a26d91c73"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SUPER_ADMIN_ROLE_NAME = "Ashok"
IDENTITY_PERMISSIONS = (
    ("system.identity.view", "View user and role information."),
    ("system.identity.manage", "Create, update, and delete users and roles."),
)


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            INSERT INTO permissions (code, description)
            VALUES (:code, :description)
            ON CONFLICT (code) DO NOTHING
            """
        ),
        [
            {"code": code, "description": description}
            for code, description in IDENTITY_PERMISSIONS
        ],
    )
    bind.execute(
        sa.text(
            """
            INSERT INTO role_permissions (role_id, permission_id)
            SELECT role.id, permission.id
            FROM roles AS role
            CROSS JOIN permissions AS permission
            WHERE role.name = :role_name
              AND role.is_active IS TRUE
              AND permission.code IN (:view_code, :manage_code)
            ON CONFLICT (role_id, permission_id) DO NOTHING
            """
        ),
        {
            "role_name": SUPER_ADMIN_ROLE_NAME,
            "view_code": IDENTITY_PERMISSIONS[0][0],
            "manage_code": IDENTITY_PERMISSIONS[1][0],
        },
    )


def downgrade() -> None:
    pass
