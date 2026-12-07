import csv
import io
import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from PIL import Image, UnidentifiedImageError
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.database import get_db
from app.core.exceptions import integrity_error_http_exception
from app.core.security import get_current_user, require_permission
from app.models import (
    DamagedStock,
    DamagedStockItem,
    InventoryAlertLog,
    InventoryAlertSetting,
    InventoryForecast,
    InventoryReorderSetting,
    MedicineBatch,
    Product,
    Purchase,
    PurchaseItem,
    ReorderSuggestion,
    Sale,
    SaleItem,
    StockAudit,
    StockAuditItem,
    StockLocation,
    StockReturn,
    StockReturnItem,
    StockTransaction,
    StockTransfer,
    StockTransferItem,
    StockTransferReceipt,
    StockTransferReceiptItem,
    Supplier,
    User,
    Warehouse,
    WarehouseRack,
    WarehouseShelf,
    WarehouseStock,
    WarehouseUserAccess,
)
from app.schemas.inventory import (
    BatchStockMovementRead,
    DamagedStockCreate,
    DamagedStockRead,
    InventoryDashboardRead,
    InventoryAlertSettingRead,
    InventoryForecastRead,
    InventoryReorderSettingRead,
    InventoryAlertSettingUpdate,
    InventoryReorderSettingCreate,
    InventoryReorderSettingUpdate,
    RackCreate,
    RackRead,
    RackUpdate,
    ReorderSuggestionStatusUpdate,
    ReorderSuggestionRead,
    ShelfCreate,
    ShelfRead,
    ShelfUpdate,
    StockAuditCreate,
    StockAuditRead,
    StockLocationCreate,
    StockLocationMove,
    StockLocationRead,
    StockReturnCreate,
    StockReturnRead,
    StockTransferCreate,
    StockTransferReceiptCreate,
    StockTransferRead,
    WarehouseAccessUpdate,
    WarehouseAccessRead,
    WarehouseCreate,
    WarehouseRead,
    WarehouseUpdate,
    WarehouseStockRead,
)
from app.services.warehouse_stock import (
    adjust_warehouse_stock,
    get_active_warehouse,
    get_or_create_warehouse_stock,
)

router = APIRouter(prefix="/inventory", tags=["Inventory"])
logger = logging.getLogger(__name__)
ZERO = Decimal("0")
MEDIA_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


def _not_found(resource: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"{resource} not found.")


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        raise integrity_error_http_exception(exc, db) from exc


def _warehouse_access(
    db: Session, warehouse_id: int
) -> Warehouse:
    return get_active_warehouse(db, warehouse_id)


def _warehouse_dict(warehouse: Warehouse) -> dict:
    return {
        "id": warehouse.id,
        "code": warehouse.code,
        "name": warehouse.name,
        "address": warehouse.address,
        "contact_person": warehouse.contact_person,
        "mobile_number": warehouse.mobile_number,
        "email": warehouse.email,
        "state": warehouse.state,
        "gstin": warehouse.gstin,
        "is_default": warehouse.is_default,
        "is_active": warehouse.is_active,
        "created_at": warehouse.created_at,
        "updated_at": warehouse.updated_at,
    }


def _transfer_dict(db: Session, transfer: StockTransfer) -> dict:
    items = list(
        db.scalars(
            select(StockTransferItem)
            .options(selectinload(StockTransferItem.batch), selectinload(StockTransferItem.warehouse_stock).selectinload(WarehouseStock.product))
            .where(StockTransferItem.transfer_id == transfer.id)
            .order_by(StockTransferItem.id)
        ).all()
    )
    receipt_rows = db.execute(
        select(
            StockTransferReceiptItem.transfer_item_id,
            func.coalesce(func.sum(StockTransferReceiptItem.quantity_received), 0),
            func.coalesce(func.sum(StockTransferReceiptItem.quantity_damaged), 0),
            func.coalesce(func.sum(StockTransferReceiptItem.quantity_missing), 0),
        )
        .join(StockTransferReceipt)
        .where(StockTransferReceipt.transfer_id == transfer.id)
        .group_by(StockTransferReceiptItem.transfer_item_id)
    ).all()
    totals = {row[0]: (Decimal(row[1]), Decimal(row[2]), Decimal(row[3])) for row in receipt_rows}
    return {
        "id": transfer.id,
        "transfer_number": transfer.transfer_number,
        "source_warehouse_id": transfer.source_warehouse_id,
        "destination_warehouse_id": transfer.destination_warehouse_id,
        "transfer_date": transfer.transfer_date,
        "status": transfer.status,
        "notes": transfer.notes,
        "created_by": transfer.created_by,
        "approved_by": transfer.approved_by,
        "dispatched_at": transfer.dispatched_at,
        "received_at": transfer.received_at,
        "created_at": transfer.created_at,
        "items": [
            {
                "id": item.id,
                "warehouse_stock_id": item.warehouse_stock_id,
                "product_id": item.batch.product_id,
                "product_name": item.warehouse_stock.product.name,
                "batch_id": item.batch_id,
                "batch_number": item.batch.batch_number,
                "expiry_date": item.batch.expiry_date,
                "quantity_requested": item.quantity_requested,
                "quantity_dispatched": item.quantity_dispatched,
                "quantity_received": totals.get(item.id, (ZERO, ZERO, ZERO))[0],
                "quantity_damaged": totals.get(item.id, (ZERO, ZERO, ZERO))[1],
                "quantity_missing": totals.get(item.id, (ZERO, ZERO, ZERO))[2],
                "quantity_in_transit": max(
                    item.quantity_dispatched
                    - sum(totals.get(item.id, (ZERO, ZERO, ZERO))),
                    ZERO,
                ),
            }
            for item in items
        ],
    }


def _audit_dict(db: Session, audit: StockAudit) -> dict:
    items = list(
        db.scalars(
            select(StockAuditItem)
            .options(
                selectinload(StockAuditItem.warehouse_stock).selectinload(WarehouseStock.product)
            )
            .where(StockAuditItem.audit_id == audit.id)
            .order_by(StockAuditItem.id)
        ).all()
    )
    return {
        "id": audit.id,
        "audit_number": audit.audit_number,
        "warehouse_id": audit.warehouse_id,
        "rack_id": audit.rack_id,
        "shelf_id": audit.shelf_id,
        "audit_date": audit.audit_date,
        "status": audit.status,
        "reason": audit.reason,
        "remarks": audit.remarks,
        "created_by": audit.created_by,
        "approved_by": audit.approved_by,
        "approved_at": audit.approved_at,
        "created_at": audit.created_at,
        "items": [
            {
                "id": item.id,
                "warehouse_stock_id": item.warehouse_stock_id,
                "stock_location_id": item.stock_location_id,
                "product_id": item.warehouse_stock.product_id,
                "product_name": item.warehouse_stock.product.name,
                "batch_id": item.warehouse_stock.batch_id,
                "batch_number": item.warehouse_stock.batch.batch_number,
                "system_quantity": item.system_quantity,
                "physical_quantity": item.physical_quantity,
                "difference_quantity": item.physical_quantity - item.system_quantity,
                "reason": item.reason,
                "remarks": item.remarks,
            }
            for item in items
        ],
    }


def _damage_dict(damage: DamagedStock) -> dict:
    return {
        "id": damage.id,
        "damage_number": damage.damage_number,
        "warehouse_id": damage.warehouse_id,
        "damage_date": damage.damage_date,
        "status": damage.status,
        "remarks": damage.remarks,
        "created_by": damage.created_by,
        "approved_by": damage.approved_by,
        "approved_at": damage.approved_at,
        "created_at": damage.created_at,
        "items": [
            {
                "id": item.id,
                "warehouse_stock_id": item.warehouse_stock_id,
                "product_id": item.warehouse_stock.product_id,
                "product_name": item.warehouse_stock.product.name,
                "batch_id": item.warehouse_stock.batch_id,
                "batch_number": item.warehouse_stock.batch.batch_number,
                "quantity": item.quantity,
                "unit_cost": item.unit_cost,
                "reason": item.reason,
                "supplier_id": item.supplier_id,
                "purchase_id": item.purchase_id,
                "image_path": item.image_path,
                "notes": item.notes,
            }
            for item in damage.items
        ],
    }


def _return_dict(record: StockReturn) -> dict:
    return {
        "id": record.id,
        "return_number": record.return_number,
        "supplier_id": record.supplier_id,
        "warehouse_id": record.warehouse_id,
        "return_date": record.return_date,
        "status": record.status,
        "reason": record.reason,
        "supplier_credit_note": record.supplier_credit_note,
        "created_by": record.created_by,
        "approved_by": record.approved_by,
        "dispatched_at": record.dispatched_at,
        "created_at": record.created_at,
        "items": [
            {
                "id": item.id,
                "warehouse_stock_id": item.warehouse_stock_id,
                "product_id": item.warehouse_stock.product_id,
                "product_name": item.warehouse_stock.product.name,
                "batch_id": item.warehouse_stock.batch_id,
                "batch_number": item.warehouse_stock.batch.batch_number,
                "quantity": item.quantity,
                "unit_cost": item.unit_cost,
                "purchase_item_id": item.purchase_item_id,
            }
            for item in record.items
        ],
    }


