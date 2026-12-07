from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Brand,
    Category,
    GenericName,
    GstRate,
    HsnCode,
    Manufacturer,
    MedicineBatch,
    Product,
    Purchase,
    PurchaseItem,
    StockTransaction,
    Supplier,
    Unit,
)
from app.schemas.transactions import PurchaseOrderCreate
from app.services.warehouse_stock import (
    adjust_warehouse_stock,
    get_active_warehouse,
    get_default_warehouse,
    get_warehouse_stock,
)

CENT = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def validate_purchase_supplier(db: Session, supplier_id: int) -> Supplier:
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Supplier {supplier_id} does not exist.",
        )
    if not supplier.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Supplier '{supplier.name}' is inactive. Select an active supplier.",
        )
    return supplier


def validate_product_for_purchase(
    db: Session, product: Product, *, require_unit: bool = True
) -> None:
    if not product.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Product '{product.name}' is inactive. Select an active product.",
        )

    if db.get(Category, product.category_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Product '{product.name}' is not linked to an existing category.",
        )

    if require_unit and product.unit_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Product '{product.name}' has no Unit Master link. Update the product before purchasing.",
        )

    for field, model, label in (
        ("brand_id", Brand, "brand"),
        ("generic_name_id", GenericName, "generic name"),
        ("manufacturer_id", Manufacturer, "manufacturer"),
        ("unit_id", Unit, "unit"),
        ("hsn_code_id", HsnCode, "HSN code"),
        ("gst_rate_id", GstRate, "GST rate"),
    ):
        record_id = getattr(product, field)
        if record_id is None:
            continue
        record = db.get(model, record_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Product '{product.name}' references a missing {label} master record.",
            )
        if hasattr(record, "is_active") and not record.is_active:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Product '{product.name}' references an inactive {label}.",
            )

    if product.hsn_code_id is not None:
        hsn = db.get(HsnCode, product.hsn_code_id)
        if hsn and product.gst_rate_id != hsn.gst_rate_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Product '{product.name}' has an HSN/GST rate mismatch. Correct the product master link.",
            )


def prepare_purchase_order(
    db: Session,
    payload: PurchaseOrderCreate,
    purchase: Purchase | None = None,
) -> Purchase:
    validate_purchase_supplier(db, payload.supplier_id)
    warehouse = (
        get_active_warehouse(db, payload.warehouse_id)
        if payload.warehouse_id is not None
        else get_default_warehouse(db)
    )

    products: dict[int, Product] = {}
    items: list[PurchaseItem] = []
    subtotal = Decimal("0.00")
    total_discount = Decimal("0.00")
    calculated_tax = Decimal("0.00")

    for entry in payload.items:
        product = products.get(entry.product_id)
        if product is None:
            product = db.get(Product, entry.product_id)
            if product is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Product {entry.product_id} does not exist.",
                )
            validate_product_for_purchase(db, product)
            products[entry.product_id] = product

        if entry.expiry_date <= date.today():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Batch '{entry.batch_number}' is expired or expires today.",
            )
        if entry.expiry_date < payload.purchase_date:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Batch '{entry.batch_number}' expires before the purchase date.",
            )
        if entry.manufacture_date and entry.manufacture_date > payload.purchase_date:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Batch '{entry.batch_number}' manufacture date is after the purchase date.",
            )

        mrp = entry.mrp if entry.mrp is not None else product.mrp
        existing_batch = db.scalar(
            select(MedicineBatch).where(
                MedicineBatch.product_id == entry.product_id,
                MedicineBatch.batch_number == entry.batch_number,
            )
        )
        if existing_batch is not None:
            existing_mrp = existing_batch.mrp or product.mrp
            if (
                existing_batch.expiry_date != entry.expiry_date
                or existing_batch.manufacture_date != entry.manufacture_date
                or existing_batch.purchase_price != entry.unit_cost
                or existing_batch.selling_price != entry.selling_price
                or existing_mrp != mrp
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Batch '{entry.batch_number}' already exists with different batch details.",
                )

        gross = _money(entry.quantity * entry.unit_cost)
        taxable = _money(gross - entry.discount_amount)
        cgst = Decimal("0.00")
        sgst = Decimal("0.00")
        igst = Decimal("0.00")
        rate_id = entry.gst_rate_id or product.gst_rate_id
        rate = db.get(GstRate, rate_id) if rate_id is not None else None
        if rate_id is not None and (rate is None or not rate.is_active):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"GST rate {rate_id} does not exist or is inactive.",
            )

        hsn = db.get(HsnCode, product.hsn_code_id) if product.hsn_code_id else None
        if hsn is not None and rate_id != hsn.gst_rate_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"GST rate does not match product '{product.name}' HSN code.",
            )
        if rate is not None:
            tax_master = hsn if hsn is not None else rate
            if payload.is_interstate:
                igst = _money(taxable * tax_master.igst_percentage / Decimal("100"))
            else:
                cgst = _money(taxable * tax_master.cgst_percentage / Decimal("100"))
                sgst = _money(taxable * tax_master.sgst_percentage / Decimal("100"))

        line_tax = cgst + sgst + igst
        subtotal += taxable
        total_discount += entry.discount_amount
        calculated_tax += line_tax
        items.append(
            PurchaseItem(
                product_id=entry.product_id,
                batch_number=entry.batch_number,
                manufacture_date=entry.manufacture_date,
                expiry_date=entry.expiry_date,
                quantity=entry.quantity,
                free_quantity=entry.free_quantity,
                unit_cost=entry.unit_cost,
                mrp=mrp,
                selling_price=entry.selling_price,
                discount_amount=entry.discount_amount,
                gst_rate_id=rate_id,
                taxable_amount=taxable,
                cgst_amount=cgst,
                sgst_amount=sgst,
                igst_amount=igst,
                line_total=taxable,
            )
        )

    subtotal = _money(subtotal)
    total_discount = _money(total_discount)
    tax_amount = _money(calculated_tax + payload.tax_amount)
    if purchase is None:
        purchase = Purchase(status="draft")
    purchase.supplier_id = payload.supplier_id
    purchase.warehouse_id = warehouse.id
    purchase.invoice_number = payload.invoice_number
    purchase.purchase_date = payload.purchase_date
    purchase.subtotal = subtotal
    purchase.discount_amount = total_discount
    purchase.tax_amount = tax_amount
    purchase.total_amount = subtotal + tax_amount
    purchase.is_interstate = payload.is_interstate
    purchase.notes = payload.notes
    purchase.items = items
    return purchase


