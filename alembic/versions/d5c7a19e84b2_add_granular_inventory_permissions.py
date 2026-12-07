"""Add granular Inventory permissions and preserve existing role grants.

Revision ID: d5c7a19e84b2
Revises: ac8b5e71d29f
Create Date: 2026-11-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d5c7a19e84b2"
down_revision: Union[str, Sequence[str], None] = "ac8b5e71d29f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


PERMISSIONS = (
    ("inventory.warehouse.view", "View warehouses."),
    ("inventory.warehouse.create", "Create warehouses."),
    ("inventory.warehouse.update", "Update warehouses."),
    ("inventory.warehouse.delete", "Delete warehouses."),
    ("inventory.location.view", "View racks and shelves."),
    ("inventory.location.create", "Create racks and shelves."),
    ("inventory.location.update", "Update racks and shelves."),
    ("inventory.location.delete", "Delete racks and shelves."),
    ("inventory.stock.view", "View warehouse stock and reports."),
    ("inventory.stock.create", "Create stock location assignments."),
    ("inventory.stock.update", "Update or move stock locations."),
    ("inventory.stock.delete", "Delete stock location assignments."),
    ("inventory.transfer.view", "View stock transfers."),
    ("inventory.transfer.create", "Create stock transfers."),
    ("inventory.transfer.update", "Update stock transfers and receipts."),
    ("inventory.transfer.approve", "Approve or reject stock transfers."),
    ("inventory.audit.view", "View stock audits."),
    ("inventory.audit.create", "Create stock audits."),
    ("inventory.audit.update", "Update or cancel stock audits."),
    ("inventory.audit.approve", "Approve stock audits."),
    ("inventory.damage.view", "View damaged stock records."),
    ("inventory.damage.create", "Create damaged stock records and images."),
    ("inventory.damage.approve", "Approve or reject damaged stock records."),
    ("inventory.expiry.view", "View expiry settings and alerts."),
    ("inventory.expiry.create", "Create expiry alerts."),
    ("inventory.expiry.update", "Update expiry settings and alert status."),
    ("inventory.reorder.view", "View reorder settings, suggestions, and forecasts."),
    ("inventory.reorder.update", "Update reorder settings and generate suggestions."),
    ("inventory.supplier_return.view", "View supplier returns."),
    ("inventory.supplier_return.create", "Create supplier returns."),
    ("inventory.supplier_return.update", "Update and dispatch supplier returns."),
    ("inventory.supplier_return.approve", "Approve or reject supplier returns."),
)


def upgrade() -> None:
    bind = op.get_bind()
    permission_insert = sa.text(
        """
        INSERT INTO permissions (code, description)
        VALUES (:code, :description)
        ON CONFLICT (code) DO NOTHING
        """
    )
    bind.execute(
        permission_insert,
        [{"code": code, "description": description} for code, description in PERMISSIONS],
    )

    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT DISTINCT existing_grant.role_id, target_permission.id
        FROM role_permissions AS existing_grant
        JOIN permissions AS existing_permission
          ON existing_permission.id = existing_grant.permission_id
        CROSS JOIN permissions AS target_permission
        WHERE existing_permission.code = 'inventory.view'
          AND target_permission.code LIKE 'inventory.%.view'
        ON CONFLICT (role_id, permission_id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT DISTINCT existing_grant.role_id, target_permission.id
        FROM role_permissions AS existing_grant
        JOIN permissions AS existing_permission
          ON existing_permission.id = existing_grant.permission_id
        CROSS JOIN permissions AS target_permission
        WHERE existing_permission.code = 'inventory.manage'
          AND (
              target_permission.code LIKE 'inventory.%.create'
              OR target_permission.code LIKE 'inventory.%.update'
              OR target_permission.code LIKE 'inventory.%.delete'
          )
        ON CONFLICT (role_id, permission_id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT DISTINCT existing_grant.role_id, target_permission.id
        FROM role_permissions AS existing_grant
        JOIN permissions AS existing_permission
          ON existing_permission.id = existing_grant.permission_id
        CROSS JOIN permissions AS target_permission
        WHERE existing_permission.code = 'inventory.approve'
          AND target_permission.code LIKE 'inventory.%.approve'
        ON CONFLICT (role_id, permission_id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT DISTINCT admin_grant.role_id, inventory_permission.id
        FROM role_permissions AS admin_grant
        JOIN permissions AS admin_permission
          ON admin_permission.id = admin_grant.permission_id
        CROSS JOIN permissions AS inventory_permission
        WHERE admin_permission.code = 'system.identity.manage'
          AND inventory_permission.code LIKE 'inventory.%'
        ON CONFLICT (role_id, permission_id) DO NOTHING
        """
    )


def downgrade() -> None:
    # Keep permission data and grants intact to avoid revoking live RBAC assignments.
    pass
