from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException, status
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import MedicineBatch, Product, WarehouseStock
from app.schemas.product_management import BillingCalculateInput
from app.services.warehouse_stock import get_active_warehouse, get_default_warehouse

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def calculate_bill(
    db: Session,
    payload: BillingCalculateInput,
    *,
    lock_batches: bool = False,
) -> dict:
    warehouse = (
        get_active_warehouse(db, payload.warehouse_id)
        if payload.warehouse_id is not None
        else get_default_warehouse(db)
    )
    batch_ids = {line.batch_id for line in payload.items if line.batch_id is not None}
    product_ids = {
        line.product_id for line in payload.items if line.product_id is not None
    }
    filters = []
    if batch_ids:
        filters.append(MedicineBatch.id.in_(batch_ids))
    if product_ids:
        filters.append(MedicineBatch.product_id.in_(product_ids))

    query = (
        select(MedicineBatch, WarehouseStock)
        .outerjoin(
            WarehouseStock,
            and_(
                WarehouseStock.batch_id == MedicineBatch.id,
                WarehouseStock.warehouse_id == warehouse.id,
            ),
        )
        .options(
            selectinload(MedicineBatch.product).selectinload(Product.hsn_code),
            selectinload(MedicineBatch.product).selectinload(Product.gst_rate),
        )
        .where(or_(*filters))
        .order_by(MedicineBatch.id)
    )
    batch_stock_rows = db.execute(query).all()
    batches = [batch for batch, _ in batch_stock_rows]
    batches_by_id = {batch.id: batch for batch in batches}
    stock_by_batch_id = {
        batch.id: stock for batch, stock in batch_stock_rows if stock is not None
    }
    if lock_batches and batches_by_id:
        batch_id_values = list(batches_by_id)
        db.scalars(
            select(MedicineBatch.id)
            .where(MedicineBatch.id.in_(batch_id_values))
            .order_by(MedicineBatch.id)
            .with_for_update()
        ).all()
        locked_stock_rows = db.scalars(
            select(WarehouseStock)
            .where(
                WarehouseStock.warehouse_id == warehouse.id,
                WarehouseStock.batch_id.in_(batch_id_values),
            )
            .order_by(WarehouseStock.batch_id)
            .with_for_update()
        ).all()
        stock_by_batch_id = {stock.batch_id: stock for stock in locked_stock_rows}
    available_by_batch_id = {
        batch.id: (
            stock.quantity_on_hand - stock.quantity_reserved
            if (stock := stock_by_batch_id.get(batch.id)) is not None
            else ZERO
        )
        for batch in batches
    }

    for batch_id in batch_ids:
        if batch_id not in batches_by_id:
            raise HTTPException(status_code=404, detail=f"Batch {batch_id} not found.")
    for product_id in product_ids:
        product = next(
            (
                batch.product
                for batch in batches
                if batch.product_id == product_id and batch.product is not None
            ),
            None,
        )
        if product is None:
            product = db.get(Product, product_id)
        if product is None:
            raise HTTPException(status_code=404, detail=f"Product {product_id} not found.")
        if not product.is_active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Product '{product.name}' is inactive.",
            )

    planned_stock = dict(available_by_batch_id)
    explicit_lines: dict[int, tuple[object, MedicineBatch]] = {}
    for index, line in enumerate(payload.items):
        if line.batch_id is None:
            continue
        batch = batches_by_id[line.batch_id]
        if line.product_id is not None and line.product_id != batch.product_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Batch {batch.id} does not belong to product "
                    f"{line.product_id}."
                ),
            )
        if batch.expiry_date <= date.today():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Expired batch '{batch.batch_number}' cannot be sold.",
                headers={"X-Error-Code": "expired_batch"},
            )
        if batch.product is None or not batch.product.is_active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Product for batch '{batch.batch_number}' is inactive.",
            )
        if planned_stock[batch.id] < line.quantity:
            raise _insufficient_stock(batch, line.quantity, planned_stock[batch.id])
        planned_stock[batch.id] -= line.quantity
        explicit_lines[index] = (line, batch)

    allocations: list[list[tuple[object, MedicineBatch, Decimal]]] = [
        [] for _ in payload.items
    ]
    for index, (line, batch) in explicit_lines.items():
        allocations[index].append((line, batch, line.quantity))

    for index, line in enumerate(payload.items):
        if line.batch_id is not None:
            continue
        candidates = sorted(
            (
                batch
                for batch in batches
                if batch.product_id == line.product_id
                and batch.expiry_date > date.today()
                and planned_stock[batch.id] > 0
                and batch.product is not None
                and batch.product.is_active
            ),
            key=lambda batch: (batch.expiry_date, batch.id),
        )
        available = sum(
            (planned_stock[batch.id] for batch in candidates), ZERO
        )
        if available < line.quantity:
            if not candidates:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"No unexpired stock is available for product {line.product_id}.",
                )
            raise _insufficient_stock(candidates[0], line.quantity, available)
        remaining = line.quantity
        for batch in candidates:
            quantity = min(remaining, planned_stock[batch.id])
            if quantity <= 0:
                continue
            allocations[index].append((line, batch, quantity))
            planned_stock[batch.id] -= quantity
            remaining -= quantity
            if remaining == 0:
                break

    prepared = []
    for line_allocations in allocations:
        for line, batch, quantity in line_allocations:
            product = batch.product
            hsn = product.hsn_code
            gst_rate = product.gst_rate
            total_rate = (
                hsn.igst_percentage
                if hsn is not None
                else (
                    gst_rate.igst_percentage
                    if gst_rate is not None
                    else product.gst_percentage
                )
            )
            cgst_rate = (
                hsn.cgst_percentage
                if hsn is not None
                else (
                    gst_rate.cgst_percentage
                    if gst_rate is not None
                    else total_rate / 2
                )
            )
            sgst_rate = (
                hsn.sgst_percentage
                if hsn is not None
                else (
                    gst_rate.sgst_percentage
                    if gst_rate is not None
                    else total_rate / 2
                )
            )
            price = line.unit_price if line.unit_price is not None else batch.selling_price
            if price > batch.selling_price:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=(
                        f"Selling price for batch '{batch.batch_number}' cannot "
                        f"exceed its configured price of {batch.selling_price}."
                    ),
                )
            gross = money(price * quantity)
            item_discount = money(gross * line.discount_percentage / Decimal("100"))
            prepared.append(
                {
                    "batch": batch,
                    "warehouse_stock": stock_by_batch_id.get(batch.id),
                    "product": product,
                    "quantity": quantity,
                    "unit_price": price,
                    "selling_price": batch.selling_price,
                    "gross_amount": gross,
                    "item_discount": item_discount,
                    "discount_percentage": line.discount_percentage,
                    "rate": total_rate,
                    "cgst_rate": cgst_rate,
                    "sgst_rate": sgst_rate,
                    "hsn_code": hsn.code if hsn else None,
                    "after_item_discount": gross - item_discount,
                }
            )

    subtotal = money(sum((row["gross_amount"] for row in prepared), ZERO))
    after_item_discounts = money(
        sum((row["after_item_discount"] for row in prepared), ZERO)
    )
    if payload.bill_discount_percentage:
        bill_discount = money(
            after_item_discounts * payload.bill_discount_percentage / Decimal("100")
        )
    else:
        bill_discount = money(payload.bill_discount_amount)
    if bill_discount > after_item_discounts:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Bill discount cannot exceed the amount due before bill discount.",
        )

    remaining_discount = bill_discount
    rows = []
    for index, row in enumerate(prepared):
        if index == len(prepared) - 1:
            allocated = remaining_discount
        elif after_item_discounts:
            allocated = money(
                bill_discount * row["after_item_discount"] / after_item_discounts
            )
            allocated = min(allocated, remaining_discount)
        else:
            allocated = ZERO
        remaining_discount -= allocated
        discount = row["item_discount"] + allocated
        discounted_amount = row["gross_amount"] - discount
        rate_factor = Decimal("1") + row["rate"] / Decimal("100")
        if payload.prices_include_tax:
            taxable = money(discounted_amount / rate_factor)
            tax = money(discounted_amount - taxable)
            final_amount = discounted_amount
        else:
            taxable = money(discounted_amount)
            tax = money(taxable * row["rate"] / Decimal("100"))
            final_amount = taxable + tax
        if payload.is_interstate:
            igst = tax
            cgst = sgst = ZERO
        else:
            cgst = money(tax / Decimal("2"))
            sgst = tax - cgst
            igst = ZERO
        rows.append(
            {
                **row,
                "discount_amount": discount,
                "discount": discount,
                "bill_discount_amount": allocated,
                "taxable_amount": taxable,
                "gst_percentage": row["rate"],
                "cgst_amount": cgst,
                "sgst_amount": sgst,
                "igst_amount": igst,
                "tax_amount": tax,
                "total_amount": money(final_amount),
                "available_stock": available_by_batch_id[row["batch"].id],
                "batch_id": row["batch"].id,
                "batch_number": row["batch"].batch_number,
                "expiry_date": row["batch"].expiry_date,
                "mrp": row["batch"].mrp or row["product"].mrp or row["batch"].selling_price,
                "product_id": row["product"].id,
                "product_name": row["product"].name,
                "product_image_path": row["product"].product_image_path,
            }
        )

    taxable_total = money(sum((row["taxable_amount"] for row in rows), ZERO))
    cgst_total = money(sum((row["cgst_amount"] for row in rows), ZERO))
    sgst_total = money(sum((row["sgst_amount"] for row in rows), ZERO))
    igst_total = money(sum((row["igst_amount"] for row in rows), ZERO))
    tax_total = money(cgst_total + sgst_total + igst_total)
    total_discount = money(sum((row["discount_amount"] for row in rows), ZERO))
    before_rounding = money(sum((row["total_amount"] for row in rows), ZERO))
    grand_total = before_rounding.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    round_off = money(grand_total - before_rounding)
    return {
        "items": rows,
        "subtotal": subtotal,
        "discount_amount": total_discount,
        "bill_discount_amount": bill_discount,
        "taxable_amount": taxable_total,
        "cgst_amount": cgst_total,
        "sgst_amount": sgst_total,
        "igst_amount": igst_total,
        "tax_amount": tax_total,
        "round_off": round_off,
        "total_amount": money(grand_total),
        "grand_total": money(grand_total),
        "amount_before_rounding": before_rounding,
        "warehouse_id": warehouse.id,
    }


def _insufficient_stock(
    batch: MedicineBatch, requested: Decimal, available: Decimal
) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            f"Insufficient stock in batch '{batch.batch_number}'. "
            f"Requested: {requested}; available: {available}."
        ),
        headers={"X-Error-Code": "insufficient_stock"},
    )
