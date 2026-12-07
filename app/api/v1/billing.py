import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.database import get_db
from app.core.security import get_optional_current_user
from app.models import (
    Customer,
    MedicineBatch,
    Manufacturer,
    Payment,
    Product,
    Sale,
    SaleItem,
    SaleItemTax,
    StockTransaction,
    WarehouseStock,
)
from app.models.accounts import User
from app.schemas.product_management import (
    BillingBatchRead,
    BillingCalculateInput,
    BillingCalculationRead,
    BillingSaleCreate,
)
from app.schemas.payment import PaymentMode
from app.schemas.transactions import SaleCancellationInput, SaleRead
from app.services.billing import calculate_bill, money
from app.services.loyalty import apply_loyalty_quote, post_sale_loyalty, reverse_sale_loyalty
from app.services.sales_payments import add_sale_payment, sale_transaction
from app.services.warehouse_stock import (
    adjust_warehouse_stock,
    get_active_warehouse,
    get_default_warehouse,
)

router = APIRouter(prefix="/billing", tags=["Billing"])
NEAR_EXPIRY_DAYS = 90


def _sale_query():
    return select(Sale).options(
        selectinload(Sale.customer),
        selectinload(Sale.items).selectinload(SaleItem.product),
        selectinload(Sale.items).selectinload(SaleItem.batch),
        selectinload(Sale.items).selectinload(SaleItem.taxes),
        selectinload(Sale.items).selectinload(SaleItem.returns),
        selectinload(Sale.payments),
    )


def _response(calculation: dict, loyalty_quote: dict | None = None) -> dict:
    item_fields = (
        "product_id",
        "product_name",
        "product_image_path",
        "batch_id",
        "batch_number",
        "expiry_date",
        "available_stock",
        "quantity",
        "mrp",
        "selling_price",
        "unit_price",
        "gross_amount",
        "discount_percentage",
        "discount_amount",
        "discount",
        "taxable_amount",
        "rate",
        "gst_percentage",
        "cgst_rate",
        "sgst_rate",
        "cgst_amount",
        "sgst_amount",
        "igst_amount",
        "tax_amount",
        "total_amount",
        "hsn_code",
    )
    response = {
        "items": [
            {key: row[key] for key in item_fields}
            for row in calculation["items"]
        ],
        "subtotal": calculation["subtotal"],
        "discount_amount": calculation["discount_amount"],
        "bill_discount_amount": calculation["bill_discount_amount"],
        "taxable_amount": calculation["taxable_amount"],
        "cgst_amount": calculation["cgst_amount"],
        "sgst_amount": calculation["sgst_amount"],
        "igst_amount": calculation["igst_amount"],
        "tax_amount": calculation["tax_amount"],
        "round_off": calculation["round_off"],
        "total_amount": calculation["total_amount"],
        "grand_total": calculation["grand_total"],
        "amount_received": Decimal("0.00"),
        "balance_amount": calculation["total_amount"],
        "unpaid_balance": calculation["total_amount"],
        "warehouse_id": calculation["warehouse_id"],
    }
    if loyalty_quote is not None:
        response.update(loyalty_quote)
        response["bill_discount_amount"] = money(
            calculation["bill_discount_amount"] + loyalty_quote["redemption_amount"]
        )
        response["total_amount"] = money(
            calculation["total_amount"] - loyalty_quote["redemption_amount"]
        )
        response["grand_total"] = response["total_amount"]
        response["balance_amount"] = response["total_amount"]
        response["unpaid_balance"] = response["total_amount"]
    return response


def _payload_fingerprint(payload: BillingSaleCreate) -> str:
    serialized = json.dumps(
        payload.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _idempotent_sale(
    db: Session, key: str | None, fingerprint: str
) -> Sale | None:
    if key is None:
        return None
    sale = db.scalar(_sale_query().where(Sale.idempotency_key == key))
    if sale is None:
        return None
    if sale.idempotency_fingerprint != fingerprint:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotency-Key was already used with a different request.",
            headers={"X-Error-Code": "idempotency_conflict"},
        )
    return sale


@router.post(
    "/calculate",
    response_model=BillingCalculationRead,
    summary="Calculate pharmacy invoice",
    description=(
        "Calculate current batch prices, item and invoice discounts, GST, "
        "round-off, and FEFO allocations without changing stock."
    ),
)
def calculate_billing(
    payload: BillingCalculateInput, db: Session = Depends(get_db)
):
    calculation = calculate_bill(db, payload)
    loyalty_quote = apply_loyalty_quote(
        db,
        warehouse_id=calculation["warehouse_id"],
        customer_id=payload.customer_id,
        redeem_points=payload.redeem_points,
        eligible_amount=calculation["taxable_amount"],
        total_amount=calculation["total_amount"],
    )
    return _response(calculation, loyalty_quote)