def receive_purchase_order_inventory(
    db: Session, purchase: Purchase, *, actor_user_id: int | None = None
) -> None:
    if purchase.status != "draft":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Only draft purchase orders can be received; "
                f"current status is '{purchase.status}'."
            ),
        )

    for item in purchase.items:
        if not item.batch_number or item.expiry_date is None or item.selling_price is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Purchase item {item.id} is missing batch details.",
            )
        if item.expiry_date <= date.today():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Batch '{item.batch_number}' is expired or expires today.",
            )

        batch = db.scalar(
            select(MedicineBatch)
            .where(
                MedicineBatch.product_id == item.product_id,
                MedicineBatch.batch_number == item.batch_number,
            )
            .with_for_update()
        )
        if batch is None:
            batch = MedicineBatch(
                product_id=item.product_id,
                batch_number=item.batch_number,
                manufacture_date=item.manufacture_date,
                expiry_date=item.expiry_date,
                quantity_received=item.quantity + item.free_quantity,
                quantity_on_hand=0,
                purchase_price=item.unit_cost,
                mrp=item.mrp if item.mrp is not None else item.product.mrp,
                selling_price=item.selling_price,
            )
            db.add(batch)
            db.flush()
        else:
            expected_mrp = item.mrp if item.mrp is not None else item.product.mrp
            if (
                batch.expiry_date != item.expiry_date
                or batch.manufacture_date != item.manufacture_date
                or batch.purchase_price != item.unit_cost
                or batch.selling_price != item.selling_price
                or (batch.mrp and batch.mrp != expected_mrp)
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Batch '{item.batch_number}' already exists "
                        "with different batch details."
                    ),
                )
            if not batch.mrp:
                batch.mrp = expected_mrp
            batch.quantity_received += item.quantity + item.free_quantity

        item.batch_id = batch.id
        received_quantity = item.quantity + item.free_quantity
        previous_quantity = batch.quantity_on_hand
        adjust_warehouse_stock(
            db,
            warehouse_id=purchase.warehouse_id,
            batch=batch,
            quantity_delta=received_quantity,
        )
        db.add(
            StockTransaction(
                product_id=item.product_id,
                batch_id=batch.id,
                warehouse_id=purchase.warehouse_id,
                transaction_type="purchase",
                quantity=received_quantity,
                actor_user_id=actor_user_id,
                previous_quantity=previous_quantity,
                new_quantity=batch.quantity_on_hand,
                reference_type="purchase",
                reference_id=purchase.id,
            )
        )

    purchase.status = "received"


def cancel_purchase_order_inventory(
    db: Session,
    purchase: Purchase,
    *,
    actor_user_id: int | None = None,
) -> None:
    if purchase.status not in {"draft", "received"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Only draft or received purchase orders can be cancelled; "
                f"current status is '{purchase.status}'."
            ),
        )

    if purchase.status == "received":
        batch_ids = sorted(
            {item.batch_id for item in purchase.items if item.batch_id is not None}
        )
        batches = db.scalars(
            select(MedicineBatch)
            .where(MedicineBatch.id.in_(batch_ids))
            .order_by(MedicineBatch.id)
            .with_for_update()
        ).all()
        batches_by_id = {batch.id: batch for batch in batches}

        for item in purchase.items:
            batch = batches_by_id.get(item.batch_id)
            if batch is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Received purchase item {item.id} has no matching batch.",
                )
            quantity = item.quantity + item.free_quantity
            if batch.quantity_received < quantity:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Batch '{batch.batch_number}' received quantity cannot be reversed.",
                )
            stock = get_warehouse_stock(
                db,
                warehouse_id=purchase.warehouse_id,
                batch_id=batch.id,
                lock=True,
            )
            available = (
                stock.quantity_on_hand - stock.quantity_reserved
                if stock is not None
                else Decimal("0")
            )
            if available < quantity:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Purchase cannot be cancelled because batch "
                        f"'{batch.batch_number}' has only {available} available."
                    ),
                )

            previous_quantity = batch.quantity_on_hand
            adjust_warehouse_stock(
                db,
                warehouse_id=purchase.warehouse_id,
                batch=batch,
                quantity_delta=-quantity,
            )
            batch.quantity_received -= quantity
            db.add(
                StockTransaction(
                    product_id=batch.product_id,
                    batch_id=batch.id,
                    warehouse_id=purchase.warehouse_id,
                    transaction_type="adjustment",
                    quantity=-quantity,
                    actor_user_id=actor_user_id,
                    previous_quantity=previous_quantity,
                    new_quantity=batch.quantity_on_hand,
                    reference_type="purchase_cancellation",
                    reference_id=purchase.id,
                    notes=f"Cancelled purchase item {item.id}.",
                )
            )

    purchase.status = "cancelled"
