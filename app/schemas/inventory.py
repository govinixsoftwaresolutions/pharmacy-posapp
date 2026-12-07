from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class InventoryORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class BatchStockMovementRead(InventoryORM):
    id: int
    product_id: int
    batch_id: int | None
    warehouse_id: int
    transaction_type: str
    quantity: Decimal
    actor_user_id: int | None
    previous_quantity: Decimal | None
    new_quantity: Decimal | None
    reference_type: str | None
    reference_id: int | None
    notes: str | None
    occurred_at: datetime


class WarehouseCreate(BaseModel):
    code: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=200)
    address: str | None = None
    contact_person: str | None = Field(default=None, max_length=200)
    mobile_number: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    state: str | None = Field(default=None, max_length=100)
    gstin: str | None = Field(default=None, max_length=20)
    is_default: bool = False
    is_active: bool = True


class WarehouseUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=50)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    address: str | None = None
    contact_person: str | None = Field(default=None, max_length=200)
    mobile_number: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    state: str | None = Field(default=None, max_length=100)
    gstin: str | None = Field(default=None, max_length=20)
    is_default: bool | None = None
    is_active: bool | None = None


class WarehouseRead(InventoryORM):
    id: int
    code: str
    name: str
    address: str | None
    contact_person: str | None
    mobile_number: str | None
    email: str | None
    state: str | None
    gstin: str | None
    is_default: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime


class WarehouseAccessUpdate(BaseModel):
    can_view: bool = True
    can_manage: bool = False


class WarehouseAccessRead(WarehouseAccessUpdate):
    user_id: int
    warehouse_id: int


class RackCreate(BaseModel):
    warehouse_id: int = Field(gt=0)
    code: str = Field(min_length=1, max_length=50)
    name: str | None = Field(default=None, max_length=200)
    is_active: bool = True


class RackUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=50)
    name: str | None = Field(default=None, max_length=200)
    is_active: bool | None = None


class RackRead(InventoryORM):
    id: int
    warehouse_id: int
    code: str
    name: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ShelfCreate(BaseModel):
    warehouse_id: int = Field(gt=0)
    rack_id: int = Field(gt=0)
    code: str = Field(min_length=1, max_length=50)
    name: str | None = Field(default=None, max_length=200)
    is_active: bool = True


class ShelfUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=50)
    name: str | None = Field(default=None, max_length=200)
    is_active: bool | None = None


class ShelfRead(InventoryORM):
    id: int
    warehouse_id: int
    rack_id: int
    code: str
    name: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class StockLocationCreate(BaseModel):
    warehouse_stock_id: int = Field(gt=0)
    shelf_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)


class StockLocationMove(BaseModel):
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    destination_shelf_id: int | None = Field(default=None, gt=0)


class StockLocationRead(BaseModel):
    id: int
    warehouse_id: int
    warehouse_stock_id: int
    product_id: int
    product_name: str
    sku: str
    batch_id: int
    batch_number: str
    shelf_id: int | None
    rack_id: int | None
    quantity: Decimal


class WarehouseStockRead(BaseModel):
    warehouse_stock_id: int
    warehouse_id: int
    warehouse_name: str
    product_id: int
    product_name: str
    sku: str
    batch_id: int
    batch_number: str
    expiry_date: date
    quantity_on_hand: Decimal
    quantity_reserved: Decimal
    available_quantity: Decimal
    unit_cost: Decimal
    stock_value: Decimal


class StockTransferItemCreate(BaseModel):
    warehouse_stock_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)


class StockTransferCreate(BaseModel):
    source_warehouse_id: int = Field(gt=0)
    destination_warehouse_id: int = Field(gt=0)
    transfer_date: date = Field(default_factory=date.today)
    notes: str | None = None
    items: list[StockTransferItemCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def warehouses_must_differ(self):
        if self.source_warehouse_id == self.destination_warehouse_id:
            raise ValueError("Source and destination warehouses must differ.")
        stock_ids = [item.warehouse_stock_id for item in self.items]
        if len(stock_ids) != len(set(stock_ids)):
            raise ValueError("A warehouse stock item may appear only once.")
        return self


class StockTransferReceiptLine(BaseModel):
    transfer_item_id: int = Field(gt=0)
    quantity_received: Decimal = Field(ge=0, max_digits=12, decimal_places=3)
    quantity_damaged: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=3)
    quantity_missing: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=3)
    shelf_id: int | None = Field(default=None, gt=0)