@router.post(
    "/sales",
    response_model=SaleRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create pharmacy invoice",
    description=(
        "Recalculate and finalize the sale inside a stock transaction. "
        "Pass an Idempotency-Key header to make checkout retries safe."
    ),
)
def create_billing_sale(
    payload: BillingSaleCreate,
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        description="Optional unique key reused unchanged when retrying the same checkout.",
    ),
    db: Session = Depends(get_db),
    actor: User | None = Depends(get_optional_current_user),
):
    if idempotency_key is not None:
        idempotency_key = idempotency_key.strip()
        if not idempotency_key or len(idempotency_key) > 255:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Idempotency-Key must contain 1 to 255 characters.",
            )
    fingerprint = _payload_fingerprint(payload)
    existing = _idempotent_sale(db, idempotency_key, fingerprint)
    if existing is not None:
        return existing

    if payload.customer_id is not None:
        customer = db.get(Customer, payload.customer_id)
        if customer is None or not customer.is_active:
            raise HTTPException(
                status_code=404, detail=f"Active customer {payload.customer_id} not found."
            )

    try:
        calculation = calculate_bill(db, payload, lock_batches=True)
    except HTTPException as exc:
        if exc.status_code != status.HTTP_409_CONFLICT or idempotency_key is None:
            raise
        db.rollback()
        existing = _idempotent_sale(db, idempotency_key, fingerprint)
        if existing is not None:
            return existing
        raise
    existing = _idempotent_sale(db, idempotency_key, fingerprint)
    if existing is not None:
        return existing
    loyalty_quote = apply_loyalty_quote(
        db,
        warehouse_id=calculation["warehouse_id"],
        customer_id=payload.customer_id,
        redeem_points=payload.redeem_points,
        eligible_amount=calculation["taxable_amount"],
        total_amount=calculation["total_amount"],
    )
    calculation["bill_discount_amount"] = money(
        calculation["bill_discount_amount"] + loyalty_quote["redemption_amount"]
    )
    calculation["total_amount"] = money(
        calculation["total_amount"] - loyalty_quote["redemption_amount"]
    )
    calculation["grand_total"] = calculation["total_amount"]
    if (
        payload.total_amount is not None
        and money(payload.total_amount) != calculation["total_amount"]
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="total_amount does not match the amount calculated from sale items.",
        )
    amount_paid = money(
        sum((payment.amount for payment in payload.payments), Decimal("0"))
        if payload.payments
        else payload.amount_paid
    )
    payment_mode = payload.payment_mode
    if payload.payments and len({payment.payment_method for payment in payload.payments}) == 1:
        payment_mode = payload.payments[0].payment_method

    sale = Sale(
        sale_number=payload.sale_number or f"SALE-{uuid4().hex[:16].upper()}",
        customer_id=payload.customer_id,
        warehouse_id=calculation["warehouse_id"],
        sale_date=payload.sale_date,
        patient_name=payload.patient_name,
        doctor_name=payload.doctor_name,
        prescription_number=payload.prescription_number,
        status="completed",
        subtotal=calculation["subtotal"],
        discount_amount=calculation["discount_amount"],
        bill_discount_amount=calculation["bill_discount_amount"],
        tax_amount=calculation["tax_amount"],
        taxable_amount=calculation["taxable_amount"],
        cgst_amount=calculation["cgst_amount"],
        sgst_amount=calculation["sgst_amount"],
        igst_amount=calculation["igst_amount"],
        round_off=calculation["round_off"],
        total_amount=calculation["total_amount"],
        amount_paid=amount_paid,
        loyalty_redeemed_points=payload.redeem_points,
        payment_mode=payment_mode.value,
        is_interstate=payload.is_interstate,
        prices_include_tax=payload.prices_include_tax,
        idempotency_key=idempotency_key,
        idempotency_fingerprint=fingerprint if idempotency_key else None,
        notes=payload.notes,
    )
    try:
        with sale_transaction(db):
            db.add(sale)
            db.flush()

            for row in calculation["items"]:
                batch: MedicineBatch = row["batch"]
                previous_quantity = batch.quantity_on_hand
                adjust_warehouse_stock(
                    db,
                    warehouse_id=calculation["warehouse_id"],
                    batch=batch,
                    quantity_delta=-row["quantity"],
                )
                item = SaleItem(
                    product_id=row["product_id"],
                    batch_id=batch.id,
                    quantity=row["quantity"],
                    mrp=row["mrp"],
                    unit_price=row["unit_price"],
                    line_total=row["total_amount"],
                    discount_amount=row["discount_amount"],
                    taxable_amount=row["taxable_amount"],
                    tax_amount=row["tax_amount"],
                )
                item.taxes.append(
                    SaleItemTax(
                        hsn_code=row["hsn_code"],
                        gst_rate=row["rate"],
                        cgst_percentage=row["cgst_rate"],
                        sgst_percentage=row["sgst_rate"],
                        igst_percentage=row["rate"],
                        taxable_amount=row["taxable_amount"],
                        cgst_amount=row["cgst_amount"],
                        sgst_amount=row["sgst_amount"],
                        igst_amount=row["igst_amount"],
                    )
                )
                sale.items.append(item)
                db.add(
                    StockTransaction(
                        product_id=row["product_id"],
                        batch_id=batch.id,
                        warehouse_id=calculation["warehouse_id"],
                        transaction_type="sale",
                        quantity=-row["quantity"],
                        previous_quantity=previous_quantity,
                        new_quantity=batch.quantity_on_hand,
                        reference_type="sale",
                        reference_id=sale.id,
                    )
                )

            if payload.payments:
                db.add_all(
                    [
                        Payment(
                            sale_id=sale.id,
                            amount=payment.amount,
                            payment_method=payment.payment_method.value.lower(),
                            reference_number=payment.reference_number,
                            notes=payment.notes or payload.payment_notes or payload.notes,
                        )
                        for payment in payload.payments
                    ]
                )
            else:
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
                redeem_points=payload.redeem_points,
                eligible_amount=calculation["taxable_amount"],
                created_by=actor.id if actor else None,
            )
    except HTTPException as exc:
        if exc.status_code != status.HTTP_409_CONFLICT or idempotency_key is None:
            raise
        existing = _idempotent_sale(db, idempotency_key, fingerprint)
        if existing is not None:
            return existing
        raise
    return db.scalar(_sale_query().where(Sale.id == sale.id))