@router.get(
    "/batches/{batch_id}/movements",
    response_model=list[BatchStockMovementRead],
    dependencies=[Depends(require_permission("inventory.stock.view"))],
)
def list_batch_stock_movements(
    batch_id: int,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    if db.get(MedicineBatch, batch_id) is None:
        raise HTTPException(status_code=404, detail=f"Batch {batch_id} not found.")
    return db.scalars(
        select(StockTransaction)
        .where(StockTransaction.batch_id == batch_id)
        .order_by(StockTransaction.occurred_at.desc(), StockTransaction.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()


@router.get(
    "/warehouses",
    response_model=list[WarehouseRead],
    dependencies=[Depends(get_current_user)],
)
def list_warehouses(
    db: Session = Depends(get_db),
    include_inactive: bool = False,
):
    query = select(Warehouse).order_by(Warehouse.id)
    if not include_inactive:
        query = query.where(Warehouse.is_active.is_(True))
    return [_warehouse_dict(warehouse) for warehouse in db.scalars(query).all()]


@router.post(
    "/warehouses",
    response_model=WarehouseRead,
    status_code=201,
    dependencies=[Depends(get_current_user)],
)
def create_warehouse(
    payload: WarehouseCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if payload.is_default and not payload.is_active:
        raise HTTPException(status_code=422, detail="A default warehouse must be active.")
    if payload.is_default:
        db.query(Warehouse).filter(Warehouse.is_default.is_(True)).update(
            {Warehouse.is_default: False}, synchronize_session=False
        )
    warehouse = Warehouse(**payload.model_dump(), created_by=user.id, updated_by=user.id)
    db.add(warehouse)
    _commit(db)
    db.refresh(warehouse)
    return _warehouse_dict(warehouse)


@router.patch(
    "/warehouses/{warehouse_id}",
    response_model=WarehouseRead,
    dependencies=[Depends(get_current_user)],
)
def update_warehouse(
    warehouse_id: int,
    payload: WarehouseUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    warehouse = db.get(Warehouse, warehouse_id)
    if warehouse is None:
        raise _not_found("Warehouse")
    values = payload.model_dump(exclude_unset=True)
    if values.get("is_default") and values.get("is_active", warehouse.is_active) is False:
        raise HTTPException(status_code=422, detail="A default warehouse must be active.")
    if values.get("is_default"):
        db.query(Warehouse).filter(
            Warehouse.is_default.is_(True), Warehouse.id != warehouse.id
        ).update({Warehouse.is_default: False}, synchronize_session=False)
    if values.get("is_default") is False and warehouse.is_default:
        raise HTTPException(
            status_code=409,
            detail="Select another default warehouse before clearing the current default.",
        )
    if values.get("is_active") is False and warehouse.is_active:
        has_stock = db.scalar(
            select(WarehouseStock.id)
            .where(
                WarehouseStock.warehouse_id == warehouse.id,
                (WarehouseStock.quantity_on_hand > 0)
                | (WarehouseStock.quantity_reserved > 0),
            )
            .limit(1)
        )
        has_transfer = db.scalar(
            select(StockTransfer.id)
            .where(
                (
                    (StockTransfer.source_warehouse_id == warehouse.id)
                    | (StockTransfer.destination_warehouse_id == warehouse.id)
                ),
                StockTransfer.status.in_(("pending", "approved", "dispatched")),
            )
            .limit(1)
        )
        if has_stock is not None or has_transfer is not None:
            raise HTTPException(
                status_code=409,
                detail="A warehouse with stock or active transfers cannot be deactivated.",
            )
    for field, value in values.items():
        setattr(warehouse, field, value)
    if not warehouse.is_active and warehouse.is_default:
        raise HTTPException(status_code=409, detail="The default warehouse cannot be deactivated.")
    warehouse.updated_by = user.id
    _commit(db)
    db.refresh(warehouse)
    return _warehouse_dict(warehouse)


@router.get(
    "/warehouses/{warehouse_id}",
    response_model=WarehouseRead,
    dependencies=[Depends(get_current_user)],
)
def get_warehouse(
    warehouse_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    warehouse = _warehouse_access(db, warehouse_id)
    return _warehouse_dict(warehouse)


@router.put(
    "/warehouses/{warehouse_id}/access/{user_id}",
    response_model=dict,
    dependencies=[Depends(get_current_user)],
)
def set_warehouse_access(
    warehouse_id: int,
    user_id: int,
    payload: WarehouseAccessUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    if db.get(User, user_id) is None:
        raise _not_found("User")
    access = db.get(WarehouseUserAccess, (user_id, warehouse_id))
    if access is None:
        access = WarehouseUserAccess(
            user_id=user_id,
            warehouse_id=warehouse_id,
            granted_by=actor.id,
        )
        db.add(access)
    access.can_view = payload.can_view
    access.can_manage = payload.can_manage
    _commit(db)
    return {
        "user_id": access.user_id,
        "warehouse_id": access.warehouse_id,
        "can_view": access.can_view,
        "can_manage": access.can_manage,
    }


@router.delete(
    "/warehouses/{warehouse_id}/access/{user_id}",
    status_code=204,
    dependencies=[Depends(get_current_user)],
)
def remove_warehouse_access(
    warehouse_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    access = db.get(WarehouseUserAccess, (user_id, warehouse_id))
    if access is None:
        raise _not_found("Warehouse access")
    db.delete(access)
    _commit(db)


@router.get(
    "/warehouses/{warehouse_id}/access",
    response_model=list[WarehouseAccessRead],
    dependencies=[Depends(get_current_user)],
)
def list_warehouse_access(
    warehouse_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    return list(
        db.scalars(
            select(WarehouseUserAccess)
            .where(WarehouseUserAccess.warehouse_id == warehouse_id)
            .order_by(WarehouseUserAccess.user_id)
        ).all()
    )


@router.post(
    "/racks",
    response_model=RackRead,
    status_code=201,
    dependencies=[Depends(get_current_user)],
)
def create_rack(
    payload: RackCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, payload.warehouse_id)
    rack = WarehouseRack(**payload.model_dump())
    db.add(rack)
    _commit(db)
    db.refresh(rack)
    return rack


@router.get(
    "/racks",
    response_model=list[RackRead],
    dependencies=[Depends(get_current_user)],
)
def list_racks(
    warehouse_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    return list(
        db.scalars(
            select(WarehouseRack)
            .where(WarehouseRack.warehouse_id == warehouse_id)
            .order_by(WarehouseRack.code)
        ).all()
    )


@router.patch(
    "/racks/{rack_id}",
    response_model=RackRead,
    dependencies=[Depends(get_current_user)],
)
def update_rack(
    rack_id: int,
    payload: RackUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rack = db.get(WarehouseRack, rack_id)
    if rack is None:
        raise _not_found("Rack")
    _warehouse_access(db, rack.warehouse_id)
    if payload.is_active is False and rack.is_active:
        occupied = db.scalar(
            select(StockLocation.id)
            .join(WarehouseShelf, WarehouseShelf.id == StockLocation.shelf_id)
            .where(WarehouseShelf.rack_id == rack.id, StockLocation.quantity > 0)
            .limit(1)
        )
        if occupied is not None:
            raise HTTPException(status_code=409, detail="Move all rack stock before deactivating it.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(rack, key, value)
    _commit(db)
    return rack


@router.post(
    "/shelves",
    response_model=ShelfRead,
    status_code=201,
    dependencies=[Depends(get_current_user)],
)
def create_shelf(
    payload: ShelfCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, payload.warehouse_id)
    rack = db.get(WarehouseRack, payload.rack_id)
    if rack is None or rack.warehouse_id != payload.warehouse_id or not rack.is_active:
        raise HTTPException(status_code=422, detail="Active rack must belong to the warehouse.")
    shelf = WarehouseShelf(**payload.model_dump())
    db.add(shelf)
    _commit(db)
    db.refresh(shelf)
    return shelf


@router.get(
    "/shelves",
    response_model=list[ShelfRead],
    dependencies=[Depends(get_current_user)],
)
def list_shelves(
    warehouse_id: int,
    rack_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    query = select(WarehouseShelf).where(WarehouseShelf.warehouse_id == warehouse_id)
    if rack_id is not None:
        query = query.where(WarehouseShelf.rack_id == rack_id)
    return list(db.scalars(query.order_by(WarehouseShelf.code)).all())


@router.patch(
    "/shelves/{shelf_id}",
    response_model=ShelfRead,
    dependencies=[Depends(get_current_user)],
)
def update_shelf(
    shelf_id: int,
    payload: ShelfUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    shelf = db.get(WarehouseShelf, shelf_id)
    if shelf is None:
        raise _not_found("Shelf")
    _warehouse_access(db, shelf.warehouse_id)
    if payload.is_active is False and shelf.is_active:
        occupied = db.scalar(
            select(StockLocation.id)
            .where(
                StockLocation.shelf_id == shelf.id,
                StockLocation.quantity > 0,
            )
            .limit(1)
        )
        if occupied is not None:
            raise HTTPException(status_code=409, detail="Move all shelf stock before deactivating it.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(shelf, key, value)
    _commit(db)
    return shelf


@router.get(
    "/stock",
    response_model=list[WarehouseStockRead],
    dependencies=[Depends(get_current_user)],
)
def list_warehouse_stock(
    warehouse_id: int,
    product_id: int | None = None,
    search: str | None = Query(default=None, max_length=100),
    include_expired: bool = False,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    query = (
        select(WarehouseStock, Warehouse, Product, MedicineBatch)
        .join(Warehouse)
        .join(Product)
        .join(MedicineBatch, MedicineBatch.id == WarehouseStock.batch_id)
        .where(WarehouseStock.warehouse_id == warehouse_id)
    )
    if product_id is not None:
        query = query.where(WarehouseStock.product_id == product_id)
    if not include_expired:
        query = query.where(MedicineBatch.expiry_date >= date.today())
    if search:
        query = query.where(
            Product.name.ilike(f"%{search}%")
            | Product.sku.ilike(f"%{search}%")
            | MedicineBatch.batch_number.ilike(f"%{search}%")
        )
    rows = db.execute(
        query.order_by(Product.name, MedicineBatch.expiry_date, MedicineBatch.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return [
        {
            "warehouse_stock_id": stock.id,
            "warehouse_id": warehouse.id,
            "warehouse_name": warehouse.name,
            "product_id": product.id,
            "product_name": product.name,
            "sku": product.sku,
            "batch_id": batch.id,
            "batch_number": batch.batch_number,
            "expiry_date": batch.expiry_date,
            "quantity_on_hand": stock.quantity_on_hand,
            "quantity_reserved": stock.quantity_reserved,
            "available_quantity": stock.quantity_on_hand - stock.quantity_reserved,
            "unit_cost": batch.purchase_price,
            "stock_value": batch.purchase_price * stock.quantity_on_hand,
        }
        for stock, warehouse, product, batch in rows
    ]


@router.get(
    "/stock/locations",
    response_model=list[StockLocationRead],
    dependencies=[Depends(get_current_user)],
)
def list_stock_locations(
    warehouse_id: int,
    warehouse_stock_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    query = (
        select(StockLocation, WarehouseStock, Product, MedicineBatch)
        .join(WarehouseStock, WarehouseStock.id == StockLocation.warehouse_stock_id)
        .join(Product, Product.id == WarehouseStock.product_id)
        .join(MedicineBatch, MedicineBatch.id == WarehouseStock.batch_id)
        .where(WarehouseStock.warehouse_id == warehouse_id)
    )
    if warehouse_stock_id is not None:
        query = query.where(WarehouseStock.id == warehouse_stock_id)
    return [
        {
            "id": location.id,
            "warehouse_id": warehouse_id,
            "warehouse_stock_id": stock.id,
            "product_id": product.id,
            "product_name": product.name,
            "sku": product.sku,
            "batch_id": batch.id,
            "batch_number": batch.batch_number,
            "shelf_id": location.shelf_id,
            "rack_id": location.shelf.rack_id if location.shelf else None,
            "quantity": location.quantity,
        }
        for location, stock, product, batch in db.execute(
            query.order_by(Product.name, MedicineBatch.expiry_date, StockLocation.id)
        ).all()
    ]


@router.post(
    "/stock/locations",
    status_code=201,
    dependencies=[Depends(get_current_user)],
)
def assign_stock_location(
    payload: StockLocationCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stock = db.get(WarehouseStock, payload.warehouse_stock_id)
    if stock is None:
        raise _not_found("Warehouse stock")
    _warehouse_access(db, stock.warehouse_id)
    shelf = db.get(WarehouseShelf, payload.shelf_id)
    if shelf is None or not shelf.is_active or shelf.warehouse_id != stock.warehouse_id:
        raise HTTPException(status_code=422, detail="Active shelf must belong to the warehouse.")
    unassigned = db.scalar(
        select(StockLocation)
        .where(
            StockLocation.warehouse_stock_id == stock.id,
            StockLocation.shelf_id.is_(None),
        )
        .with_for_update()
    )
    if unassigned is None or unassigned.quantity < payload.quantity:
        raise HTTPException(status_code=409, detail="Insufficient unassigned stock to locate.")
    assigned = db.scalar(
        select(StockLocation)
        .where(
            StockLocation.warehouse_stock_id == stock.id,
            StockLocation.shelf_id == shelf.id,
        )
        .with_for_update()
    )
    if assigned is None:
        assigned = StockLocation(warehouse_stock_id=stock.id, shelf_id=shelf.id, quantity=ZERO)
        db.add(assigned)
    unassigned.quantity -= payload.quantity
    assigned.quantity += payload.quantity
    _commit(db)
    return {"id": assigned.id, "warehouse_stock_id": stock.id, "shelf_id": shelf.id, "quantity": assigned.quantity}


@router.post(
    "/stock/locations/{location_id}/move",
    dependencies=[Depends(get_current_user)],
)
def move_stock_location(
    location_id: int,
    payload: StockLocationMove,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    source = db.scalar(
        select(StockLocation)
        .where(StockLocation.id == location_id)
        .with_for_update()
    )
    if source is None:
        raise _not_found("Stock location")
    stock = db.scalar(
        select(WarehouseStock)
        .where(WarehouseStock.id == source.warehouse_stock_id)
        .with_for_update()
    )
    _warehouse_access(db, stock.warehouse_id)
    if source.quantity < payload.quantity:
        raise HTTPException(status_code=409, detail="Move quantity exceeds source location stock.")
    destination = None
    if payload.destination_shelf_id is not None:
        shelf = db.get(WarehouseShelf, payload.destination_shelf_id)
        if shelf is None or not shelf.is_active or shelf.warehouse_id != stock.warehouse_id:
            raise HTTPException(status_code=422, detail="Destination shelf must belong to this warehouse.")
        destination = db.scalar(
            select(StockLocation)
            .where(
                StockLocation.warehouse_stock_id == stock.id,
                StockLocation.shelf_id == shelf.id,
            )
            .with_for_update()
        )
    else:
        destination = db.scalar(
            select(StockLocation)
            .where(
                StockLocation.warehouse_stock_id == stock.id,
                StockLocation.shelf_id.is_(None),
            )
            .with_for_update()
        )
    if destination is None:
        destination = StockLocation(
            warehouse_stock_id=stock.id,
            shelf_id=payload.destination_shelf_id,
            quantity=ZERO,
        )
        db.add(destination)
        db.flush()
    if destination.id == source.id:
        raise HTTPException(status_code=422, detail="Source and destination locations must differ.")
    source.quantity -= payload.quantity
    destination.quantity += payload.quantity
    _commit(db)
    return {
        "source_location_id": source.id,
        "destination_location_id": destination.id,
        "warehouse_stock_id": stock.id,
        "quantity_moved": payload.quantity,
    }


@router.post(
    "/transfers",
    response_model=StockTransferRead,
    status_code=201,
    dependencies=[Depends(get_current_user)],
)
def create_transfer(
    payload: StockTransferCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, payload.source_warehouse_id)
    _warehouse_access(db, payload.destination_warehouse_id)
    transfer = StockTransfer(
        transfer_number=f"TR-{uuid4().hex[:12].upper()}",
        source_warehouse_id=payload.source_warehouse_id,
        destination_warehouse_id=payload.destination_warehouse_id,
        transfer_date=payload.transfer_date,
        notes=payload.notes,
        created_by=user.id,
        status="pending",
        items=[],
    )
    for requested in payload.items:
        stock = db.scalar(
            select(WarehouseStock)
            .where(WarehouseStock.id == requested.warehouse_stock_id)
            .with_for_update()
        )
        if stock is None or stock.warehouse_id != payload.source_warehouse_id:
            raise HTTPException(status_code=422, detail="Transfer stock must belong to the source warehouse.")
        if requested.quantity > stock.quantity_on_hand - stock.quantity_reserved:
            raise HTTPException(status_code=409, detail="Transfer quantity exceeds available stock.")
        transfer.items.append(
            StockTransferItem(
                warehouse_stock_id=stock.id,
                batch_id=stock.batch_id,
                quantity_requested=requested.quantity,
            )
        )
    db.add(transfer)
    _commit(db)
    return _transfer_dict(db, transfer)


@router.get(
    "/transfers",
    response_model=list[StockTransferRead],
    dependencies=[Depends(get_current_user)],
)
def list_transfers(
    warehouse_id: int | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user is None and warehouse_id is None:
        raise HTTPException(
            status_code=422,
            detail="warehouse_id is required in public development mode.",
        )
    query = select(StockTransfer).order_by(StockTransfer.created_at.desc())
    if warehouse_id is not None:
        _warehouse_access(db, warehouse_id)
        query = query.where(
            (StockTransfer.source_warehouse_id == warehouse_id)
            | (StockTransfer.destination_warehouse_id == warehouse_id)
        )
    return [
        _transfer_dict(db, transfer)
        for transfer in db.scalars(query.offset(offset).limit(limit)).all()
    ]


@router.post(
    "/transfers/{transfer_id}/reject",
    response_model=StockTransferRead,
    dependencies=[Depends(get_current_user)],
)
def reject_transfer(
    transfer_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    transfer = db.get(StockTransfer, transfer_id)
    if transfer is None:
        raise _not_found("Stock transfer")
    _warehouse_access(db, transfer.source_warehouse_id)
    if transfer.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending transfers can be rejected.")
    transfer.status = "rejected"
    transfer.approved_by = user.id
    _commit(db)
    return _transfer_dict(db, transfer)


@router.post(
    "/transfers/{transfer_id}/cancel",
    response_model=StockTransferRead,
    dependencies=[Depends(get_current_user)],
)
def cancel_transfer(
    transfer_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    transfer = db.get(StockTransfer, transfer_id)
    if transfer is None:
        raise _not_found("Stock transfer")
    _warehouse_access(db, transfer.source_warehouse_id)
    if transfer.status not in {"pending", "approved"}:
        raise HTTPException(status_code=409, detail="Only pending or approved transfers can be cancelled.")
    if transfer.status == "approved":
        for item in transfer.items:
            stock = db.scalar(
                select(WarehouseStock)
                .where(WarehouseStock.id == item.warehouse_stock_id)
                .with_for_update()
            )
            stock.quantity_reserved -= item.quantity_requested
    transfer.status = "cancelled"
    _commit(db)
    return _transfer_dict(db, transfer)


@router.post(
    "/transfers/{transfer_id}/approve",
    response_model=StockTransferRead,
    dependencies=[Depends(get_current_user)],
)
def approve_transfer(
    transfer_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    transfer = db.get(StockTransfer, transfer_id)
    if transfer is None:
        raise _not_found("Stock transfer")
    _warehouse_access(db, transfer.source_warehouse_id)
    if transfer.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending transfers can be approved.")
    for item in transfer.items:
        stock = db.scalar(select(WarehouseStock).where(WarehouseStock.id == item.warehouse_stock_id).with_for_update())
        if stock is None or stock.quantity_on_hand - stock.quantity_reserved < item.quantity_requested:
            raise HTTPException(status_code=409, detail="Transfer stock is no longer available.")
        stock.quantity_reserved += item.quantity_requested
    transfer.status = "approved"
    transfer.approved_by = user.id
    _commit(db)
    return _transfer_dict(db, transfer)


@router.post(
    "/transfers/{transfer_id}/dispatch",
    response_model=StockTransferRead,
    dependencies=[Depends(get_current_user)],
)
def dispatch_transfer(
    transfer_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    transfer = db.get(StockTransfer, transfer_id)
    if transfer is None:
        raise _not_found("Stock transfer")
    _warehouse_access(db, transfer.source_warehouse_id)
    if transfer.status != "approved":
        raise HTTPException(status_code=409, detail="Only approved transfers can be dispatched.")
    for item in transfer.items:
        stock = db.scalar(select(WarehouseStock).where(WarehouseStock.id == item.warehouse_stock_id).with_for_update())
        stock.quantity_reserved -= item.quantity_requested
        previous_quantity = item.batch.quantity_on_hand
        adjust_warehouse_stock(
            db,
            warehouse_id=transfer.source_warehouse_id,
            batch=item.batch,
            quantity_delta=-item.quantity_requested,
        )
        item.quantity_dispatched = item.quantity_requested
        db.add(
            StockTransaction(
                product_id=stock.product_id,
                batch_id=stock.batch_id,
                warehouse_id=transfer.source_warehouse_id,
                transaction_type="transfer_out",
                quantity=-item.quantity_requested,
                previous_quantity=previous_quantity,
                new_quantity=item.batch.quantity_on_hand,
                reference_type="transfer",
                reference_id=transfer.id,
            )
        )
    transfer.status = "dispatched"
    transfer.dispatched_at = datetime.now(timezone.utc)
    _commit(db)
    return _transfer_dict(db, transfer)


@router.post(
    "/transfers/{transfer_id}/receipts",
    response_model=StockTransferRead,
    status_code=201,
    dependencies=[Depends(get_current_user)],
)
def receive_transfer(
    transfer_id: int,
    payload: StockTransferReceiptCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    transfer = db.get(StockTransfer, transfer_id)
    if transfer is None:
        raise _not_found("Stock transfer")
    _warehouse_access(db, transfer.destination_warehouse_id)
    if transfer.status != "dispatched":
        raise HTTPException(status_code=409, detail="Only dispatched transfers can be received.")
    receipt = StockTransferReceipt(
        transfer_id=transfer.id, received_by=user.id, notes=payload.notes
    )
    for line in payload.items:
        item = db.scalar(
            select(StockTransferItem)
            .where(
                StockTransferItem.id == line.transfer_item_id,
                StockTransferItem.transfer_id == transfer.id,
            )
            .with_for_update()
        )
        if item is None:
            raise HTTPException(status_code=422, detail="Receipt item does not belong to this transfer.")
        received, damaged, missing = db.execute(
            select(
                func.coalesce(func.sum(StockTransferReceiptItem.quantity_received), 0),
                func.coalesce(func.sum(StockTransferReceiptItem.quantity_damaged), 0),
                func.coalesce(func.sum(StockTransferReceiptItem.quantity_missing), 0),
            ).where(StockTransferReceiptItem.transfer_item_id == item.id)
        ).one()
        remaining = item.quantity_dispatched - Decimal(received) - Decimal(damaged) - Decimal(missing)
        accounted = line.quantity_received + line.quantity_damaged + line.quantity_missing
        if accounted > remaining:
            raise HTTPException(status_code=409, detail="Receipt quantity exceeds the remaining dispatched quantity.")
        if line.shelf_id is not None:
            shelf = db.get(WarehouseShelf, line.shelf_id)
            if shelf is None or not shelf.is_active or shelf.warehouse_id != transfer.destination_warehouse_id:
                raise HTTPException(status_code=422, detail="Receipt shelf must belong to the destination warehouse.")
        receipt_item = StockTransferReceiptItem(
            transfer_item_id=item.id,
            quantity_received=line.quantity_received,
            quantity_damaged=line.quantity_damaged,
            quantity_missing=line.quantity_missing,
            shelf_id=line.shelf_id,
        )
        receipt.items.append(receipt_item)
        destination_stock = get_or_create_warehouse_stock(
            db,
            warehouse_id=transfer.destination_warehouse_id,
            product_id=item.batch.product_id,
            batch_id=item.batch_id,
        )
        if line.quantity_received:
            previous_quantity = item.batch.quantity_on_hand
            adjust_warehouse_stock(
                db,
                warehouse_id=transfer.destination_warehouse_id,
                batch=item.batch,
                quantity_delta=line.quantity_received,
                shelf_id=line.shelf_id,
            )
            db.add(
                StockTransaction(
                    product_id=item.batch.product_id,
                    batch_id=item.batch_id,
                    warehouse_id=transfer.destination_warehouse_id,
                    transaction_type="transfer_in",
                    quantity=line.quantity_received,
                    previous_quantity=previous_quantity,
                    new_quantity=item.batch.quantity_on_hand,
                    reference_type="transfer",
                    reference_id=transfer.id,
                )
            )
        if line.quantity_damaged:
            damage = DamagedStock(
                damage_number=f"DM-{uuid4().hex[:12].upper()}",
                warehouse_id=transfer.destination_warehouse_id,
                damage_date=date.today(),
                status="written_off",
                remarks=f"Damaged during transfer {transfer.transfer_number}",
                created_by=user.id,
                approved_by=user.id,
                approved_at=datetime.now(timezone.utc),
            )
            damage_item = DamagedStockItem(
                warehouse_stock_id=destination_stock.id,
                quantity=line.quantity_damaged,
                unit_cost=item.batch.purchase_price,
                reason="Transfer damage",
                stock_deducted=True,
            )
            damage.items.append(damage_item)
            db.add(damage)
            db.flush()
            receipt_item.damaged_stock_item_id = damage_item.id
    db.add(receipt)
    _commit(db)
    receipt_totals = db.execute(
        select(
            StockTransferReceiptItem.transfer_item_id,
            func.coalesce(func.sum(StockTransferReceiptItem.quantity_received), 0)
            + func.coalesce(func.sum(StockTransferReceiptItem.quantity_damaged), 0)
            + func.coalesce(func.sum(StockTransferReceiptItem.quantity_missing), 0),
        )
        .join(StockTransferReceipt)
        .where(StockTransferReceipt.transfer_id == transfer.id)
        .group_by(StockTransferReceiptItem.transfer_item_id)
    ).all()
    if all(
        Decimal(dict(receipt_totals).get(item.id, ZERO)) >= item.quantity_dispatched
        for item in transfer.items
    ):
        transfer.status = "received"
        transfer.received_at = datetime.now(timezone.utc)
        _commit(db)
    return _transfer_dict(db, transfer)


@router.post(
    "/audits",
    response_model=StockAuditRead,
    status_code=201,
    dependencies=[Depends(get_current_user)],
)
def create_audit(
    payload: StockAuditCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, payload.warehouse_id)
    rack = None
    if payload.rack_id is not None:
        rack = db.scalar(
            select(WarehouseRack).where(
                WarehouseRack.id == payload.rack_id,
                WarehouseRack.warehouse_id == payload.warehouse_id,
                WarehouseRack.is_active.is_(True),
            )
        )
        if rack is None:
            raise HTTPException(
                status_code=422,
                detail="Audit rack must be active and belong to the selected warehouse.",
            )
    if payload.shelf_id is not None:
        if rack is None:
            raise HTTPException(
                status_code=422,
                detail="A rack must be selected when an audit shelf is selected.",
            )
        shelf = db.scalar(
            select(WarehouseShelf).where(
                WarehouseShelf.id == payload.shelf_id,
                WarehouseShelf.warehouse_id == payload.warehouse_id,
                WarehouseShelf.rack_id == rack.id,
                WarehouseShelf.is_active.is_(True),
            )
        )
        if shelf is None:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Audit shelf must be active and belong to the selected "
                    "rack and warehouse."
                ),
            )
    audit = StockAudit(
        audit_number=f"AU-{uuid4().hex[:12].upper()}",
        warehouse_id=payload.warehouse_id,
        rack_id=payload.rack_id,
        shelf_id=payload.shelf_id,
        audit_date=payload.audit_date,
        reason=payload.reason,
        remarks=payload.remarks,
        created_by=user.id,
        status="draft",
    )
    for line in payload.items:
        stock = db.scalar(
            select(WarehouseStock)
            .where(WarehouseStock.id == line.warehouse_stock_id)
            .with_for_update()
        )
        if stock is None or stock.warehouse_id != payload.warehouse_id:
            raise HTTPException(status_code=422, detail="Audit stock must belong to the selected warehouse.")
        location = None
        if line.stock_location_id is not None:
            location = db.scalar(
                select(StockLocation)
                .where(StockLocation.id == line.stock_location_id)
                .with_for_update()
            )
            if location is None or location.warehouse_stock_id != stock.id:
                raise HTTPException(status_code=422, detail="Audit location must belong to the selected stock.")
            if payload.shelf_id is not None and location.shelf_id != payload.shelf_id:
                raise HTTPException(status_code=422, detail="Audit location is outside the selected shelf.")
            if payload.rack_id is not None:
                location_shelf = db.get(WarehouseShelf, location.shelf_id) if location.shelf_id else None
                if location_shelf is None or location_shelf.rack_id != payload.rack_id:
                    raise HTTPException(status_code=422, detail="Audit location is outside the selected rack.")
            system_quantity = location.quantity
        else:
            system_quantity = stock.quantity_on_hand
        audit.items.append(
            StockAuditItem(
                warehouse_stock_id=stock.id,
                stock_location_id=location.id if location else None,
                system_quantity=system_quantity,
                physical_quantity=line.physical_quantity,
                reason=line.reason,
                remarks=line.remarks,
            )
        )
    db.add(audit)
    _commit(db)
    return _audit_dict(db, audit)


@router.post(
    "/audits/{audit_id}/submit",
    response_model=StockAuditRead,
    dependencies=[Depends(get_current_user)],
)
def submit_audit(
    audit_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    audit = db.get(StockAudit, audit_id)
    if audit is None:
        raise _not_found("Stock audit")
    _warehouse_access(db, audit.warehouse_id)
    if audit.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft audits can be submitted.")
    audit.status = "submitted"
    _commit(db)
    return _audit_dict(db, audit)


@router.post(
    "/audits/{audit_id}/approve",
    response_model=StockAuditRead,
    dependencies=[Depends(get_current_user)],
)
def approve_audit(
    audit_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    audit = db.get(StockAudit, audit_id)
    if audit is None:
        raise _not_found("Stock audit")
    _warehouse_access(db, audit.warehouse_id)
    if audit.status != "submitted":
        raise HTTPException(status_code=409, detail="Only submitted audits can be approved.")
    for item in audit.items:
        stock = db.scalar(
            select(WarehouseStock).where(WarehouseStock.id == item.warehouse_stock_id).with_for_update()
        )
        if stock is None:
            raise HTTPException(status_code=409, detail="Audited warehouse stock no longer exists.")
        if item.stock_location_id is None:
            current = stock.quantity_on_hand
            shelf_id = None
        else:
            location = db.scalar(
                select(StockLocation)
                .where(StockLocation.id == item.stock_location_id)
                .with_for_update()
            )
            if location is None:
                raise HTTPException(status_code=409, detail="Audited stock location no longer exists.")
            current = location.quantity
            shelf_id = location.shelf_id
        if current != item.system_quantity:
            raise HTTPException(
                status_code=409,
                detail=f"Stock changed after audit snapshot for warehouse stock {stock.id}.",
            )
        difference = item.physical_quantity - current
        if difference:
            previous_quantity = stock.batch.quantity_on_hand
            adjust_warehouse_stock(
                db,
                warehouse_id=audit.warehouse_id,
                batch=stock.batch,
                quantity_delta=difference,
                shelf_id=shelf_id,
            )
            db.add(
                StockTransaction(
                    product_id=stock.product_id,
                    batch_id=stock.batch_id,
                    warehouse_id=audit.warehouse_id,
                    transaction_type="audit",
                    quantity=difference,
                    previous_quantity=previous_quantity,
                    new_quantity=stock.batch.quantity_on_hand,
                    reference_type="audit",
                    reference_id=audit.id,
                    notes=item.reason or audit.reason,
                )
            )
    audit.status = "approved"
    audit.approved_by = user.id
    audit.approved_at = datetime.now(timezone.utc)
    _commit(db)
    return _audit_dict(db, audit)


@router.get(
    "/audits",
    response_model=list[StockAuditRead],
    dependencies=[Depends(get_current_user)],
)
def list_audits(
    warehouse_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    query = select(StockAudit).where(StockAudit.warehouse_id == warehouse_id)
    if status_filter is not None:
        if status_filter not in {"draft", "submitted", "approved", "cancelled"}:
            raise HTTPException(status_code=422, detail="Invalid audit status.")
        query = query.where(StockAudit.status == status_filter)
    return [
        _audit_dict(db, audit)
        for audit in db.scalars(query.order_by(StockAudit.created_at.desc())).all()
    ]


@router.post(
    "/audits/{audit_id}/cancel",
    response_model=StockAuditRead,
    dependencies=[Depends(get_current_user)],
)
def cancel_audit(
    audit_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    audit = db.get(StockAudit, audit_id)
    if audit is None:
        raise _not_found("Stock audit")
    _warehouse_access(db, audit.warehouse_id)
    if audit.status not in {"draft", "submitted"}:
        raise HTTPException(status_code=409, detail="Only draft or submitted audits can be cancelled.")
    audit.status = "cancelled"
    _commit(db)
    return _audit_dict(db, audit)


@router.get(
    "/audits/{audit_id}",
    response_model=StockAuditRead,
    dependencies=[Depends(get_current_user)],
)
def get_audit(
    audit_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    audit = db.get(StockAudit, audit_id)
    if audit is None:
        raise _not_found("Stock audit")
    _warehouse_access(db, audit.warehouse_id)
    return _audit_dict(db, audit)


@router.post(
    "/damaged-stock",
    status_code=201,
    response_model=DamagedStockRead,
    dependencies=[Depends(get_current_user)],
)
def create_damaged_stock(
    payload: DamagedStockCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, payload.warehouse_id)
    damage = DamagedStock(
        damage_number=f"DM-{uuid4().hex[:12].upper()}",
        warehouse_id=payload.warehouse_id,
        damage_date=payload.damage_date,
        remarks=payload.remarks,
        created_by=user.id,
        status="pending",
    )
    for line in payload.items:
        stock = db.scalar(
            select(WarehouseStock)
            .where(
                WarehouseStock.id == line.warehouse_stock_id,
                WarehouseStock.warehouse_id == payload.warehouse_id,
            )
            .with_for_update()
        )
        if stock is None:
            raise HTTPException(status_code=422, detail="Damaged stock must belong to the selected warehouse.")
        batch = db.get(MedicineBatch, stock.batch_id)
        if batch is None or batch.product_id != stock.product_id:
            raise HTTPException(status_code=409, detail="Warehouse stock product does not match its batch.")
        available_quantity = stock.quantity_on_hand - stock.quantity_reserved
        if available_quantity < line.quantity:
            logger.warning(
                "Damaged stock request exceeds available stock "
                "(warehouse_stock_id=%s warehouse_id=%s product_id=%s batch_id=%s "
                "quantity_on_hand=%s quantity_reserved=%s available_quantity=%s "
                "requested_quantity=%s)",
                stock.id,
                stock.warehouse_id,
                stock.product_id,
                stock.batch_id,
                stock.quantity_on_hand,
                stock.quantity_reserved,
                available_quantity,
                line.quantity,
            )
            raise HTTPException(status_code=409, detail="Damaged quantity exceeds available stock.")
        if line.supplier_id is not None:
            supplier = db.get(Supplier, line.supplier_id)
            if supplier is None or not supplier.is_active:
                raise HTTPException(status_code=422, detail="Active damage-report supplier not found.")
        if line.purchase_id is not None:
            purchase = db.get(Purchase, line.purchase_id)
            if (
                purchase is None
                or purchase.status != "received"
                or (line.supplier_id is not None and purchase.supplier_id != line.supplier_id)
            ):
                raise HTTPException(status_code=422, detail="Purchase does not match the damage-report supplier.")
        damage.items.append(
            DamagedStockItem(
                warehouse_stock_id=stock.id,
                quantity=line.quantity,
                unit_cost=batch.purchase_price,
                reason=line.reason,
                supplier_id=line.supplier_id,
                purchase_id=line.purchase_id,
                notes=line.notes,
            )
        )
    db.add(damage)
    _commit(db)
    return _damage_dict(damage)


@router.get(
    "/damaged-stock",
    response_model=list[DamagedStockRead],
    dependencies=[Depends(get_current_user)],
)
def list_damaged_stock(
    warehouse_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    query = select(DamagedStock).where(DamagedStock.warehouse_id == warehouse_id)
    if status_filter is not None:
        if status_filter not in {"pending", "approved", "rejected", "written_off"}:
            raise HTTPException(status_code=422, detail="Invalid damaged stock status.")
        query = query.where(DamagedStock.status == status_filter)
    return [
        _damage_dict(damage)
        for damage in db.scalars(query.order_by(DamagedStock.created_at.desc())).all()
    ]


@router.post(
    "/damaged-stock/{damage_id}/approve",
    response_model=DamagedStockRead,
    dependencies=[Depends(get_current_user)],
)
def approve_damaged_stock(
    damage_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    damage = db.scalar(
        select(DamagedStock)
        .where(DamagedStock.id == damage_id)
        .with_for_update()
    )
    if damage is None:
        raise _not_found("Damaged stock record")
    _warehouse_access(db, damage.warehouse_id)
    if damage.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending damage records can be approved.")
    for item in damage.items:
        if item.stock_deducted:
            continue
        stock = db.scalar(
            select(WarehouseStock)
            .where(
                WarehouseStock.id == item.warehouse_stock_id,
                WarehouseStock.warehouse_id == damage.warehouse_id,
            )
            .with_for_update()
        )
        if stock is None:
            raise HTTPException(status_code=409, detail="Damaged quantity is no longer available.")
        batch = db.get(MedicineBatch, stock.batch_id)
        if batch is None or batch.product_id != stock.product_id:
            raise HTTPException(status_code=409, detail="Warehouse stock product does not match its batch.")
        if stock.quantity_on_hand - stock.quantity_reserved < item.quantity:
            raise HTTPException(status_code=409, detail="Damaged quantity is no longer available.")
        previous_quantity = batch.quantity_on_hand
        adjust_warehouse_stock(
            db,
            warehouse_id=damage.warehouse_id,
            batch=batch,
            quantity_delta=-item.quantity,
        )
        item.stock_deducted = True
        db.add(
            StockTransaction(
                product_id=stock.product_id,
                batch_id=stock.batch_id,
                warehouse_id=damage.warehouse_id,
                transaction_type="damage",
                quantity=-item.quantity,
                previous_quantity=previous_quantity,
                new_quantity=batch.quantity_on_hand,
                reference_type="damage",
                reference_id=damage.id,
                notes=item.reason,
            )
        )
    damage.status = "written_off"
    damage.approved_by = user.id
    damage.approved_at = datetime.now(timezone.utc)
    _commit(db)
    return _damage_dict(damage)


@router.post(
    "/damaged-stock/{damage_id}/reject",
    response_model=DamagedStockRead,
    dependencies=[Depends(get_current_user)],
)
def reject_damaged_stock(
    damage_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    damage = db.scalar(
        select(DamagedStock)
        .where(DamagedStock.id == damage_id)
        .with_for_update()
    )
    if damage is None:
        raise _not_found("Damaged stock record")
    _warehouse_access(db, damage.warehouse_id)
    if damage.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending damage records can be rejected.")
    damage.status = "rejected"
    damage.approved_by = user.id
    damage.approved_at = datetime.now(timezone.utc)
    _commit(db)
    return _damage_dict(damage)


@router.post(
    "/damaged-stock/items/{item_id}/image",
    dependencies=[Depends(get_current_user)],
)
async def upload_damage_image(
    item_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    item = db.get(DamagedStockItem, item_id)
    if item is None:
        raise _not_found("Damaged stock item")
    damage = db.get(DamagedStock, item.damaged_stock_id)
    _warehouse_access(db, damage.warehouse_id)
    suffix = MEDIA_TYPES.get(file.content_type or "")
    if suffix is None:
        raise HTTPException(status_code=415, detail="Image must be JPEG, PNG, or WebP.")
    content = await file.read(5 * 1024 * 1024 + 1)
    if not content or len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Image must be between 1 byte and 5 MB.")
    try:
        image = Image.open(io.BytesIO(content))
        image.verify()
        image = Image.open(io.BytesIO(content))
        if image.width > 10000 or image.height > 10000 or image.width * image.height > 40_000_000:
            raise HTTPException(status_code=413, detail="Image dimensions are too large.")
        image.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(status_code=422, detail="Invalid damaged stock image.") from exc
    expected_format = {".jpg": "JPEG", ".png": "PNG", ".webp": "WEBP"}[suffix]
    if image.format != expected_format:
        raise HTTPException(status_code=415, detail="Image content does not match its MIME type.")
    directory = Path(settings.media_directory) / "inventory" / "damages"
    directory.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid4().hex}{suffix}"
    target = directory / filename
    target.write_bytes(content)
    item.image_path = str(target.relative_to(Path(settings.media_directory))).replace("\\", "/")
    try:
        _commit(db)
    except HTTPException:
        target.unlink(missing_ok=True)
        raise
    return {"item_id": item.id, "image_path": item.image_path}


@router.get(
    "/damaged-stock/items/{item_id}/image",
    dependencies=[Depends(get_current_user)],
)
def get_damage_image(
    item_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    item = db.get(DamagedStockItem, item_id)
    if item is None or item.image_path is None:
        raise _not_found("Damage image")
    damage = db.get(DamagedStock, item.damaged_stock_id)
    _warehouse_access(db, damage.warehouse_id)
    media_root = Path(settings.media_directory).resolve()
    image_path = (media_root / item.image_path).resolve()
    if not image_path.is_relative_to(media_root) or not image_path.is_file():
        raise _not_found("Damage image")
    return FileResponse(image_path, media_type=next(
        (mime for mime, extension in MEDIA_TYPES.items() if image_path.suffix.lower() == extension),
        "application/octet-stream",
    ))


@router.post(
    "/supplier-returns",
    status_code=201,
    response_model=StockReturnRead,
    dependencies=[Depends(get_current_user)],
)
def create_supplier_return(
    payload: StockReturnCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, payload.warehouse_id)
    supplier = db.get(Supplier, payload.supplier_id)
    if supplier is None or not supplier.is_active:
        raise HTTPException(status_code=422, detail="Active supplier not found.")
    stock_return = StockReturn(
        return_number=f"SR-{uuid4().hex[:12].upper()}",
        supplier_id=payload.supplier_id,
        warehouse_id=payload.warehouse_id,
        return_date=payload.return_date,
        reason=payload.reason,
        supplier_credit_note=payload.supplier_credit_note,
        created_by=user.id,
        status="pending",
    )
    for line in payload.items:
        stock = db.scalar(
            select(WarehouseStock).where(WarehouseStock.id == line.warehouse_stock_id).with_for_update()
        )
        if stock is None or stock.warehouse_id != payload.warehouse_id:
            raise HTTPException(status_code=422, detail="Return stock must belong to the selected warehouse.")
        if stock.batch.expiry_date > payload.return_date:
            raise HTTPException(status_code=422, detail="Supplier returns are limited to batches expired by the return date.")
        if stock.quantity_on_hand - stock.quantity_reserved < line.quantity:
            raise HTTPException(status_code=409, detail="Return quantity exceeds available stock.")
        purchase_item = None
        if line.purchase_item_id is not None:
            purchase_item = db.get(PurchaseItem, line.purchase_item_id)
            if (
                purchase_item is None
                or purchase_item.product_id != stock.product_id
                or purchase_item.batch_id != stock.batch_id
                or purchase_item.purchase.supplier_id != payload.supplier_id
            ):
                raise HTTPException(status_code=422, detail="Purchase item does not match supplier and batch.")
        stock_return.items.append(
            StockReturnItem(
                warehouse_stock_id=stock.id,
                purchase_item_id=purchase_item.id if purchase_item else None,
                quantity=line.quantity,
                unit_cost=stock.batch.purchase_price,
            )
        )
    db.add(stock_return)
    _commit(db)
    return _return_dict(stock_return)


@router.get(
    "/supplier-returns",
    response_model=list[StockReturnRead],
    dependencies=[Depends(get_current_user)],
)
def list_supplier_returns(
    warehouse_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    query = select(StockReturn).where(StockReturn.warehouse_id == warehouse_id)
    if status_filter is not None:
        if status_filter not in {"pending", "approved", "dispatched", "completed", "rejected"}:
            raise HTTPException(status_code=422, detail="Invalid supplier return status.")
        query = query.where(StockReturn.status == status_filter)
    return [
        _return_dict(record)
        for record in db.scalars(query.order_by(StockReturn.created_at.desc())).all()
    ]


@router.post(
    "/supplier-returns/{return_id}/approve",
    response_model=StockReturnRead,
    dependencies=[Depends(get_current_user)],
)
def approve_supplier_return(
    return_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    record = db.get(StockReturn, return_id)
    if record is None:
        raise _not_found("Supplier return")
    _warehouse_access(db, record.warehouse_id)
    if record.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending supplier returns can be approved.")
    record.status = "approved"
    record.approved_by = user.id
    _commit(db)
    return _return_dict(record)


@router.post(
    "/supplier-returns/{return_id}/reject",
    response_model=StockReturnRead,
    dependencies=[Depends(get_current_user)],
)
def reject_supplier_return(
    return_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    record = db.get(StockReturn, return_id)
    if record is None:
        raise _not_found("Supplier return")
    _warehouse_access(db, record.warehouse_id)
    if record.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending returns can be rejected.")
    record.status = "rejected"
    record.approved_by = user.id
    _commit(db)
    return _return_dict(record)


@router.post(
    "/supplier-returns/{return_id}/dispatch",
    response_model=StockReturnRead,
    dependencies=[Depends(get_current_user)],
)
def dispatch_supplier_return(
    return_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    record = db.get(StockReturn, return_id)
    if record is None:
        raise _not_found("Supplier return")
    _warehouse_access(db, record.warehouse_id)
    if record.status != "approved":
        raise HTTPException(status_code=409, detail="Only approved returns can be dispatched.")
    for item in record.items:
        stock = db.scalar(select(WarehouseStock).where(WarehouseStock.id == item.warehouse_stock_id).with_for_update())
        if stock is None or stock.quantity_on_hand - stock.quantity_reserved < item.quantity:
            raise HTTPException(status_code=409, detail="Return quantity is no longer available.")
        previous_quantity = stock.batch.quantity_on_hand
        adjust_warehouse_stock(
            db,
            warehouse_id=record.warehouse_id,
            batch=stock.batch,
            quantity_delta=-item.quantity,
        )
        db.add(
            StockTransaction(
                product_id=stock.product_id,
                batch_id=stock.batch_id,
                warehouse_id=record.warehouse_id,
                transaction_type="expired_return",
                quantity=-item.quantity,
                previous_quantity=previous_quantity,
                new_quantity=stock.batch.quantity_on_hand,
                reference_type="supplier_return",
                reference_id=record.id,
            )
        )
    record.status = "dispatched"
    record.dispatched_at = datetime.now(timezone.utc)
    _commit(db)
    return _return_dict(record)


@router.post(
    "/supplier-returns/{return_id}/complete",
    response_model=StockReturnRead,
    dependencies=[Depends(get_current_user)],
)
def complete_supplier_return(
    return_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    record = db.get(StockReturn, return_id)
    if record is None:
        raise _not_found("Supplier return")
    _warehouse_access(db, record.warehouse_id)
    if record.status != "dispatched":
        raise HTTPException(status_code=409, detail="Only dispatched returns can be completed.")
    record.status = "completed"
    _commit(db)
    return _return_dict(record)


@router.get(
    "/expiry-alert-settings",
    response_model=list[InventoryAlertSettingRead],
    dependencies=[Depends(get_current_user)],
)
def list_expiry_alert_settings(db: Session = Depends(get_db)):
    return list(
        db.scalars(select(InventoryAlertSetting).order_by(InventoryAlertSetting.days_before_expiry)).all()
    )


@router.put(
    "/expiry-alert-settings",
    response_model=InventoryAlertSettingRead,
    dependencies=[Depends(get_current_user)],
)
def upsert_expiry_alert_setting(
    payload: InventoryAlertSettingUpdate,
    db: Session = Depends(get_db),
):
    setting = db.scalar(
        select(InventoryAlertSetting).where(
            InventoryAlertSetting.days_before_expiry == payload.days_before_expiry
        )
    )
    if setting is None:
        setting = InventoryAlertSetting(**payload.model_dump())
        db.add(setting)
    else:
        setting.is_active = payload.is_active
    _commit(db)
    return setting


@router.post(
    "/expiry-alerts/refresh",
    dependencies=[Depends(get_current_user)],
)
def refresh_expiry_alerts(
    warehouse_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    warehouses = (
        [get_active_warehouse(db, warehouse_id)]
        if warehouse_id is not None
        else list(db.scalars(select(Warehouse).where(Warehouse.is_active.is_(True))).all())
    )
    settings_rows = db.scalars(
        select(InventoryAlertSetting).where(InventoryAlertSetting.is_active.is_(True))
    ).all()
    created = 0
    for warehouse in warehouses:
        _warehouse_access(db, warehouse.id)
        for alert_setting in settings_rows:
            end_date = date.today() + timedelta(days=alert_setting.days_before_expiry)
            stocks = db.execute(
                select(WarehouseStock, MedicineBatch)
                .join(MedicineBatch, MedicineBatch.id == WarehouseStock.batch_id)
                .where(
                    WarehouseStock.warehouse_id == warehouse.id,
                    WarehouseStock.quantity_on_hand > 0,
                    MedicineBatch.expiry_date >= date.today(),
                    MedicineBatch.expiry_date <= end_date,
                )
            ).all()
            for stock, batch in stocks:
                exists = db.scalar(
                    select(InventoryAlertLog.id).where(
                        InventoryAlertLog.warehouse_id == warehouse.id,
                        InventoryAlertLog.batch_id == batch.id,
                        InventoryAlertLog.days_before_expiry == alert_setting.days_before_expiry,
                        InventoryAlertLog.alert_date == date.today(),
                    )
                )
                if exists is None:
                    db.add(
                        InventoryAlertLog(
                            warehouse_id=warehouse.id,
                            batch_id=batch.id,
                            days_before_expiry=alert_setting.days_before_expiry,
                            alert_date=date.today(),
                        )
                    )
                    created += 1
    _commit(db)
    return {"created_alerts": created}


@router.get(
    "/expiry-alerts",
    dependencies=[Depends(get_current_user)],
)
def list_expiry_alerts(
    warehouse_id: int | None = None,
    unread_only: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user is None and warehouse_id is None:
        raise HTTPException(
            status_code=422,
            detail="warehouse_id is required in public development mode.",
        )
    query = select(InventoryAlertLog, Warehouse, MedicineBatch, Product).join(
        Warehouse, Warehouse.id == InventoryAlertLog.warehouse_id
    ).join(MedicineBatch, MedicineBatch.id == InventoryAlertLog.batch_id).join(
        Product, Product.id == MedicineBatch.product_id
    )
    if warehouse_id is not None:
        _warehouse_access(db, warehouse_id)
        query = query.where(InventoryAlertLog.warehouse_id == warehouse_id)
    if unread_only:
        query = query.where(InventoryAlertLog.is_read.is_(False))
    return [
        {
            "id": log.id,
            "warehouse_id": warehouse.id,
            "warehouse_name": warehouse.name,
            "batch_id": batch.id,
            "batch_number": batch.batch_number,
            "product_id": product.id,
            "product_name": product.name,
            "expiry_date": batch.expiry_date,
            "days_before_expiry": log.days_before_expiry,
            "alert_date": log.alert_date,
            "is_read": log.is_read,
            "created_at": log.created_at,
        }
        for log, warehouse, batch, product in db.execute(query.order_by(InventoryAlertLog.alert_date.desc())).all()
    ]


@router.post(
    "/expiry-alerts/{alert_id}/read",
    dependencies=[Depends(get_current_user)],
)
def mark_expiry_alert_read(
    alert_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    alert = db.get(InventoryAlertLog, alert_id)
    if alert is None:
        raise _not_found("Expiry alert")
    _warehouse_access(db, alert.warehouse_id)
    alert.is_read = True
    _commit(db)
    return {"id": alert.id, "is_read": alert.is_read}


@router.post(
    "/reorder-settings",
    response_model=InventoryReorderSettingRead,
    status_code=201,
    dependencies=[Depends(get_current_user)],
)
def create_reorder_setting(
    payload: InventoryReorderSettingCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, payload.warehouse_id)
    if db.get(Product, payload.product_id) is None:
        raise _not_found("Product")
    if payload.preferred_supplier_id is not None and db.get(Supplier, payload.preferred_supplier_id) is None:
        raise _not_found("Supplier")
    setting = InventoryReorderSetting(**payload.model_dump())
    db.add(setting)
    _commit(db)
    db.refresh(setting)
    return setting


@router.get(
    "/reorder-settings",
    response_model=list[InventoryReorderSettingRead],
    dependencies=[Depends(get_current_user)],
)
def list_reorder_settings(
    warehouse_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    return list(
        db.scalars(
            select(InventoryReorderSetting)
            .where(InventoryReorderSetting.warehouse_id == warehouse_id)
            .order_by(InventoryReorderSetting.product_id)
        ).all()
    )


@router.patch(
    "/reorder-settings/{setting_id}",
    response_model=InventoryReorderSettingRead,
    dependencies=[Depends(get_current_user)],
)
def update_reorder_setting(
    setting_id: int,
    payload: InventoryReorderSettingUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    setting = db.get(InventoryReorderSetting, setting_id)
    if setting is None:
        raise _not_found("Reorder setting")
    _warehouse_access(db, setting.warehouse_id)
    if payload.preferred_supplier_id is not None and db.get(Supplier, payload.preferred_supplier_id) is None:
        raise _not_found("Supplier")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(setting, key, value)
    _commit(db)
    return setting


@router.post(
    "/reorder-suggestions/generate",
    dependencies=[Depends(get_current_user)],
)
def generate_reorder_suggestions(
    warehouse_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    today = date.today()
    start = today - timedelta(days=30)
    settings_rows = db.scalars(
        select(InventoryReorderSetting).where(
            InventoryReorderSetting.warehouse_id == warehouse_id,
            InventoryReorderSetting.is_active.is_(True),
        )
    ).all()
    existing = db.scalars(
        select(ReorderSuggestion).where(
            ReorderSuggestion.warehouse_id == warehouse_id,
            ReorderSuggestion.status == "open",
        )
    ).all()
    for suggestion in existing:
        suggestion.status = "dismissed"
    generated = []
    for rule in settings_rows:
        product = db.get(Product, rule.product_id)
        if product is None or not product.is_active:
            continue
        stock_rows = db.execute(
            select(WarehouseStock, MedicineBatch)
            .join(MedicineBatch, MedicineBatch.id == WarehouseStock.batch_id)
            .where(
                WarehouseStock.warehouse_id == warehouse_id,
                WarehouseStock.product_id == product.id,
                MedicineBatch.expiry_date >= today,
            )
        ).all()
        sellable = sum(
            (stock.quantity_on_hand - stock.quantity_reserved for stock, _ in stock_rows),
            ZERO,
        )
        sales_quantity = db.scalar(
            select(func.coalesce(func.sum(SaleItem.quantity), 0))
            .join(Sale, Sale.id == SaleItem.sale_id)
            .where(
                Sale.warehouse_id == warehouse_id,
                Sale.status == "completed",
                Sale.sale_date >= start,
                SaleItem.product_id == product.id,
            )
        ) or ZERO
        avg_daily = Decimal(sales_quantity) / Decimal("30")
        pending = db.scalar(
            select(func.coalesce(func.sum(PurchaseItem.quantity), 0))
            .join(Purchase, Purchase.id == PurchaseItem.purchase_id)
            .where(
                Purchase.warehouse_id == warehouse_id,
                Purchase.status == "draft",
                PurchaseItem.product_id == product.id,
            )
        ) or ZERO
        receipt_totals = (
            select(
                StockTransferReceiptItem.transfer_item_id.label("transfer_item_id"),
                (
                    func.sum(StockTransferReceiptItem.quantity_received)
                    + func.sum(StockTransferReceiptItem.quantity_damaged)
                    + func.sum(StockTransferReceiptItem.quantity_missing)
                ).label("accounted_quantity"),
            )
            .join(StockTransferReceipt)
            .group_by(StockTransferReceiptItem.transfer_item_id)
            .subquery()
        )
        transit = db.scalar(
            select(
                func.coalesce(
                    func.sum(
                        StockTransferItem.quantity_dispatched
                        - func.coalesce(receipt_totals.c.accounted_quantity, 0)
                    ),
                    0,
                )
            )
            .join(StockTransfer, StockTransfer.id == StockTransferItem.transfer_id)
            .join(MedicineBatch, MedicineBatch.id == StockTransferItem.batch_id)
            .outerjoin(
                receipt_totals,
                receipt_totals.c.transfer_item_id == StockTransferItem.id,
            )
            .where(
                StockTransfer.destination_warehouse_id == warehouse_id,
                StockTransfer.status == "dispatched",
                MedicineBatch.product_id == product.id,
            )
        ) or ZERO
        transit = Decimal(transit)
        target = rule.maximum_stock or (rule.safety_stock + avg_daily * Decimal(rule.lead_time_days))
        net = sellable + Decimal(pending) + transit
        quantity = max(target - net, ZERO)
        if quantity == 0:
            continue
        days_until_stockout = (
            max(int((sellable / avg_daily).to_integral_value()), 0)
            if avg_daily > 0
            else None
        )
        generated.append(
            ReorderSuggestion(
                warehouse_id=warehouse_id,
                product_id=product.id,
                supplier_id=rule.preferred_supplier_id,
                suggested_quantity=quantity,
                average_daily_sales=avg_daily,
                sellable_stock=sellable,
                pending_purchase_quantity=Decimal(pending),
                stock_in_transit=transit,
                reserved_quantity=sum((stock.quantity_reserved for stock, _ in stock_rows), ZERO),
                suggested_reorder_date=today + timedelta(days=days_until_stockout)
                if days_until_stockout is not None
                else None,
                estimated_purchase_amount=quantity * product.purchase_price,
                status="open",
                model_version="rules-v1",
            )
        )
    db.add_all(generated)
    _commit(db)
    return {"generated": len(generated)}


@router.get(
    "/reorder-suggestions",
    response_model=list[ReorderSuggestionRead],
    dependencies=[Depends(get_current_user)],
)
def list_reorder_suggestions(
    warehouse_id: int,
    status_filter: str = Query(default="open", alias="status", pattern="^(open|ordered|dismissed|all)$"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    query = (
        select(ReorderSuggestion, Product)
        .join(Product, Product.id == ReorderSuggestion.product_id)
        .where(ReorderSuggestion.warehouse_id == warehouse_id)
    )
    if status_filter != "all":
        query = query.where(ReorderSuggestion.status == status_filter)
    return [
        {
            "id": suggestion.id,
            "warehouse_id": suggestion.warehouse_id,
            "product_id": suggestion.product_id,
            "product_name": product.name,
            "supplier_id": suggestion.supplier_id,
            "suggested_quantity": suggestion.suggested_quantity,
            "average_daily_sales": suggestion.average_daily_sales,
            "sellable_stock": suggestion.sellable_stock,
            "pending_purchase_quantity": suggestion.pending_purchase_quantity,
            "stock_in_transit": suggestion.stock_in_transit,
            "reserved_quantity": suggestion.reserved_quantity,
            "suggested_reorder_date": suggestion.suggested_reorder_date,
            "estimated_purchase_amount": suggestion.estimated_purchase_amount,
            "status": suggestion.status,
            "generated_at": suggestion.generated_at,
            "model_version": suggestion.model_version,
        }
        for suggestion, product in db.execute(query.order_by(ReorderSuggestion.generated_at.desc())).all()
    ]


@router.patch(
    "/reorder-suggestions/{suggestion_id}",
    dependencies=[Depends(get_current_user)],
)
def update_reorder_suggestion(
    suggestion_id: int,
    payload: ReorderSuggestionStatusUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    suggestion = db.get(ReorderSuggestion, suggestion_id)
    if suggestion is None:
        raise _not_found("Reorder suggestion")
    _warehouse_access(db, suggestion.warehouse_id)
    suggestion.status = payload.status
    _commit(db)
    return suggestion


@router.post(
    "/forecasts/generate",
    dependencies=[Depends(get_current_user)],
)
def generate_inventory_forecasts(
    warehouse_id: int,
    horizon_days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    today = date.today()
    start = today - timedelta(days=30)
    products = db.scalars(select(Product).where(Product.is_active.is_(True))).all()
    generated = []
    for product in products:
        stock_rows = db.execute(
            select(WarehouseStock, MedicineBatch)
            .join(MedicineBatch, MedicineBatch.id == WarehouseStock.batch_id)
            .where(
                WarehouseStock.warehouse_id == warehouse_id,
                WarehouseStock.product_id == product.id,
            )
        ).all()
        current_stock = sum((stock.quantity_on_hand for stock, _ in stock_rows), ZERO)
        demand = db.scalar(
            select(func.coalesce(func.sum(SaleItem.quantity), 0))
            .join(Sale, Sale.id == SaleItem.sale_id)
            .where(
                Sale.warehouse_id == warehouse_id,
                Sale.status == "completed",
                Sale.sale_date >= start,
                SaleItem.product_id == product.id,
            )
        ) or ZERO
        average_daily = Decimal(demand) / Decimal("30")
        generated.append(
            InventoryForecast(
                warehouse_id=warehouse_id,
                product_id=product.id,
                forecast_date=today,
                horizon_days=horizon_days,
                predicted_quantity=max(average_daily * Decimal(horizon_days), ZERO),
                model_version="moving-average-v1",
                metrics={
                    "history_days": 30,
                    "observed_demand": str(demand),
                    "current_stock": str(current_stock),
                    "projected_remaining": str(max(current_stock - average_daily * horizon_days, ZERO)),
                },
            )
        )
    db.add_all(generated)
    _commit(db)
    return {"generated": len(generated), "horizon_days": horizon_days}


@router.get(
    "/forecasts",
    response_model=list[InventoryForecastRead],
    dependencies=[Depends(get_current_user)],
)
def list_inventory_forecasts(
    warehouse_id: int,
    product_id: int | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    query = (
        select(InventoryForecast, Product)
        .join(Product, Product.id == InventoryForecast.product_id)
        .where(InventoryForecast.warehouse_id == warehouse_id)
    )
    if product_id is not None:
        query = query.where(InventoryForecast.product_id == product_id)
    return [
        {
            "warehouse_id": forecast.warehouse_id,
            "product_id": forecast.product_id,
            "product_name": product.name,
            "forecast_date": forecast.forecast_date,
            "horizon_days": forecast.horizon_days,
            "predicted_quantity": forecast.predicted_quantity,
            "model_version": forecast.model_version,
            "generated_at": forecast.generated_at,
            "metrics": forecast.metrics,
        }
        for forecast, product in db.execute(
            query.order_by(InventoryForecast.generated_at.desc()).limit(limit)
        ).all()
    ]


@router.get(
    "/dashboard",
    response_model=InventoryDashboardRead,
    dependencies=[Depends(get_current_user)],
)
def inventory_dashboard(
    warehouse_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user is None and warehouse_id is None:
        raise HTTPException(
            status_code=422,
            detail="warehouse_id is required in public development mode.",
        )
    warehouse_query = select(Warehouse).where(Warehouse.is_active.is_(True))
    if warehouse_id is not None:
        _warehouse_access(db, warehouse_id)
        warehouse_query = warehouse_query.where(Warehouse.id == warehouse_id)
    warehouses = db.scalars(warehouse_query).all()
    warehouse_ids = [warehouse.id for warehouse in warehouses]
    if not warehouse_ids:
        return {
            "total_warehouses": 0, "total_products": 0, "total_stock_quantity": ZERO,
            "total_stock_value": ZERO, "near_expiry_products": 0, "expired_products": 0,
            "damaged_stock_value": ZERO, "pending_stock_transfers": 0,
            "pending_stock_audits": 0, "low_stock_products": 0, "reorder_suggestions": 0,
            "fast_moving_products": 0, "slow_moving_products": 0,
            "dead_stock_products": 0,
        }
    stock_rows = db.execute(
        select(WarehouseStock, MedicineBatch)
        .join(MedicineBatch, MedicineBatch.id == WarehouseStock.batch_id)
        .where(WarehouseStock.warehouse_id.in_(warehouse_ids))
    ).all()
    today = date.today()
    quantity = sum((stock.quantity_on_hand for stock, _ in stock_rows), ZERO)
    value = sum((stock.quantity_on_hand * batch.purchase_price for stock, batch in stock_rows), ZERO)
    near_expiry = {
        stock.product_id for stock, batch in stock_rows
        if stock.quantity_on_hand > 0 and today <= batch.expiry_date <= today + timedelta(days=30)
    }
    expired = {
        stock.product_id for stock, batch in stock_rows
        if stock.quantity_on_hand > 0 and batch.expiry_date < today
    }
    damages = db.execute(
        select(DamagedStockItem.quantity, DamagedStockItem.unit_cost)
        .join(DamagedStock, DamagedStock.id == DamagedStockItem.damaged_stock_id)
        .where(
            DamagedStock.warehouse_id.in_(warehouse_ids),
            DamagedStock.status.in_(("pending", "written_off")),
        )
    ).all()
    pending_transfers = db.scalar(
        select(func.count(StockTransfer.id)).where(
            (StockTransfer.source_warehouse_id.in_(warehouse_ids))
            | (StockTransfer.destination_warehouse_id.in_(warehouse_ids)),
            StockTransfer.status.in_(("pending", "approved", "dispatched")),
        )
    ) or 0
    pending_audits = db.scalar(
        select(func.count(StockAudit.id)).where(
            StockAudit.warehouse_id.in_(warehouse_ids),
            StockAudit.status.in_(("draft", "submitted")),
        )
    ) or 0
    open_suggestions = db.scalar(
        select(func.count(ReorderSuggestion.id)).where(
            ReorderSuggestion.warehouse_id.in_(warehouse_ids),
            ReorderSuggestion.status == "open",
        )
    ) or 0
    available_by_product: dict[int, Decimal] = {}
    for stock, batch in stock_rows:
        if batch.expiry_date >= today:
            available_by_product[stock.product_id] = (
                available_by_product.get(stock.product_id, ZERO)
                + stock.quantity_on_hand
                - stock.quantity_reserved
            )
    reorder_rules = db.scalars(
        select(InventoryReorderSetting).where(
            InventoryReorderSetting.warehouse_id.in_(warehouse_ids),
            InventoryReorderSetting.is_active.is_(True),
        )
    ).all()
    active_products = db.scalars(
        select(Product).where(Product.is_active.is_(True))
    ).all()
    rules_by_product: dict[int, list[InventoryReorderSetting]] = {}
    for rule in reorder_rules:
        rules_by_product.setdefault(rule.product_id, []).append(rule)
    low_stock_products = set()
    for product in active_products:
        available = available_by_product.get(product.id, ZERO)
        rules = rules_by_product.get(product.id, [])
        if any(available <= rule.safety_stock for rule in rules) or (
            product.minimum_stock > 0 and available <= product.minimum_stock
        ):
            low_stock_products.add(product.id)
    sale_rows = db.execute(
        select(SaleItem.product_id, func.sum(SaleItem.quantity))
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(
            Sale.warehouse_id.in_(warehouse_ids),
            Sale.status == "completed",
            Sale.sale_date >= today - timedelta(days=90),
            Sale.sale_date <= today,
        )
        .group_by(SaleItem.product_id)
    ).all()
    sales_90 = {product_id: Decimal(quantity) for product_id, quantity in sale_rows}
    recent_rows = db.execute(
        select(SaleItem.product_id, func.sum(SaleItem.quantity))
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(
            Sale.warehouse_id.in_(warehouse_ids),
            Sale.status == "completed",
            Sale.sale_date >= today - timedelta(days=30),
            Sale.sale_date <= today,
        )
        .group_by(SaleItem.product_id)
    ).all()
    sales_30 = {product_id: Decimal(quantity) for product_id, quantity in recent_rows}
    return {
        "total_warehouses": len(warehouses),
        "total_products": len({stock.product_id for stock, _ in stock_rows}),
        "total_stock_quantity": quantity,
        "total_stock_value": value,
        "near_expiry_products": len(near_expiry),
        "expired_products": len(expired),
        "damaged_stock_value": sum((qty * cost for qty, cost in damages), ZERO),
        "pending_stock_transfers": pending_transfers,
        "pending_stock_audits": pending_audits,
        "low_stock_products": len(low_stock_products),
        "reorder_suggestions": open_suggestions,
        "fast_moving_products": sum(quantity > 0 for quantity in sales_30.values()),
        "slow_moving_products": sum(
            quantity > 0 and sales_30.get(product_id, ZERO) == 0
            for product_id, quantity in sales_90.items()
        ),
        "dead_stock_products": max(
            len({stock.product_id for stock, _ in stock_rows}) - len(sales_90),
            0,
        ),
    }


@router.get(
    "/stock/export.csv",
    dependencies=[Depends(get_current_user)],
)
def export_stock_csv(
    warehouse_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    rows = db.execute(
        select(Warehouse, Product, MedicineBatch, WarehouseStock)
        .join(WarehouseStock, WarehouseStock.warehouse_id == Warehouse.id)
        .join(Product, Product.id == WarehouseStock.product_id)
        .join(MedicineBatch, MedicineBatch.id == WarehouseStock.batch_id)
        .where(Warehouse.id == warehouse_id)
        .order_by(Product.name, MedicineBatch.expiry_date)
    ).all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ["warehouse", "sku", "product", "batch", "expiry_date", "quantity_on_hand", "quantity_reserved", "purchase_price"]
    )
    for warehouse, product, batch, stock in rows:
        text_values = [warehouse.code, product.sku, product.name, batch.batch_number]
        text_values = [
            f"'{value}" if value.startswith(("=", "+", "-", "@")) else value
            for value in text_values
        ]
        writer.writerow(
            [
                *text_values,
                batch.expiry_date.isoformat(),
                stock.quantity_on_hand,
                stock.quantity_reserved,
                batch.purchase_price,
            ]
        )
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="warehouse-{warehouse_id}-stock.csv"'},
    )


@router.get(
    "/stock/print.pdf",
    dependencies=[Depends(get_current_user)],
)
def print_stock_report(
    warehouse_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _warehouse_access(db, warehouse_id)
    rows = db.execute(
        select(Warehouse, Product, MedicineBatch, WarehouseStock)
        .join(WarehouseStock, WarehouseStock.warehouse_id == Warehouse.id)
        .join(Product, Product.id == WarehouseStock.product_id)
        .join(MedicineBatch, MedicineBatch.id == WarehouseStock.batch_id)
        .where(Warehouse.id == warehouse_id)
        .order_by(Product.name, MedicineBatch.expiry_date)
    ).all()
    width, height = landscape(A4)
    output = io.BytesIO()
    pdf = canvas.Canvas(output, pagesize=(width, height))
    pdf.setTitle(f"Warehouse {warehouse_id} stock")
    y = height - 14 * mm
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(12 * mm, y, "Warehouse Stock Report")
    y -= 10 * mm
    pdf.setFont("Helvetica-Bold", 8)
    columns = [
        ("SKU", 12),
        ("Product", 48),
        ("Batch", 112),
        ("Expiry", 164),
        ("On hand", 192),
        ("Reserved", 220),
        ("Cost", 249),
    ]

    def draw_row(values: list[str], *, bold: bool = False) -> None:
        nonlocal y
        if y < 12 * mm:
            pdf.showPage()
            y = height - 14 * mm
            pdf.setFont("Helvetica-Bold" if bold else "Helvetica", 8)
        for (label, x_mm), value in zip(columns, values, strict=True):
            pdf.drawString(x_mm * mm, y, value[:36] if label == "Product" else value[:22])
        y -= 6 * mm
        if bold:
            pdf.setFont("Helvetica", 8)

    draw_row(["SKU", "Product", "Batch", "Expiry", "On hand", "Reserved", "Cost"], bold=True)
    for _, product, batch, stock in rows:
        values = [
            product.sku,
            product.name,
            batch.batch_number,
            batch.expiry_date.isoformat(),
            str(stock.quantity_on_hand),
            str(stock.quantity_reserved),
            str(batch.purchase_price),
        ]
        draw_row(
            [
                value.encode("latin-1", errors="replace").decode("latin-1")
                for value in values
            ]
        )
    pdf.save()
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="warehouse-{warehouse_id}-stock.pdf"'},
    )
