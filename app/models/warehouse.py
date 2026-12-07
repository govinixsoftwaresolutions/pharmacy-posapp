from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Warehouse(Base):
    __tablename__ = "warehouses"
    __table_args__ = (
        UniqueConstraint("code", name="uq_warehouses_code"),
        Index(
            "uq_warehouses_default",
            "is_default",
            unique=True,
            postgresql_where=text("is_default = true"),
            sqlite_where=text("is_default = 1"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    address: Mapped[str | None] = mapped_column(Text)
    contact_person: Mapped[str | None] = mapped_column(String(200))
    mobile_number: Mapped[str | None] = mapped_column(String(32))
    email: Mapped[str | None] = mapped_column(String(254))
    state: Mapped[str | None] = mapped_column(String(100))
    gstin: Mapped[str | None] = mapped_column(String(20))
    is_default: Mapped[bool] = mapped_column(default=False, server_default="false")
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    updated_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    racks: Mapped[list["WarehouseRack"]] = relationship(
        back_populates="warehouse", cascade="all, delete-orphan"
    )
    stocks: Mapped[list["WarehouseStock"]] = relationship(back_populates="warehouse")


class WarehouseRack(Base):
    __tablename__ = "warehouse_racks"
    __table_args__ = (UniqueConstraint("warehouse_id", "code", name="uq_racks_warehouse_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True
    )
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str | None] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    warehouse: Mapped[Warehouse] = relationship(back_populates="racks")
    shelves: Mapped[list["WarehouseShelf"]] = relationship(
        back_populates="rack", cascade="all, delete-orphan"
    )


class WarehouseShelf(Base):
    __tablename__ = "warehouse_shelves"
    __table_args__ = (UniqueConstraint("rack_id", "code", name="uq_shelves_rack_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True
    )
    rack_id: Mapped[int] = mapped_column(
        ForeignKey("warehouse_racks.id", ondelete="RESTRICT"), index=True
    )
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str | None] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    rack: Mapped[WarehouseRack] = relationship(back_populates="shelves")
    locations: Mapped[list["StockLocation"]] = relationship(back_populates="shelf")


class WarehouseStock(Base):
    __tablename__ = "warehouse_stock"
    __table_args__ = (
        UniqueConstraint("warehouse_id", "batch_id", name="uq_warehouse_stock_batch"),
        CheckConstraint("quantity_on_hand >= 0", name="ck_wh_stock_on_hand_nonnegative"),
        CheckConstraint("quantity_reserved >= 0", name="ck_wh_stock_reserved_nonnegative"),
        CheckConstraint(
            "quantity_reserved <= quantity_on_hand", name="ck_wh_stock_reserved_lte_on_hand"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), index=True
    )
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("medicine_batches.id", ondelete="RESTRICT"), index=True
    )
    quantity_on_hand: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    quantity_reserved: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    warehouse: Mapped[Warehouse] = relationship(back_populates="stocks")
    batch: Mapped["MedicineBatch"] = relationship()
    product: Mapped["Product"] = relationship()
    locations: Mapped[list["StockLocation"]] = relationship(
        back_populates="warehouse_stock", cascade="all, delete-orphan"
    )


class StockLocation(Base):
    __tablename__ = "stock_locations"
    __table_args__ = (
        CheckConstraint("quantity >= 0", name="ck_stock_location_quantity_nonnegative"),
        Index(
            "uq_stock_location_shelved",
            "warehouse_stock_id",
            "shelf_id",
            unique=True,
            postgresql_where=text("shelf_id IS NOT NULL"),
            sqlite_where=text("shelf_id IS NOT NULL"),
        ),
        Index(
            "uq_stock_location_unassigned",
            "warehouse_stock_id",
            unique=True,
            postgresql_where=text("shelf_id IS NULL"),
            sqlite_where=text("shelf_id IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    warehouse_stock_id: Mapped[int] = mapped_column(
        ForeignKey("warehouse_stock.id", ondelete="CASCADE"), index=True
    )
    shelf_id: Mapped[int | None] = mapped_column(
        ForeignKey("warehouse_shelves.id", ondelete="RESTRICT"), index=True
    )
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    warehouse_stock: Mapped[WarehouseStock] = relationship(back_populates="locations")
    shelf: Mapped[WarehouseShelf | None] = relationship(back_populates="locations")


class WarehouseUserAccess(Base):
    __tablename__ = "warehouse_user_access"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="CASCADE"), primary_key=True
    )
    can_view: Mapped[bool] = mapped_column(default=True, server_default="true")
    can_manage: Mapped[bool] = mapped_column(default=False, server_default="false")
    granted_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class StockTransfer(Base):
    __tablename__ = "stock_transfers"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'dispatched', 'received', 'rejected', 'cancelled')",
            name="ck_stock_transfer_status",
        ),
        CheckConstraint(
            "source_warehouse_id <> destination_warehouse_id",
            name="ck_stock_transfer_different_warehouses",
        ),
        UniqueConstraint(
            "transfer_number", name="stock_transfers_transfer_number_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    transfer_number: Mapped[str] = mapped_column(String(50), index=True)
    source_warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True
    )
    destination_warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True
    )
    transfer_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    approved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    items: Mapped[list["StockTransferItem"]] = relationship(
        back_populates="transfer", cascade="all, delete-orphan"
    )
    receipts: Mapped[list["StockTransferReceipt"]] = relationship(
        back_populates="transfer", cascade="all, delete-orphan"
    )


