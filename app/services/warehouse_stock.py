from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import case, select
from sqlalchemy.orm import Session

from app.models import (
    Product,
    StockLocation,
    Warehouse,
    WarehouseShelf,
    WarehouseStock,
    WarehouseUserAccess,
)
from app.models.accounts import Permission, RolePermission, User


ZERO = Decimal("0")


def user_has_permission(db: Session, user: User, permission_code: str) -> bool:
    return (
        db.scalar(
            select(Permission.id)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(
                RolePermission.role_id == user.role_id,
                Permission.code == permission_code,
            )
            .limit(1)
        )
        is not None
    )


def check_warehouse_access(
    db: Session,
    user: User,
    warehouse_id: int,
    *,
    manage: bool = False,
) -> None:
    if user_has_permission(db, user, "inventory.access.manage"):
        return
    access = db.get(WarehouseUserAccess, (user.id, warehouse_id))
    if access is not None:
        allowed = access.can_manage if manage else access.can_view
        if not allowed:
            raise HTTPException(
                status_code=403,
                detail="You do not have access to this warehouse.",
            )
        return
    raise HTTPException(
        status_code=403,
        detail="You do not have access to this warehouse.",
    )


def get_default_warehouse(db: Session, *, create_if_missing: bool = True) -> Warehouse:
    warehouse = db.scalar(
        select(Warehouse)
        .where(Warehouse.is_default.is_(True))
        .with_for_update()
    )
    if warehouse is not None:
        if not warehouse.is_active:
            raise HTTPException(
                status_code=409, detail="The default warehouse is inactive."
            )
        return warehouse
    if not create_if_missing:
        raise HTTPException(status_code=404, detail="Default warehouse not found.")
    warehouse = db.scalar(
        select(Warehouse)
        .where(Warehouse.is_active.is_(True))
        .order_by(Warehouse.id)
        .with_for_update()
    )
    if warehouse is not None:
        warehouse.is_default = True
        db.flush()
        return warehouse
    if db.scalar(select(Warehouse.id).limit(1)) is not None:
        raise HTTPException(
            status_code=409,
            detail="No active warehouse is available to become the default.",
        )
    warehouse = Warehouse(
        code="MAIN",
        name="Main Warehouse",
        is_default=True,
        is_active=True,
    )
    db.add(warehouse)
    db.flush()
    return warehouse


def get_active_warehouse(db: Session, warehouse_id: int) -> Warehouse:
    warehouse = db.get(Warehouse, warehouse_id)
    if warehouse is None or not warehouse.is_active:
        raise HTTPException(
            status_code=404,
            detail=f"Active warehouse {warehouse_id} not found.",
        )
    return warehouse


def get_or_create_warehouse_stock(
    db: Session,
    *,
    warehouse_id: int,
    product_id: int,
    batch_id: int,
    lock: bool = True,
) -> WarehouseStock:
    query = select(WarehouseStock).where(
        WarehouseStock.warehouse_id == warehouse_id,
        WarehouseStock.batch_id == batch_id,
    )
    if lock:
        query = query.with_for_update()
    stock = db.scalar(query)
    if stock is not None:
        if stock.product_id != product_id:
            raise HTTPException(
                status_code=409,
                detail="Warehouse stock product does not match its batch.",
            )
        return stock

    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail=f"Product {product_id} not found.")
    stock = WarehouseStock(
        warehouse_id=warehouse_id,
        product_id=product_id,
        batch_id=batch_id,
        quantity_on_hand=ZERO,
        quantity_reserved=ZERO,
    )
    db.add(stock)
    db.flush()
    db.add(StockLocation(warehouse_stock_id=stock.id, shelf_id=None, quantity=ZERO))
    db.flush()
    return stock


def _stock_locations(db: Session, warehouse_stock_id: int) -> list[StockLocation]:
    locations = list(
        db.scalars(
            select(StockLocation)
            .where(StockLocation.warehouse_stock_id == warehouse_stock_id)
            .order_by(
                case((StockLocation.shelf_id.is_(None), 0), else_=1),
                StockLocation.id,
            )
            .with_for_update()
        ).all()
    )
    if not locations:
        locations = [
            StockLocation(
                warehouse_stock_id=warehouse_stock_id,
                shelf_id=None,
                quantity=ZERO,
            )
        ]
        db.add(locations[0])
        db.flush()
    return locations


def _resolve_shelf(
    db: Session, shelf_id: int | None, warehouse_id: int
) -> WarehouseShelf | None:
    if shelf_id is None:
        return None
    shelf = db.get(WarehouseShelf, shelf_id)
    if (
        shelf is None
        or not shelf.is_active
        or shelf.warehouse_id != warehouse_id
    ):
        raise HTTPException(
            status_code=422,
            detail=f"Active shelf {shelf_id} does not belong to warehouse {warehouse_id}.",
        )
    return shelf


def adjust_warehouse_stock(
    db: Session,
    *,
    warehouse_id: int,
    batch,
    quantity_delta: Decimal,
    shelf_id: int | None = None,
) -> WarehouseStock:
    warehouse = get_active_warehouse(db, warehouse_id)
    _resolve_shelf(db, shelf_id, warehouse.id)
    stock = get_or_create_warehouse_stock(
        db,
        warehouse_id=warehouse.id,
        product_id=batch.product_id,
        batch_id=batch.id,
    )
    locations = _stock_locations(db, stock.id)
    new_quantity = stock.quantity_on_hand + quantity_delta
    if new_quantity < 0 or new_quantity < stock.quantity_reserved:
        available = max(stock.quantity_on_hand - stock.quantity_reserved, ZERO)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Insufficient warehouse stock. Available: {available}.",
        )

    if quantity_delta > 0:
        destination = next(
            (location for location in locations if location.shelf_id == shelf_id), None
        )
        if destination is None:
            destination = StockLocation(
                warehouse_stock_id=stock.id,
                shelf_id=shelf_id,
                quantity=ZERO,
            )
            db.add(destination)
            db.flush()
        destination.quantity += quantity_delta
    elif quantity_delta < 0:
        remaining = -quantity_delta
        if shelf_id is not None:
            source = next(
                (location for location in locations if location.shelf_id == shelf_id),
                None,
            )
            if source is None or source.quantity < remaining:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Insufficient stock in the selected shelf location.",
                )
            source.quantity -= remaining
        else:
            for source in locations:
                removed = min(source.quantity, remaining)
                source.quantity -= removed
                remaining -= removed
                if remaining == 0:
                    break
            if remaining > 0:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Stock locations do not reconcile with warehouse stock.",
                )

    stock.quantity_on_hand = new_quantity
    batch.quantity_on_hand += quantity_delta
    if batch.quantity_on_hand < 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Stock adjustment would make total batch stock negative.",
        )
    return stock


def get_warehouse_stock(
    db: Session,
    *,
    warehouse_id: int,
    batch_id: int,
    lock: bool = False,
) -> WarehouseStock | None:
    query = select(WarehouseStock).where(
        WarehouseStock.warehouse_id == warehouse_id,
        WarehouseStock.batch_id == batch_id,
    )
    if lock:
        query = query.with_for_update()
    return db.scalar(query)