@router.get(
    "/sales/{sale_id}",
    response_model=SaleRead,
    summary="Get pharmacy invoice",
    description="Retrieve an existing invoice and its customer, tax, batch, and payment details.",
)
def get_billing_sale(sale_id: int, db: Session = Depends(get_db)):
    sale = db.scalar(_sale_query().where(Sale.id == sale_id))
    if sale is None:
        raise HTTPException(status_code=404, detail=f"Sale {sale_id} not found.")
    return sale


@router.post(
    "/sales/{sale_id}/cancel",
    response_model=SaleRead,
    summary="Cancel pharmacy invoice",
    description=(
        "Void a completed invoice, preserve payment history, and restore only "
        "sold units not already returned."
    ),
)
def cancel_billing_sale(
    sale_id: int,
    payload: SaleCancellationInput,
    db: Session = Depends(get_db),
    actor: User | None = Depends(get_optional_current_user),
):
    sale = db.scalar(_sale_query().where(Sale.id == sale_id).with_for_update())
    if sale is None:
        raise HTTPException(status_code=404, detail=f"Sale {sale_id} not found.")
    if sale.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only completed sales can be cancelled; current status is '{sale.status}'.",
        )

    batch_ids = sorted({item.batch_id for item in sale.items})
    batches = db.scalars(
        select(MedicineBatch)
        .where(MedicineBatch.id.in_(batch_ids))
        .order_by(MedicineBatch.id)
        .with_for_update()
    ).all()
    batches_by_id = {batch.id: batch for batch in batches}
    for item in sale.items:
        if item.batch_id not in batches_by_id:
            raise HTTPException(
                status_code=404, detail=f"Batch {item.batch_id} not found."
            )

    with sale_transaction(db):
        sale.status = "voided"
        sale.cancelled_at = datetime.now(timezone.utc)
        sale.cancellation_reason = payload.reason
        sale.refund_status = "pending" if sale.paid_amount > 0 else "not_refunded"
        sale.notes = "\n".join(
            part
            for part in (
                sale.notes,
                f"Cancellation reason: {payload.reason}",
            )
            if part
        )
        for item in sale.items:
            quantity_to_restore = max(
                item.quantity - item.returned_quantity, Decimal("0")
            )
            if quantity_to_restore == 0:
                continue
            batch = batches_by_id[item.batch_id]
            previous_quantity = batch.quantity_on_hand
            adjust_warehouse_stock(
                db,
                warehouse_id=sale.warehouse_id,
                batch=batch,
                quantity_delta=quantity_to_restore,
            )
            db.add(
                StockTransaction(
                    product_id=item.product_id,
                    batch_id=batch.id,
                    warehouse_id=sale.warehouse_id,
                    transaction_type="return",
                    quantity=quantity_to_restore,
                    previous_quantity=previous_quantity,
                    new_quantity=batch.quantity_on_hand,
                    reference_type="sale_cancellation",
                    reference_id=sale.id,
                    notes=payload.reason,
                )
            )
        reverse_sale_loyalty(
            db,
            sale,
            reason=payload.reason,
            created_by=actor.id if actor else None,
        )
    return db.scalar(_sale_query().where(Sale.id == sale.id))