class StockTransferItem(Base):
    __tablename__ = "stock_transfer_items"
    __table_args__ = (
        CheckConstraint("quantity_requested > 0", name="ck_transfer_requested_positive"),
        CheckConstraint("quantity_dispatched >= 0", name="ck_transfer_dispatched_nonnegative"),
        CheckConstraint(
            "quantity_dispatched <= quantity_requested",
            name="ck_transfer_dispatched_lte_requested",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    transfer_id: Mapped[int] = mapped_column(
        ForeignKey("stock_transfers.id", ondelete="CASCADE"), index=True
    )
    warehouse_stock_id: Mapped[int] = mapped_column(
        ForeignKey("warehouse_stock.id", ondelete="RESTRICT"), index=True
    )
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("medicine_batches.id", ondelete="RESTRICT"), index=True
    )
    quantity_requested: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    quantity_dispatched: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )

    transfer: Mapped[StockTransfer] = relationship(back_populates="items")
    warehouse_stock: Mapped[WarehouseStock] = relationship()
    batch: Mapped["MedicineBatch"] = relationship()


class StockTransferReceipt(Base):
    __tablename__ = "stock_transfer_receipts"

    id: Mapped[int] = mapped_column(primary_key=True)
    transfer_id: Mapped[int] = mapped_column(
        ForeignKey("stock_transfers.id", ondelete="RESTRICT"), index=True
    )
    received_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    notes: Mapped[str | None] = mapped_column(Text)

    transfer: Mapped[StockTransfer] = relationship(back_populates="receipts")
    items: Mapped[list["StockTransferReceiptItem"]] = relationship(
        back_populates="receipt", cascade="all, delete-orphan"
    )


class StockTransferReceiptItem(Base):
    __tablename__ = "stock_transfer_receipt_items"
    __table_args__ = (
        UniqueConstraint("receipt_id", "transfer_item_id", name="uq_transfer_receipt_item"),
        CheckConstraint("quantity_received >= 0", name="ck_transfer_received_nonnegative"),
        CheckConstraint("quantity_damaged >= 0", name="ck_transfer_damaged_nonnegative"),
        CheckConstraint("quantity_missing >= 0", name="ck_transfer_missing_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    receipt_id: Mapped[int] = mapped_column(
        ForeignKey("stock_transfer_receipts.id", ondelete="CASCADE"), index=True
    )
    transfer_item_id: Mapped[int] = mapped_column(
        ForeignKey("stock_transfer_items.id", ondelete="RESTRICT"), index=True
    )
    quantity_received: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    quantity_damaged: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    quantity_missing: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    shelf_id: Mapped[int | None] = mapped_column(
        ForeignKey("warehouse_shelves.id", ondelete="RESTRICT"), index=True
    )
    damaged_stock_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("damaged_stock_items.id", ondelete="SET NULL"), index=True
    )

    receipt: Mapped[StockTransferReceipt] = relationship(back_populates="items")
    transfer_item: Mapped[StockTransferItem] = relationship()