class StockTransferReceiptCreate(BaseModel):
    notes: str | None = None
    items: list[StockTransferReceiptLine] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_transfer_items(self):
        ids = [item.transfer_item_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Each transfer item may appear only once per receipt.")
        for item in self.items:
            if (
                item.quantity_received + item.quantity_damaged + item.quantity_missing
                <= 0
            ):
                raise ValueError("Each receipt line must account for a positive quantity.")
        return self


class StockTransferItemRead(BaseModel):
    id: int
    warehouse_stock_id: int
    product_id: int
    product_name: str
    batch_id: int
    batch_number: str
    expiry_date: date
    quantity_requested: Decimal
    quantity_dispatched: Decimal
    quantity_received: Decimal
    quantity_damaged: Decimal
    quantity_missing: Decimal
    quantity_in_transit: Decimal


class StockTransferRead(BaseModel):
    id: int
    transfer_number: str
    source_warehouse_id: int
    destination_warehouse_id: int
    transfer_date: date
    status: str
    notes: str | None
    created_by: int | None
    approved_by: int | None
    dispatched_at: datetime | None
    received_at: datetime | None
    created_at: datetime
    items: list[StockTransferItemRead]


class StockAuditItemCreate(BaseModel):
    warehouse_stock_id: int = Field(gt=0)
    physical_quantity: Decimal = Field(ge=0, max_digits=12, decimal_places=3)
    stock_location_id: int | None = Field(default=None, gt=0)
    reason: str | None = Field(default=None, max_length=200)
    remarks: str | None = None


class StockAuditCreate(BaseModel):
    warehouse_id: int = Field(gt=0)
    rack_id: int | None = Field(default=None, gt=0)
    shelf_id: int | None = Field(default=None, gt=0)
    audit_date: date = Field(default_factory=date.today)
    reason: str | None = Field(default=None, max_length=200)
    remarks: str | None = None
    items: list[StockAuditItemCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_locations(self):
        keys = [(item.warehouse_stock_id, item.stock_location_id) for item in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("A stock location may appear only once per audit.")
        if self.shelf_id is not None and self.rack_id is None:
            raise ValueError("A rack must be selected when an audit shelf is selected.")
        stock_ids_with_total = {
            item.warehouse_stock_id
            for item in self.items
            if item.stock_location_id is None
        }
        if any(
            item.stock_location_id is not None
            and item.warehouse_stock_id in stock_ids_with_total
            for item in self.items
        ):
            raise ValueError("An audit cannot mix total stock and its individual locations.")
        if (self.rack_id is not None or self.shelf_id is not None) and any(
            item.stock_location_id is None for item in self.items
        ):
            raise ValueError("Rack- or shelf-scoped audits require stock location IDs.")
        return self


class StockAuditItemRead(BaseModel):
    id: int
    warehouse_stock_id: int
    stock_location_id: int | None
    product_id: int
    product_name: str
    batch_id: int
    batch_number: str
    system_quantity: Decimal
    physical_quantity: Decimal
    difference_quantity: Decimal
    reason: str | None
    remarks: str | None


class StockAuditRead(BaseModel):
    id: int
    audit_number: str
    warehouse_id: int
    rack_id: int | None
    shelf_id: int | None
    audit_date: date
    status: str
    reason: str | None
    remarks: str | None
    created_by: int | None
    approved_by: int | None
    approved_at: datetime | None
    created_at: datetime
    items: list[StockAuditItemRead]


class DamagedStockItemCreate(BaseModel):
    warehouse_stock_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    reason: str = Field(min_length=1, max_length=200)
    supplier_id: int | None = Field(default=None, gt=0)
    purchase_id: int | None = Field(default=None, gt=0)
    notes: str | None = None


class DamagedStockCreate(BaseModel):
    warehouse_id: int = Field(gt=0)
    damage_date: date = Field(default_factory=date.today)
    remarks: str | None = None
    items: list[DamagedStockItemCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_stock_items(self):
        ids = [item.warehouse_stock_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("A warehouse stock item may appear only once per damage report.")
        return self


class DamagedStockItemRead(BaseModel):
    id: int
    warehouse_stock_id: int
    product_id: int
    product_name: str
    batch_id: int
    batch_number: str
    quantity: Decimal
    unit_cost: Decimal
    reason: str
    supplier_id: int | None
    purchase_id: int | None
    image_path: str | None
    notes: str | None


class DamagedStockRead(BaseModel):
    id: int
    damage_number: str
    warehouse_id: int
    damage_date: date
    status: str
    remarks: str | None
    created_by: int | None
    approved_by: int | None
    approved_at: datetime | None
    created_at: datetime
    items: list[DamagedStockItemRead]


class StockReturnItemCreate(BaseModel):
    warehouse_stock_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    purchase_item_id: int | None = Field(default=None, gt=0)


class StockReturnCreate(BaseModel):
    supplier_id: int = Field(gt=0)
    warehouse_id: int = Field(gt=0)
    return_date: date = Field(default_factory=date.today)
    reason: str | None = None
    supplier_credit_note: str | None = Field(default=None, max_length=100)
    items: list[StockReturnItemCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_batches(self):
        ids = [item.warehouse_stock_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("A batch may appear only once per stock return.")
        return self


class StockReturnRead(BaseModel):
    id: int
    return_number: str
    supplier_id: int
    warehouse_id: int
    return_date: date
    status: str
    reason: str | None
    supplier_credit_note: str | None
    created_by: int | None
    approved_by: int | None
    dispatched_at: datetime | None
    created_at: datetime
    items: list[dict]


class InventoryAlertSettingRead(InventoryORM):
    id: int
    days_before_expiry: int
    is_active: bool


class InventoryAlertSettingUpdate(BaseModel):
    days_before_expiry: int = Field(gt=0, le=365)
    is_active: bool = True


class InventoryReorderSettingCreate(BaseModel):
    warehouse_id: int = Field(gt=0)
    product_id: int = Field(gt=0)
    maximum_stock: Decimal = Field(ge=0, max_digits=12, decimal_places=3)
    safety_stock: Decimal = Field(ge=0, max_digits=12, decimal_places=3)
    lead_time_days: int = Field(ge=0, le=365)
    preferred_supplier_id: int | None = Field(default=None, gt=0)
    is_active: bool = True


class InventoryReorderSettingUpdate(BaseModel):
    maximum_stock: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    safety_stock: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    preferred_supplier_id: int | None = Field(default=None, gt=0)
    is_active: bool | None = None


class InventoryReorderSettingRead(InventoryORM):
    id: int
    warehouse_id: int
    product_id: int
    maximum_stock: Decimal
    safety_stock: Decimal
    lead_time_days: int
    preferred_supplier_id: int | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ReorderSuggestionStatusUpdate(BaseModel):
    status: str = Field(pattern="^(open|ordered|dismissed)$")


class InventoryForecastRead(BaseModel):
    warehouse_id: int
    product_id: int
    product_name: str
    forecast_date: date
    horizon_days: int
    predicted_quantity: Decimal
    model_version: str
    generated_at: datetime
    metrics: dict | None


class ReorderSuggestionRead(BaseModel):
    id: int
    warehouse_id: int
    product_id: int
    product_name: str
    supplier_id: int | None
    suggested_quantity: Decimal
    average_daily_sales: Decimal
    sellable_stock: Decimal
    pending_purchase_quantity: Decimal
    stock_in_transit: Decimal
    reserved_quantity: Decimal
    suggested_reorder_date: date | None
    estimated_purchase_amount: Decimal
    status: str
    generated_at: datetime
    model_version: str


class InventoryDashboardRead(BaseModel):
    total_warehouses: int
    total_products: int
    total_stock_quantity: Decimal
    total_stock_value: Decimal
    near_expiry_products: int
    expired_products: int
    damaged_stock_value: Decimal
    pending_stock_transfers: int
    pending_stock_audits: int
    low_stock_products: int
    reorder_suggestions: int
    fast_moving_products: int
    slow_moving_products: int
    dead_stock_products: int
