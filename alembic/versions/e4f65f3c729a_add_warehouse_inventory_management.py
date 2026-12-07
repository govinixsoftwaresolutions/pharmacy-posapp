"""Add warehouse inventory management

Revision ID: e4f65f3c729a
Revises: 2d2f6d5d0f10, c36f40a1d287
Create Date: 2026-11-12
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e4f65f3c729a"
down_revision: Union[str, Sequence[str], None] = (
    "2d2f6d5d0f10",
    "c36f40a1d287",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


INVENTORY_PERMISSIONS = (
    ("inventory.view", "View warehouse inventory and reports."),
    ("inventory.manage", "Manage warehouses, locations, and inventory workflows."),
    ("inventory.approve", "Approve inventory transfers, audits, damage, and returns."),
    ("inventory.access.manage", "Grant and revoke user access to warehouses."),
)


def _create_index(table: str, column: str) -> None:
    op.create_index(f"ix_{table}_{column}", table, [column])


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("maximum_stock", sa.Numeric(12, 3), server_default="0", nullable=False),
    )
    op.add_column(
        "products",
        sa.Column("safety_stock", sa.Numeric(12, 3), server_default="0", nullable=False),
    )
    op.add_column(
        "suppliers",
        sa.Column("lead_time_days", sa.Integer(), server_default="7", nullable=False),
    )
    op.create_check_constraint(
        "ck_supplier_lead_time_nonnegative", "suppliers", "lead_time_days >= 0"
    )

    op.create_table(
        "warehouses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("address", sa.Text()),
        sa.Column("contact_person", sa.String(200)),
        sa.Column("mobile_number", sa.String(32)),
        sa.Column("email", sa.String(254)),
        sa.Column("state", sa.String(100)),
        sa.Column("gstin", sa.String(20)),
        sa.Column("is_default", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_by", sa.Integer()),
        sa.Column("updated_by", sa.Integer()),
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
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_warehouses_code"),
    )
    _create_index("warehouses", "code")
    _create_index("warehouses", "name")
    _create_index("warehouses", "created_by")
    _create_index("warehouses", "updated_by")

    default_warehouse_id = 1
    op.execute(
        """
        INSERT INTO warehouses (id, code, name, is_default, is_active)
        VALUES (1, 'MAIN', 'Main Warehouse', TRUE, TRUE)
        """
    )
    op.execute(
        """
        SELECT setval(
            pg_get_serial_sequence('warehouses', 'id'),
            (SELECT MAX(id) FROM warehouses)
        )
        """
    )

    op.create_index(
        "uq_warehouses_default",
        "warehouses",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default = true"),
    )

    op.create_table(
        "warehouse_racks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("warehouse_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("name", sa.String(200)),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("warehouse_id", "code", name="uq_racks_warehouse_code"),
    )
    _create_index("warehouse_racks", "warehouse_id")

    op.create_table(
        "warehouse_shelves",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("warehouse_id", sa.Integer(), nullable=False),
        sa.Column("rack_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("name", sa.String(200)),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["rack_id"], ["warehouse_racks.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("rack_id", "code", name="uq_shelves_rack_code"),
    )
    _create_index("warehouse_shelves", "warehouse_id")
    _create_index("warehouse_shelves", "rack_id")

    op.create_table(
        "warehouse_stock",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("warehouse_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("quantity_on_hand", sa.Numeric(12, 3), server_default="0", nullable=False),
        sa.Column("quantity_reserved", sa.Numeric(12, 3), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quantity_on_hand >= 0", name="ck_wh_stock_on_hand_nonnegative"),
        sa.CheckConstraint("quantity_reserved >= 0", name="ck_wh_stock_reserved_nonnegative"),
        sa.CheckConstraint(
            "quantity_reserved <= quantity_on_hand",
            name="ck_wh_stock_reserved_lte_on_hand",
        ),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["batch_id"], ["medicine_batches.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("warehouse_id", "batch_id", name="uq_warehouse_stock_batch"),
    )
    _create_index("warehouse_stock", "warehouse_id")
    _create_index("warehouse_stock", "product_id")
    _create_index("warehouse_stock", "batch_id")

    op.create_table(
        "stock_locations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("warehouse_stock_id", sa.Integer(), nullable=False),
        sa.Column("shelf_id", sa.Integer()),
        sa.Column("quantity", sa.Numeric(12, 3), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quantity >= 0", name="ck_stock_location_quantity_nonnegative"),
        sa.ForeignKeyConstraint(["warehouse_stock_id"], ["warehouse_stock.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["shelf_id"], ["warehouse_shelves.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    _create_index("stock_locations", "warehouse_stock_id")
    _create_index("stock_locations", "shelf_id")
    op.create_index(
        "uq_stock_location_shelved",
        "stock_locations",
        ["warehouse_stock_id", "shelf_id"],
        unique=True,
        postgresql_where=sa.text("shelf_id IS NOT NULL"),
    )
    op.create_index(
        "uq_stock_location_unassigned",
        "stock_locations",
        ["warehouse_stock_id"],
        unique=True,
        postgresql_where=sa.text("shelf_id IS NULL"),
    )

    op.create_table(
        "warehouse_user_access",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("warehouse_id", sa.Integer(), nullable=False),
        sa.Column("can_view", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("can_manage", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("granted_by", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["granted_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("user_id", "warehouse_id"),
    )
    _create_index("warehouse_user_access", "granted_by")

    op.create_table(
        "stock_transfers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("transfer_number", sa.String(50), nullable=False, unique=True),
        sa.Column("source_warehouse_id", sa.Integer(), nullable=False),
        sa.Column("destination_warehouse_id", sa.Integer(), nullable=False),
        sa.Column("transfer_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("notes", sa.Text()),
        sa.Column("created_by", sa.Integer()),
        sa.Column("approved_by", sa.Integer()),
        sa.Column("dispatched_at", sa.DateTime(timezone=True)),
        sa.Column("received_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'dispatched', 'received', 'rejected', 'cancelled')",
            name="ck_stock_transfer_status",
        ),
        sa.CheckConstraint(
            "source_warehouse_id <> destination_warehouse_id",
            name="ck_stock_transfer_different_warehouses",
        ),
        sa.ForeignKeyConstraint(["source_warehouse_id"], ["warehouses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["destination_warehouse_id"], ["warehouses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in (
        "transfer_number",
        "source_warehouse_id",
        "destination_warehouse_id",
        "transfer_date",
        "status",
        "created_by",
        "approved_by",
    ):
        _create_index("stock_transfers", column)

    op.create_table(
        "stock_transfer_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("transfer_id", sa.Integer(), nullable=False),
        sa.Column("warehouse_stock_id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("quantity_requested", sa.Numeric(12, 3), nullable=False),
        sa.Column("quantity_dispatched", sa.Numeric(12, 3), server_default="0", nullable=False),
        sa.CheckConstraint("quantity_requested > 0", name="ck_transfer_requested_positive"),
        sa.CheckConstraint("quantity_dispatched >= 0", name="ck_transfer_dispatched_nonnegative"),
        sa.CheckConstraint("quantity_dispatched <= quantity_requested", name="ck_transfer_dispatched_lte_requested"),
        sa.ForeignKeyConstraint(["transfer_id"], ["stock_transfers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["warehouse_stock_id"], ["warehouse_stock.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["batch_id"], ["medicine_batches.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    _create_index("stock_transfer_items", "transfer_id")
    _create_index("stock_transfer_items", "warehouse_stock_id")
    _create_index("stock_transfer_items", "batch_id")

    op.create_table(
        "stock_transfer_receipts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("transfer_id", sa.Integer(), nullable=False),
        sa.Column("received_by", sa.Integer()),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("notes", sa.Text()),
        sa.ForeignKeyConstraint(["transfer_id"], ["stock_transfers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["received_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    _create_index("stock_transfer_receipts", "transfer_id")
    _create_index("stock_transfer_receipts", "received_by")

    op.create_table(
        "stock_audits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("audit_number", sa.String(50), nullable=False, unique=True),
        sa.Column("warehouse_id", sa.Integer(), nullable=False),
        sa.Column("rack_id", sa.Integer()),
        sa.Column("shelf_id", sa.Integer()),
        sa.Column("audit_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        sa.Column("reason", sa.String(200)),
        sa.Column("remarks", sa.Text()),
        sa.Column("created_by", sa.Integer()),
        sa.Column("approved_by", sa.Integer()),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('draft', 'submitted', 'approved', 'cancelled')", name="ck_stock_audit_status"),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["rack_id"], ["warehouse_racks.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["shelf_id"], ["warehouse_shelves.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in (
        "audit_number",
        "warehouse_id",
        "rack_id",
        "shelf_id",
        "audit_date",
        "status",
        "created_by",
        "approved_by",
    ):
        _create_index("stock_audits", column)

    op.create_table(
        "stock_audit_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("audit_id", sa.Integer(), nullable=False),
        sa.Column("warehouse_stock_id", sa.Integer(), nullable=False),
        sa.Column("stock_location_id", sa.Integer()),
        sa.Column("system_quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("physical_quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("reason", sa.String(200)),
        sa.Column("remarks", sa.Text()),
        sa.CheckConstraint("system_quantity >= 0", name="ck_audit_system_nonnegative"),
        sa.CheckConstraint("physical_quantity >= 0", name="ck_audit_physical_nonnegative"),
        sa.ForeignKeyConstraint(["audit_id"], ["stock_audits.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["warehouse_stock_id"], ["warehouse_stock.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["stock_location_id"], ["stock_locations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("audit_id", "warehouse_stock_id", "stock_location_id", name="uq_audit_stock_location"),
    )
    _create_index("stock_audit_items", "audit_id")
    _create_index("stock_audit_items", "warehouse_stock_id")
    _create_index("stock_audit_items", "stock_location_id")

    op.create_table(
        "damaged_stock",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("damage_number", sa.String(50), nullable=False, unique=True),
        sa.Column("warehouse_id", sa.Integer(), nullable=False),
        sa.Column("damage_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("remarks", sa.Text()),
        sa.Column("created_by", sa.Integer()),
        sa.Column("approved_by", sa.Integer()),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'written_off')",
            name="ck_damaged_stock_status",
        ),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in (
        "damage_number",
        "warehouse_id",
        "damage_date",
        "status",
        "created_by",
        "approved_by",
    ):
        _create_index("damaged_stock", column)

    op.create_table(
        "damaged_stock_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("damaged_stock_id", sa.Integer(), nullable=False),
        sa.Column("warehouse_stock_id", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("unit_cost", sa.Numeric(12, 2), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False),
        sa.Column("supplier_id", sa.Integer()),
        sa.Column("purchase_id", sa.Integer()),
        sa.Column("image_path", sa.String(500)),
        sa.Column("notes", sa.Text()),
        sa.Column("stock_deducted", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_damaged_quantity_positive"),
        sa.CheckConstraint("unit_cost >= 0", name="ck_damaged_cost_nonnegative"),
        sa.ForeignKeyConstraint(["damaged_stock_id"], ["damaged_stock.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["warehouse_stock_id"], ["warehouse_stock.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["supplier_id"], ["suppliers.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["purchase_id"], ["purchases.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ("damaged_stock_id", "warehouse_stock_id", "supplier_id", "purchase_id"):
        _create_index("damaged_stock_items", column)

    op.create_table(
        "stock_transfer_receipt_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("receipt_id", sa.Integer(), nullable=False),
        sa.Column("transfer_item_id", sa.Integer(), nullable=False),
        sa.Column("quantity_received", sa.Numeric(12, 3), nullable=False),
        sa.Column("quantity_damaged", sa.Numeric(12, 3), server_default="0", nullable=False),
        sa.Column("quantity_missing", sa.Numeric(12, 3), server_default="0", nullable=False),
        sa.Column("shelf_id", sa.Integer()),
        sa.Column("damaged_stock_item_id", sa.Integer()),
        sa.CheckConstraint("quantity_received >= 0", name="ck_transfer_received_nonnegative"),
        sa.CheckConstraint("quantity_damaged >= 0", name="ck_transfer_damaged_nonnegative"),
        sa.CheckConstraint("quantity_missing >= 0", name="ck_transfer_missing_nonnegative"),
        sa.ForeignKeyConstraint(["receipt_id"], ["stock_transfer_receipts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["transfer_item_id"], ["stock_transfer_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["shelf_id"], ["warehouse_shelves.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["damaged_stock_item_id"], ["damaged_stock_items.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("receipt_id", "transfer_item_id", name="uq_transfer_receipt_item"),
    )
    _create_index("stock_transfer_receipt_items", "receipt_id")
    _create_index("stock_transfer_receipt_items", "transfer_item_id")
    _create_index("stock_transfer_receipt_items", "shelf_id")
    _create_index("stock_transfer_receipt_items", "damaged_stock_item_id")

    op.create_table(
        "stock_returns",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("return_number", sa.String(50), nullable=False, unique=True),
        sa.Column("supplier_id", sa.Integer(), nullable=False),
        sa.Column("warehouse_id", sa.Integer(), nullable=False),
        sa.Column("return_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("supplier_credit_note", sa.String(100)),
        sa.Column("created_by", sa.Integer()),
        sa.Column("approved_by", sa.Integer()),
        sa.Column("dispatched_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'dispatched', 'completed', 'rejected')",
            name="ck_stock_return_status",
        ),
        sa.ForeignKeyConstraint(["supplier_id"], ["suppliers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in (
        "return_number",
        "supplier_id",
        "warehouse_id",
        "return_date",
        "status",
        "created_by",
        "approved_by",
    ):
        _create_index("stock_returns", column)

    op.create_table(
        "stock_return_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("stock_return_id", sa.Integer(), nullable=False),
        sa.Column("warehouse_stock_id", sa.Integer(), nullable=False),
        sa.Column("purchase_item_id", sa.Integer()),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("unit_cost", sa.Numeric(12, 2), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_stock_return_item_quantity_positive"),
        sa.CheckConstraint("unit_cost >= 0", name="ck_stock_return_item_cost_nonnegative"),
        sa.ForeignKeyConstraint(["stock_return_id"], ["stock_returns.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["warehouse_stock_id"], ["warehouse_stock.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["purchase_item_id"], ["purchase_items.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ("stock_return_id", "warehouse_stock_id", "purchase_item_id"):
        _create_index("stock_return_items", column)

    op.create_table(
        "inventory_alert_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("days_before_expiry", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("days_before_expiry > 0", name="ck_alert_days_positive"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("days_before_expiry", name="uq_alert_days_before_expiry"),
    )
    op.bulk_insert(
        sa.table(
            "inventory_alert_settings",
            sa.column("days_before_expiry", sa.Integer),
            sa.column("is_active", sa.Boolean),
        ),
        [
            {"days_before_expiry": days, "is_active": True}
            for days in (7, 15, 30, 60)
        ],
    )
    op.bulk_insert(
        sa.table(
            "permissions",
            sa.column("code", sa.String),
            sa.column("description", sa.Text),
        ),
        [
            {"code": code, "description": description}
            for code, description in INVENTORY_PERMISSIONS
        ],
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
          AND inventory_permission.code IN (
              'inventory.view', 'inventory.manage', 'inventory.approve',
              'inventory.access.manage'
          )
        """
    )

    op.create_table(
        "inventory_alert_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("warehouse_id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("days_before_expiry", sa.Integer(), nullable=False),
        sa.Column("alert_date", sa.Date(), nullable=False),
        sa.Column("is_read", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["batch_id"], ["medicine_batches.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "warehouse_id", "batch_id", "days_before_expiry", "alert_date",
            name="uq_inventory_alert_daily",
        ),
    )
    _create_index("inventory_alert_logs", "warehouse_id")
    _create_index("inventory_alert_logs", "batch_id")
    _create_index("inventory_alert_logs", "alert_date")

    op.create_table(
        "inventory_reorder_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("warehouse_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("maximum_stock", sa.Numeric(12, 3), server_default="0", nullable=False),
        sa.Column("safety_stock", sa.Numeric(12, 3), server_default="0", nullable=False),
        sa.Column("lead_time_days", sa.Integer(), server_default="7", nullable=False),
        sa.Column("preferred_supplier_id", sa.Integer()),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("maximum_stock >= 0", name="ck_reorder_maximum_nonnegative"),
        sa.CheckConstraint("safety_stock >= 0", name="ck_reorder_safety_nonnegative"),
        sa.CheckConstraint("lead_time_days >= 0", name="ck_reorder_lead_time_nonnegative"),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["preferred_supplier_id"], ["suppliers.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("warehouse_id", "product_id", name="uq_reorder_setting_product"),
    )
    for column in ("warehouse_id", "product_id", "preferred_supplier_id"):
        _create_index("inventory_reorder_settings", column)

    op.create_table(
        "inventory_forecasts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("warehouse_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("forecast_date", sa.Date(), nullable=False),
        sa.Column("horizon_days", sa.Integer(), nullable=False),
        sa.Column("predicted_quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("model_version", sa.String(50), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("metrics", sa.JSON()),
        sa.CheckConstraint("horizon_days > 0", name="ck_forecast_horizon_positive"),
        sa.CheckConstraint("predicted_quantity >= 0", name="ck_forecast_quantity_nonnegative"),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ("warehouse_id", "product_id", "forecast_date", "generated_at"):
        _create_index("inventory_forecasts", column)

    op.create_table(
        "reorder_suggestions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("warehouse_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("supplier_id", sa.Integer()),
        sa.Column("suggested_quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("average_daily_sales", sa.Numeric(12, 3), nullable=False),
        sa.Column("sellable_stock", sa.Numeric(12, 3), nullable=False),
        sa.Column("pending_purchase_quantity", sa.Numeric(12, 3), server_default="0", nullable=False),
        sa.Column("stock_in_transit", sa.Numeric(12, 3), server_default="0", nullable=False),
        sa.Column("reserved_quantity", sa.Numeric(12, 3), server_default="0", nullable=False),
        sa.Column("suggested_reorder_date", sa.Date()),
        sa.Column("estimated_purchase_amount", sa.Numeric(12, 2), server_default="0", nullable=False),
        sa.Column("status", sa.String(20), server_default="open", nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("model_version", sa.String(50), server_default="rules-v1", nullable=False),
        sa.CheckConstraint("suggested_quantity >= 0", name="ck_suggestion_quantity_nonnegative"),
        sa.CheckConstraint("status IN ('open', 'ordered', 'dismissed')", name="ck_suggestion_status"),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["supplier_id"], ["suppliers.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ("warehouse_id", "product_id", "supplier_id", "status", "generated_at"):
        _create_index("reorder_suggestions", column)

    op.add_column("purchases", sa.Column("warehouse_id", sa.Integer(), nullable=True))
    op.add_column("sales", sa.Column("warehouse_id", sa.Integer(), nullable=True))
    op.add_column("stock_transactions", sa.Column("warehouse_id", sa.Integer(), nullable=True))
    op.execute(
        sa.text("UPDATE purchases SET warehouse_id = :warehouse_id").bindparams(
            warehouse_id=default_warehouse_id
        )
    )
    op.execute(
        sa.text("UPDATE sales SET warehouse_id = :warehouse_id").bindparams(
            warehouse_id=default_warehouse_id
        )
    )
    op.execute(
        sa.text("UPDATE stock_transactions SET warehouse_id = :warehouse_id").bindparams(
            warehouse_id=default_warehouse_id
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO warehouse_stock
                (warehouse_id, product_id, batch_id, quantity_on_hand, quantity_reserved)
            SELECT :warehouse_id, product_id, id, quantity_on_hand, 0
            FROM medicine_batches
            """
        ).bindparams(warehouse_id=default_warehouse_id)
    )
    op.execute(
        """
        INSERT INTO stock_locations (warehouse_stock_id, shelf_id, quantity)
        SELECT id, NULL, quantity_on_hand FROM warehouse_stock
        """
    )

    for table in ("purchases", "sales", "stock_transactions"):
        op.alter_column(table, "warehouse_id", nullable=False)
        op.create_foreign_key(
            f"fk_{table}_warehouse_id_warehouses",
            table,
            "warehouses",
            ["warehouse_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        _create_index(table, "warehouse_id")

    op.drop_constraint(
        "ck_stock_transaction_type", "stock_transactions", type_="check"
    )
    op.create_check_constraint(
        "ck_stock_transaction_type",
        "stock_transactions",
        "transaction_type IN ('purchase', 'sale', 'return', 'adjustment', 'opening', "
        "'transfer_out', 'transfer_in', 'damage', 'expired_return', 'audit')",
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM role_permissions
        WHERE permission_id IN (
            SELECT id FROM permissions
            WHERE code IN (
                'inventory.view', 'inventory.manage', 'inventory.approve',
                'inventory.access.manage'
            )
        )
        """
    )
    op.execute(
        """
        DELETE FROM permissions
        WHERE code IN (
            'inventory.view', 'inventory.manage', 'inventory.approve',
            'inventory.access.manage'
        )
        """
    )

    op.drop_constraint(
        "ck_stock_transaction_type", "stock_transactions", type_="check"
    )
    op.create_check_constraint(
        "ck_stock_transaction_type",
        "stock_transactions",
        "transaction_type IN ('purchase', 'sale', 'return', 'adjustment', 'opening')",
    )
    for table in ("purchases", "sales", "stock_transactions"):
        op.drop_index(f"ix_{table}_warehouse_id", table_name=table)
        op.drop_constraint(
            f"fk_{table}_warehouse_id_warehouses", table, type_="foreignkey"
        )
        op.drop_column(table, "warehouse_id")

    for table in (
        "reorder_suggestions",
        "inventory_forecasts",
        "inventory_reorder_settings",
        "inventory_alert_logs",
        "inventory_alert_settings",
        "stock_return_items",
        "stock_returns",
        "stock_transfer_receipt_items",
        "damaged_stock_items",
        "damaged_stock",
        "stock_audit_items",
        "stock_audits",
        "stock_transfer_receipts",
        "stock_transfer_items",
        "stock_transfers",
        "warehouse_user_access",
        "stock_locations",
        "warehouse_stock",
        "warehouse_shelves",
        "warehouse_racks",
    ):
        op.drop_table(table)

    op.drop_index("uq_warehouses_default", table_name="warehouses")
    for column in ("updated_by", "created_by", "name", "code"):
        index_name = f"ix_warehouses_{column}"
        op.drop_index(index_name, table_name="warehouses")
    op.drop_table("warehouses")

    op.drop_constraint("ck_supplier_lead_time_nonnegative", "suppliers", type_="check")
    op.drop_column("suppliers", "lead_time_days")
    op.drop_column("products", "safety_stock")
    op.drop_column("products", "maximum_stock")
