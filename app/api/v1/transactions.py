from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.v1.master_data import _commit
from app.core.database import get_db
from app.core.security import get_optional_current_user
from app.models import (
    Customer,
    MedicineBatch,
    Purchase,
    Sale,
    SaleItem,
    SalesReturn,
    SalesReturnItem,
    StockTransaction,
)
from app.models.accounts import User
from app.schemas.transactions import (
    PurchaseOrderCreate,
    PurchaseOrderRead,
    SaleCreate,
    SaleRead,
    SalesReturnCreate,
    SalesReturnRead,
)
from app.services.purchasing import (
    cancel_purchase_order_inventory,
    prepare_purchase_order,
    receive_purchase_order_inventory,
)
from app.services.sales_payments import add_sale_payment, sale_transaction
from app.services.loyalty import post_sale_loyalty, reverse_sale_loyalty
from app.services.warehouse_stock import (
    adjust_warehouse_stock,
    get_active_warehouse,
    get_default_warehouse,
    get_warehouse_stock,
)

router = APIRouter()
CENT = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _not_found(resource: str, record_id: int) -> HTTPException:
    return HTTPException(status_code=404, detail=f"{resource} {record_id} not found.")


def _purchase_query():
    return select(Purchase).options(selectinload(Purchase.items))


def _sale_query():
    return select(Sale).options(
        selectinload(Sale.items).selectinload(SaleItem.taxes),
        selectinload(Sale.items).selectinload(SaleItem.returns),
        selectinload(Sale.payments),
    )