class StockAudit(Base):
    __tablename__ = "stock_audits"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'submitted', 'approved', 'cancelled')",
            name="ck_stock_audit_status",
        ),
        UniqueConstraint("audit_number", name="stock_audits_audit_number_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    audit_number: Mapped[str] = mapped_column(String(50), index=True)
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True
    )
    rack_id: Mapped[int | None] = mapped_column(
        ForeignKey("warehouse_racks.id", ondelete="RESTRICT"), index=True
    )
    shelf_id: Mapped[int | None] = mapped_column(
        ForeignKey("warehouse_shelves.id", ondelete="RESTRICT"), index=True
    )
    audit_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    reason: Mapped[str | None] = mapped_column(String(200))
    remarks: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    approved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    items: Mapped[list["StockAuditItem"]] = relationship(
        back_populates="audit", cascade="all, delete-orphan"
    )


class StockAuditItem(Base):
    __tablename__ = "stock_audit_items"
    __table_args__ = (
        UniqueConstraint("audit_id", "warehouse_stock_id", "stock_location_id", name="uq_audit_stock_location"),
        CheckConstraint("system_quantity >= 0", name="ck_audit_system_nonnegative"),
        CheckConstraint("physical_quantity >= 0", name="ck_audit_physical_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    audit_id: Mapped[int] = mapped_column(
        ForeignKey("stock_audits.id", ondelete="CASCADE"), index=True
    )
    warehouse_stock_id: Mapped[int] = mapped_column(
        ForeignKey("warehouse_stock.id", ondelete="RESTRICT"), index=True
    )
    stock_location_id: Mapped[int | None] = mapped_column(
        ForeignKey("stock_locations.id", ondelete="RESTRICT"), index=True
    )
    system_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    physical_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    reason: Mapped[str | None] = mapped_column(String(200))
    remarks: Mapped[str | None] = mapped_column(Text)

    audit: Mapped[StockAudit] = relationship(back_populates="items")
    warehouse_stock: Mapped[WarehouseStock] = relationship()
    stock_location: Mapped[StockLocation | None] = relationship()


class DamagedStock(Base):
    __tablename__ = "damaged_stock"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'written_off')",
            name="ck_damaged_stock_status",
        ),
        UniqueConstraint(
            "damage_number", name="damaged_stock_damage_number_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    damage_number: Mapped[str] = mapped_column(String(50), index=True)
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True
    )
    damage_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    remarks: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    approved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    items: Mapped[list["DamagedStockItem"]] = relationship(
        back_populates="damage", cascade="all, delete-orphan"
    )


class DamagedStockItem(Base):
    __tablename__ = "damaged_stock_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_damaged_quantity_positive"),
        CheckConstraint("unit_cost >= 0", name="ck_damaged_cost_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    damaged_stock_id: Mapped[int] = mapped_column(
        ForeignKey("damaged_stock.id", ondelete="CASCADE"), index=True
    )
    warehouse_stock_id: Mapped[int] = mapped_column(
        ForeignKey("warehouse_stock.id", ondelete="RESTRICT"), index=True
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    reason: Mapped[str] = mapped_column(String(200))
    supplier_id: Mapped[int | None] = mapped_column(
        ForeignKey("suppliers.id", ondelete="SET NULL"), index=True
    )
    purchase_id: Mapped[int | None] = mapped_column(
        ForeignKey("purchases.id", ondelete="SET NULL"), index=True
    )
    image_path: Mapped[str | None] = mapped_column(String(500))
    notes: Mapped[str | None] = mapped_column(Text)
    stock_deducted: Mapped[bool] = mapped_column(default=False, server_default="false")

    damage: Mapped[DamagedStock] = relationship(back_populates="items")
    warehouse_stock: Mapped[WarehouseStock] = relationship()


class StockReturn(Base):
    __tablename__ = "stock_returns"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'dispatched', 'completed', 'rejected')",
            name="ck_stock_return_status",
        ),
        UniqueConstraint(
            "return_number", name="stock_returns_return_number_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    return_number: Mapped[str] = mapped_column(String(50), index=True)
    supplier_id: Mapped[int] = mapped_column(
        ForeignKey("suppliers.id", ondelete="RESTRICT"), index=True
    )
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True
    )
    return_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    reason: Mapped[str | None] = mapped_column(Text)
    supplier_credit_note: Mapped[str | None] = mapped_column(String(100))
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    approved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    items: Mapped[list["StockReturnItem"]] = relationship(
        back_populates="stock_return", cascade="all, delete-orphan"
    )