@router.get(
    "/products/{product_id}/batches",
    response_model=list[BillingBatchRead],
    summary="List billing batches for product",
    description=(
        "Return the product's batches in FEFO order. Purchase costs are not "
        "included in the billing response."
    ),
)
def list_product_billing_batches(
    product_id: int,
    warehouse_id: int | None = Query(default=None, gt=0),
    available_only: bool = Query(default=True),
    include_expired: bool = Query(default=False),
    include_out_of_stock: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    warehouse = (
        get_active_warehouse(db, warehouse_id)
        if warehouse_id is not None
        else get_default_warehouse(db)
    )
    product = db.scalar(
        select(Product)
        .options(selectinload(Product.hsn_code), selectinload(Product.gst_rate))
        .where(Product.id == product_id, Product.is_active.is_(True))
    )
    if product is None:
        raise HTTPException(status_code=404, detail="Active product not found.")

    query = (
        select(
            MedicineBatch,
            WarehouseStock.quantity_on_hand,
            WarehouseStock.quantity_reserved,
        )
        .outerjoin(
            WarehouseStock,
            (WarehouseStock.batch_id == MedicineBatch.id)
            & (WarehouseStock.warehouse_id == warehouse.id),
        )
        .where(MedicineBatch.product_id == product_id)
    )
    if available_only and not include_out_of_stock:
        query = query.where(
            WarehouseStock.quantity_on_hand > WarehouseStock.quantity_reserved
        )
    if not include_expired:
        query = query.where(MedicineBatch.expiry_date > date.today())
    batch_rows = db.execute(
        query.order_by(MedicineBatch.expiry_date, MedicineBatch.id)
    ).all()
    today = date.today()
    near_expiry_date = today + timedelta(days=NEAR_EXPIRY_DAYS)
    hsn = product.hsn_code
    gst_rate = product.gst_rate
    gst_percentage = (
        hsn.igst_percentage
        if hsn is not None
        else (
            gst_rate.igst_percentage
            if gst_rate is not None
            else product.gst_percentage
        )
    )
    manufacturer = (
        db.get(Manufacturer, product.manufacturer_id)
        if product.manufacturer_id is not None
        else None
    )

    return [
        {
            "id": batch.id,
            "batch_id": batch.id,
            "product_id": product.id,
            "product_name": product.name,
            "batch_number": batch.batch_number,
            "expiry_date": batch.expiry_date,
            "warehouse_id": warehouse.id,
            "available_stock": (quantity or Decimal("0")) - (reserved or Decimal("0")),
            "available_quantity": (quantity or Decimal("0")) - (reserved or Decimal("0")),
            "mrp": product.mrp or batch.selling_price,
            "selling_price": batch.selling_price,
            "gst_percentage": gst_percentage,
            "discount": Decimal("0.00"),
            "manufacturer": manufacturer.name if manufacturer else product.manufacturer,
            "stock_status": (
                "expired"
                if batch.expiry_date <= today
                else (
                    "out_of_stock"
                    if (quantity or Decimal("0")) - (reserved or Decimal("0")) <= 0
                    else (
                        "near_expiry"
                        if batch.expiry_date <= near_expiry_date
                        else "in_stock"
                    )
                )
            ),
            "is_near_expiry": today < batch.expiry_date <= near_expiry_date,
        }
        for batch, quantity, reserved in batch_rows
    ]