@router.get(
    "/purchase-orders", response_model=list[PurchaseOrderRead], tags=["Purchase orders"]
)
def list_purchase_orders(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return list(
        db.scalars(
            _purchase_query().order_by(Purchase.id).offset(offset).limit(limit)
        ).all()
    )


@router.post(
    "/purchase-orders",
    response_model=PurchaseOrderRead,
    status_code=status.HTTP_201_CREATED,
    tags=["Purchase orders"],
)
def create_purchase_order(
    payload: PurchaseOrderCreate, db: Session = Depends(get_db)
):
    purchase = prepare_purchase_order(db, payload)
    db.add(purchase)
    _commit(db)
    return db.scalar(_purchase_query().where(Purchase.id == purchase.id))


@router.get(
    "/purchase-orders/{purchase_id}",
    response_model=PurchaseOrderRead,
    tags=["Purchase orders"],
)
def get_purchase_order(purchase_id: int, db: Session = Depends(get_db)):
    purchase = db.scalar(_purchase_query().where(Purchase.id == purchase_id))
    if purchase is None:
        raise _not_found("Purchase order", purchase_id)
    return purchase


@router.post(
    "/purchase-orders/{purchase_id}/receive",
    response_model=PurchaseOrderRead,
    tags=["Purchase orders"],
)
def receive_purchase_order(
    purchase_id: int,
    db: Session = Depends(get_db),
    actor: User | None = Depends(get_optional_current_user),
):
    purchase = db.scalar(
        _purchase_query()
        .where(Purchase.id == purchase_id)
        .with_for_update()
    )
    if purchase is None:
        raise _not_found("Purchase order", purchase_id)
    receive_purchase_order_inventory(
        db, purchase, actor_user_id=actor.id if actor else None
    )
    _commit(db)
    return db.scalar(_purchase_query().where(Purchase.id == purchase.id))


@router.post(
    "/purchase-orders/{purchase_id}/cancel",
    response_model=PurchaseOrderRead,
    tags=["Purchase orders"],
)
def cancel_purchase_order(
    purchase_id: int,
    db: Session = Depends(get_db),
    actor: User | None = Depends(get_optional_current_user),
):
    purchase = db.scalar(
        _purchase_query()
        .where(Purchase.id == purchase_id)
        .with_for_update()
    )
    if purchase is None:
        raise _not_found("Purchase order", purchase_id)
    cancel_purchase_order_inventory(
        db, purchase, actor_user_id=actor.id if actor else None
    )
    _commit(db)
    return db.scalar(_purchase_query().where(Purchase.id == purchase.id))


@router.get("/sales", response_model=list[SaleRead], tags=["Sales"])
def list_sales(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return list(
        db.scalars(
            _sale_query()
            .order_by(Sale.sale_date.desc(), Sale.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )


@router.get(
    "/customers/{customer_id}/sales",
    response_model=list[SaleRead],
    tags=["Sales"],
)
def list_customer_sales(
    customer_id: int,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if db.get(Customer, customer_id) is None:
        raise _not_found("Customer", customer_id)
    return list(
        db.scalars(
            _sale_query()
            .where(Sale.customer_id == customer_id)
            .order_by(Sale.sale_date.desc(), Sale.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )


@router.post(
    "/sales",
    response_model=SaleRead,
    status_code=status.HTTP_201_CREATED,
    tags=["Sales"],
)
def create_sale(
    payload: SaleCreate,
    db: Session = Depends(get_db),
    actor: User | None = Depends(get_optional_current_user),
):
    if payload.customer_id is not None and db.get(Customer, payload.customer_id) is None:
        raise _not_found("Customer", payload.customer_id)
    warehouse = (
        get_active_warehouse(db, payload.warehouse_id)
        if payload.warehouse_id is not None
        else get_default_warehouse(db)
    )

    subtotal = Decimal("0")
    prepared_items: list[
        tuple[MedicineBatch, Decimal, Decimal, Decimal, int]
    ] = []
    for line in payload.items:
        batch = db.scalar(
            select(MedicineBatch)
            .where(MedicineBatch.id == line.batch_id)
            .with_for_update()
        )
        if batch is None:
            raise _not_found("Batch", line.batch_id)
        if batch.expiry_date <= date.today():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Expired batch '{batch.batch_number}' cannot be sold.",
            )
        warehouse_stock = get_warehouse_stock(
            db, warehouse_id=warehouse.id, batch_id=batch.id, lock=True
        )
        available = (
            warehouse_stock.quantity_on_hand - warehouse_stock.quantity_reserved
            if warehouse_stock is not None
            else Decimal("0")
        )
        if available < line.quantity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Insufficient stock in batch '{batch.batch_number}'. Available: {available}.",
            )
        unit_price = (
            line.unit_price if line.unit_price is not None else batch.selling_price
        )
        line_total = _money(line.quantity * unit_price)
        prepared_items.append(
            (batch, line.quantity, unit_price, line_total, warehouse.id)
        )
        subtotal += line_total

    subtotal = _money(subtotal)
    total_amount = _money(subtotal - payload.discount_amount + payload.tax_amount)
    amount_paid = _money(payload.amount_paid)
    if total_amount < 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Discount ({payload.discount_amount:.2f}) cannot exceed "
                f"subtotal plus tax ({(subtotal + payload.tax_amount):.2f})."
            ),
        )
    if payload.total_amount is not None and _money(payload.total_amount) != total_amount:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="total_amount does not match the amount calculated from sale items.",
        )
    sale = Sale(
        sale_number=payload.sale_number or f"SALE-{uuid4().hex[:16].upper()}",
        customer_id=payload.customer_id,
        warehouse_id=warehouse.id,
        sale_date=payload.sale_date,
        patient_name=payload.patient_name,
        doctor_name=payload.doctor_name,
        prescription_number=payload.prescription_number,
        discount_amount=payload.discount_amount,
        tax_amount=payload.tax_amount,
        amount_paid=amount_paid,
        payment_mode=payload.payment_mode.value,
        notes=payload.notes,
        status="completed",
        subtotal=subtotal,
        bill_discount_amount=payload.discount_amount,
        total_amount=total_amount,
        taxable_amount=max(subtotal - payload.discount_amount, Decimal("0")),
    )
    with sale_transaction(db):
        db.add(sale)
        db.flush()

        eligible_amount = max(subtotal - payload.discount_amount, Decimal("0"))
        remaining_eligible = eligible_amount
        for index, (batch, quantity, unit_price, line_total, warehouse_id) in enumerate(prepared_items):
            eligible_line = (
                remaining_eligible
                if index == len(prepared_items) - 1
                else (
                    _money(line_total * eligible_amount / subtotal)
                    if subtotal
                    else Decimal("0")
                )
            )
            remaining_eligible -= eligible_line
            previous_quantity = batch.quantity_on_hand
            adjust_warehouse_stock(
                db,
                warehouse_id=warehouse_id,
                batch=batch,
                quantity_delta=-quantity,
            )
            sale.items.append(
                SaleItem(
                    product_id=batch.product_id,
                    batch_id=batch.id,
                    quantity=quantity,
                    unit_price=unit_price,
                    line_total=line_total,
                    taxable_amount=eligible_line,
                )
            )
            db.add(
                StockTransaction(
                    product_id=batch.product_id,
                    batch_id=batch.id,
                    warehouse_id=warehouse_id,
                    transaction_type="sale",
                    quantity=-quantity,
                    previous_quantity=previous_quantity,
                    new_quantity=batch.quantity_on_hand,
                    reference_type="sale",
                    reference_id=sale.id,
                )
            )
        add_sale_payment(
            db,
            sale,
            payload.payment_mode,
            payload.payment_reference_number,
            payload.payment_notes or payload.notes,
        )
        post_sale_loyalty(
            db,
            sale,
            redeem_points=0,
            eligible_amount=eligible_amount,
            created_by=actor.id if actor else None,
        )
    return db.scalar(_sale_query().where(Sale.id == sale.id))


@router.get("/sales/{sale_id}", response_model=SaleRead, tags=["Sales"])
def get_sale(sale_id: int, db: Session = Depends(get_db)):
    sale = db.scalar(_sale_query().where(Sale.id == sale_id))
    if sale is None:
        raise _not_found("Sale", sale_id)
    return sale


@router.get(
    "/sales-returns", response_model=list[SalesReturnRead], tags=["Sales returns"]
)
def list_sales_returns(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = select(SalesReturn).options(selectinload(SalesReturn.items))
    return list(
        db.scalars(query.order_by(SalesReturn.id).offset(offset).limit(limit)).all()
    )


@router.post(
    "/sales-returns",
    response_model=SalesReturnRead,
    status_code=status.HTTP_201_CREATED,
    tags=["Sales returns"],
)
def create_sales_return(
    payload: SalesReturnCreate,
    db: Session = Depends(get_db),
    actor: User | None = Depends(get_optional_current_user),
):
    sale = db.scalar(
        select(Sale)
        .where(Sale.id == payload.sale_id)
        .options(selectinload(Sale.items))
        .with_for_update()
    )
    if sale is None:
        raise _not_found("Sale", payload.sale_id)
    if sale.status == "voided":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Items cannot be returned for a voided sale.",
        )

    requested: dict[int, Decimal] = {}
    for line in payload.items:
        requested[line.sale_item_id] = (
            requested.get(line.sale_item_id, Decimal("0")) + line.quantity
        )

    sale_items = {item.id: item for item in sale.items}
    return_items: list[tuple[SaleItem, Decimal, Decimal]] = []
    for sale_item_id, quantity in requested.items():
        sale_item = sale_items.get(sale_item_id)
        if sale_item is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Sale item {sale_item_id} does not belong to sale {sale.id}.",
            )
        already_returned = db.scalar(
            select(func.coalesce(func.sum(SalesReturnItem.quantity), 0))
            .join(SalesReturn, SalesReturn.id == SalesReturnItem.sales_return_id)
            .where(SalesReturnItem.sale_item_id == sale_item_id)
        )
        available = sale_item.quantity - Decimal(already_returned)
        if quantity > available:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Return quantity exceeds the unreturned quantity for sale item {sale_item_id}. Available: {available}.",
            )
        return_items.append((sale_item, quantity, _money(quantity * sale_item.unit_price)))

    total = _money(sum((line[2] for line in return_items), start=Decimal("0")))
    sales_return = SalesReturn(
        sale_id=sale.id,
        return_date=payload.return_date,
        total_amount=total,
        restock=payload.restock,
        reason=payload.reason,
    )
    db.add(sales_return)
    db.flush()

    for sale_item, quantity, line_total in return_items:
        sales_return.items.append(
            SalesReturnItem(
                sale_item_id=sale_item.id,
                quantity=quantity,
                unit_price=sale_item.unit_price,
                line_total=line_total,
            )
        )
        if payload.restock:
            batch = db.scalar(
                select(MedicineBatch)
                .where(MedicineBatch.id == sale_item.batch_id)
                .with_for_update()
            )
            if batch is None:
                raise _not_found("Batch", sale_item.batch_id)
            previous_quantity = batch.quantity_on_hand
            adjust_warehouse_stock(
                db,
                warehouse_id=sale.warehouse_id,
                batch=batch,
                quantity_delta=quantity,
            )
            db.add(
                StockTransaction(
                    product_id=sale_item.product_id,
                    batch_id=batch.id,
                    warehouse_id=sale.warehouse_id,
                    transaction_type="return",
                    quantity=quantity,
                    previous_quantity=previous_quantity,
                    new_quantity=batch.quantity_on_hand,
                    reference_type="sales_return",
                    reference_id=sales_return.id,
                    notes=payload.reason,
                )
            )

    reverse_sale_loyalty(
        db,
        sale,
        reason=payload.reason or "Sales return",
        sales_return=sales_return,
        created_by=actor.id if actor else None,
    )
    _commit(db)
    return db.scalar(
        select(SalesReturn)
        .options(selectinload(SalesReturn.items))
        .where(SalesReturn.id == sales_return.id)
    )