class StockReturnItem(Base):
    __tablename__ = "stock_return_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_stock_return_item_quantity_positive"),
        CheckConstraint("unit_cost >= 0", name="ck_stock_return_item_cost_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    stock_return_id: Mapped[int] = mapped_column(
        ForeignKey("stock_returns.id", ondelete="CASCADE"), index=True
    )
    warehouse_stock_id: Mapped[int] = mapped_column(
        ForeignKey("warehouse_stock.id", ondelete="RESTRICT"), index=True
    )
    purchase_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("purchase_items.id", ondelete="SET NULL"), index=True
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    stock_return: Mapped[StockReturn] = relationship(back_populates="items")
    warehouse_stock: Mapped[WarehouseStock] = relationship()


class InventoryAlertSetting(Base):
    __tablename__ = "inventory_alert_settings"
    __table_args__ = (
        CheckConstraint("days_before_expiry > 0", name="ck_alert_days_positive"),
        UniqueConstraint("days_before_expiry", name="uq_alert_days_before_expiry"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    days_before_expiry: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class InventoryAlertLog(Base):
    __tablename__ = "inventory_alert_logs"
    __table_args__ = (
        UniqueConstraint(
            "warehouse_id",
            "batch_id",
            "days_before_expiry",
            "alert_date",
            name="uq_inventory_alert_daily",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="CASCADE"), index=True
    )
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("medicine_batches.id", ondelete="CASCADE"), index=True
    )
    days_before_expiry: Mapped[int] = mapped_column(Integer)
    alert_date: Mapped[date] = mapped_column(Date, index=True)
    is_read: Mapped[bool] = mapped_column(default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InventoryReorderSetting(Base):
    __tablename__ = "inventory_reorder_settings"
    __table_args__ = (
        UniqueConstraint("warehouse_id", "product_id", name="uq_reorder_setting_product"),
        CheckConstraint("maximum_stock >= 0", name="ck_reorder_maximum_nonnegative"),
        CheckConstraint("safety_stock >= 0", name="ck_reorder_safety_nonnegative"),
        CheckConstraint("lead_time_days >= 0", name="ck_reorder_lead_time_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    maximum_stock: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=0, server_default="0")
    safety_stock: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=0, server_default="0")
    lead_time_days: Mapped[int] = mapped_column(Integer, default=7, server_default="7")
    preferred_supplier_id: Mapped[int | None] = mapped_column(
        ForeignKey("suppliers.id", ondelete="SET NULL"), index=True
    )
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class InventoryForecast(Base):
    __tablename__ = "inventory_forecasts"
    __table_args__ = (
        CheckConstraint("horizon_days > 0", name="ck_forecast_horizon_positive"),
        CheckConstraint("predicted_quantity >= 0", name="ck_forecast_quantity_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    forecast_date: Mapped[date] = mapped_column(Date, index=True)
    horizon_days: Mapped[int] = mapped_column(Integer)
    predicted_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    model_version: Mapped[str] = mapped_column(String(50))
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    metrics: Mapped[dict | None] = mapped_column(JSON)


class ReorderSuggestion(Base):
    __tablename__ = "reorder_suggestions"
    __table_args__ = (
        CheckConstraint("suggested_quantity >= 0", name="ck_suggestion_quantity_nonnegative"),
        CheckConstraint(
            "status IN ('open', 'ordered', 'dismissed')", name="ck_suggestion_status"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    supplier_id: Mapped[int | None] = mapped_column(
        ForeignKey("suppliers.id", ondelete="SET NULL"), index=True
    )
    suggested_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    average_daily_sales: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    sellable_stock: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    pending_purchase_quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    stock_in_transit: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    reserved_quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    suggested_reorder_date: Mapped[date | None] = mapped_column(Date)
    estimated_purchase_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=0, server_default="0"
    )
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    model_version: Mapped[str] = mapped_column(String(50), default="rules-v1")
