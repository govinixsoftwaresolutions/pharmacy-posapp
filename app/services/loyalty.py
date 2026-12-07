from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import (
    Customer,
    LoyaltySetting,
    LoyaltyTransaction,
    Sale,
    SalesReturn,
    SalesReturnItem,
    SaleItem,
    Warehouse,
)
from app.models.accounts import User
from app.services.sales_payments import sale_transaction
from app.services.warehouse_stock import check_warehouse_access

ZERO = Decimal("0")
CENT = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def points_for(amount: Decimal, points_per_currency: Decimal) -> int:
    return int((max(amount, ZERO) * points_per_currency).to_integral_value(rounding=ROUND_FLOOR))


def get_setting(db: Session, warehouse_id: int) -> LoyaltySetting | None:
    return db.scalar(
        select(LoyaltySetting).where(LoyaltySetting.warehouse_id == warehouse_id)
    )


def apply_loyalty_quote(
    db: Session,
    *,
    warehouse_id: int,
    customer_id: int | None,
    redeem_points: int,
    eligible_amount: Decimal,
    total_amount: Decimal,
) -> dict:
    if redeem_points < 0:
        raise HTTPException(status_code=422, detail="Redeemed points cannot be negative.")
    setting = get_setting(db, warehouse_id)
    customer = db.get(Customer, customer_id) if customer_id is not None else None
    if customer_id is not None and (customer is None or not customer.is_active):
        raise HTTPException(status_code=404, detail="Active customer not found.")

    available_points = customer.loyalty_points if customer else 0
    if redeem_points:
        if customer is None:
            raise HTTPException(status_code=422, detail="Select a customer to redeem points.")
        if setting is None or not setting.is_enabled:
            raise HTTPException(status_code=409, detail="Loyalty points are not enabled for this branch.")
        if redeem_points > available_points:
            raise HTTPException(status_code=409, detail="Insufficient loyalty points balance.")

    redemption_value = (
        _money(Decimal(redeem_points) * setting.redemption_value)
        if setting is not None
        else ZERO
    )
    if redemption_value > total_amount:
        raise HTTPException(
            status_code=422,
            detail="Redeemed points cannot exceed the invoice total.",
        )
    enabled = setting is not None and setting.is_enabled and customer is not None
    estimated_earned = (
        points_for(max(eligible_amount - redemption_value, ZERO), setting.points_per_currency)
        if enabled
        else 0
    )
    return {
        "points_balance": available_points,
        "loyalty_enabled": bool(setting and setting.is_enabled),
        "points_redeemed": redeem_points,
        "redemption_amount": redemption_value,
        "points_earned": estimated_earned,
    }


def post_sale_loyalty(
    db: Session,
    sale: Sale,
    *,
    redeem_points: int,
    eligible_amount: Decimal,
    created_by: int | None = None,
) -> None:
    if sale.customer_id is None:
        return
    customer = db.scalar(
        select(Customer)
        .where(Customer.id == sale.customer_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if customer is None or not customer.is_active:
        raise HTTPException(status_code=404, detail="Active customer not found.")
    setting = get_setting(db, sale.warehouse_id)
    if redeem_points:
        if setting is None or not setting.is_enabled:
            raise HTTPException(status_code=409, detail="Loyalty points are not enabled for this branch.")
        if customer.loyalty_points < redeem_points:
            raise HTTPException(status_code=409, detail="Insufficient loyalty points balance.")
        customer.loyalty_points -= redeem_points
        sale.loyalty_redeemed_points = redeem_points
        db.add(
            LoyaltyTransaction(
                customer_id=customer.id,
                warehouse_id=sale.warehouse_id,
                sale_id=sale.id,
                transaction_type="REDEEM",
                points_delta=-redeem_points,
                reference_key=f"sale:{sale.id}:redeem",
                description=f"Points redeemed on invoice {sale.sale_number}",
                created_by=created_by,
            )
        )
    if setting is not None:
        _award_sale_points(
            db,
            sale=sale,
            customer=customer,
            setting=setting,
            eligible_amount=eligible_amount,
            redeemed_points=redeem_points,
            created_by=created_by,
        )


def _award_sale_points(
    db: Session,
    *,
    sale: Sale,
    customer: Customer,
    setting: LoyaltySetting,
    eligible_amount: Decimal,
    redeemed_points: int,
    created_by: int | None = None,
) -> int:
    if (
        not setting.is_enabled
        or sale.status != "completed"
        or sale.paid_amount < sale.total_amount
    ):
        return 0
    reference_key = f"sale:{sale.id}:earn"
    existing = db.scalar(
        select(LoyaltyTransaction).where(
            LoyaltyTransaction.reference_key == reference_key
        )
    )
    if existing is not None:
        sale.loyalty_earned_points = existing.points_delta
        return existing.points_delta
    earned = points_for(
        max(
            eligible_amount
            - _money(Decimal(redeemed_points) * setting.redemption_value),
            ZERO,
        ),
        setting.points_per_currency,
    )
    sale.loyalty_earned_points = earned
    if earned:
        customer.loyalty_points += earned
        db.add(
            LoyaltyTransaction(
                customer_id=customer.id,
                warehouse_id=sale.warehouse_id,
                sale_id=sale.id,
                transaction_type="EARN",
                points_delta=earned,
                reference_key=reference_key,
                description=f"Points earned on paid invoice {sale.sale_number}",
                created_by=created_by,
            )
        )
    return earned


def redeem_sale_points(
    db: Session,
    *,
    sale_id: int,
    points: int,
    actor: User,
    customer_id: int | None = None,
    warehouse_id: int | None = None,
    description: str | None = None,
) -> dict:
    sale = db.scalar(
        select(Sale)
        .where(Sale.id == sale_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if sale is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    if sale.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Points can only be redeemed on a completed invoice "
                f"(current status: {sale.status})."
            ),
        )
    if sale.customer_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Points cannot be redeemed on an invoice without a customer.",
        )
    warehouse = db.get(Warehouse, sale.warehouse_id)
    if warehouse is None or not warehouse.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The invoice branch is not active.",
        )
    check_warehouse_access(db, actor, sale.warehouse_id, manage=True)
    if warehouse_id is not None:
        selected_warehouse = db.get(Warehouse, warehouse_id)
        if selected_warehouse is None or not selected_warehouse.is_active:
            raise HTTPException(status_code=404, detail="Active branch not found.")
        if sale.warehouse_id != warehouse_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invoice branch does not match the selected branch.",
            )
    if customer_id is not None:
        selected_customer = db.get(Customer, customer_id)
        if selected_customer is None or not selected_customer.is_active:
            raise HTTPException(status_code=404, detail="Active customer not found.")
        if sale.customer_id != customer_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invoice customer does not match the selected customer.",
            )
    if sale.loyalty_redeemed_points or db.scalar(
        select(LoyaltyTransaction.id).where(
            LoyaltyTransaction.sale_id == sale.id,
            LoyaltyTransaction.transaction_type == "REDEEM",
        )
    ) is not None:
        raise HTTPException(
            status_code=409, detail="Points have already been redeemed on this invoice."
        )
    if sale.unpaid_balance <= ZERO:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Points can only be redeemed on an invoice with an outstanding balance.",
        )

    customer = db.scalar(
        select(Customer)
        .where(Customer.id == sale.customer_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if customer is None or not customer.is_active:
        raise HTTPException(status_code=404, detail="Active customer not found.")
    setting = get_setting(db, sale.warehouse_id)
    if setting is None or not setting.is_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Loyalty points are not enabled for this branch.",
        )
    if points > customer.loyalty_points:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Insufficient loyalty points balance.",
        )

    redemption_value = _money(Decimal(points) * setting.redemption_value)
    if redemption_value > sale.unpaid_balance:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Redeemed points cannot exceed the unpaid invoice balance.",
        )

    previous_outstanding_balance = sale.unpaid_balance
    transaction = LoyaltyTransaction(
        customer_id=customer.id,
        warehouse_id=sale.warehouse_id,
        sale_id=sale.id,
        transaction_type="REDEEM",
        points_delta=-points,
        reference_key=f"sale:{sale.id}:redeem",
        description=description or f"Points redeemed on invoice {sale.sale_number}",
        created_by=actor.id,
    )
    with sale_transaction(db):
        balance_update = db.execute(
            update(Customer)
            .where(
                Customer.id == customer.id,
                Customer.loyalty_points >= points,
            )
            .values(loyalty_points=Customer.loyalty_points - points)
            .execution_options(synchronize_session=False)
        )
        if balance_update.rowcount != 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Insufficient loyalty points balance.",
            )
        db.refresh(customer)
        sale.loyalty_redeemed_points = points
        sale.total_amount = _money(sale.total_amount - redemption_value)
        sale.bill_discount_amount = _money(
            sale.bill_discount_amount + redemption_value
        )
        db.add(transaction)
    updated_outstanding_balance = sale.unpaid_balance
    return {
        "success": True,
        "sale_id": sale.id,
        "customer_id": customer.id,
        "points_redeemed": points,
        "redemption_value_per_point": setting.redemption_value,
        "redemption_amount": redemption_value,
        "discount_amount": redemption_value,
        "previous_outstanding_balance": previous_outstanding_balance,
        "updated_outstanding_balance": updated_outstanding_balance,
        "remaining_loyalty_points": customer.loyalty_points,
        "points_balance": customer.loyalty_points,
        "available_points": customer.loyalty_points,
        "invoice_total": sale.total_amount,
        "remaining_invoice_balance": updated_outstanding_balance,
        "unpaid_balance": updated_outstanding_balance,
        "points_earned": 0,
        "transaction": transaction,
    }


def _record_reversal(
    db: Session,
    *,
    sale: Sale,
    customer: Customer,
    points_delta: int,
    reference_key: str,
    return_id: int | None = None,
    description: str,
    created_by: int | None = None,
) -> None:
    if points_delta == 0:
        return
    if db.scalar(
        select(LoyaltyTransaction.id).where(
            LoyaltyTransaction.reference_key == reference_key
        )
    ):
        return
    customer.loyalty_points += points_delta
    if customer.loyalty_points < 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Reversing earned points would make the customer balance negative.",
        )
    db.add(
        LoyaltyTransaction(
            customer_id=customer.id,
            warehouse_id=sale.warehouse_id,
            sale_id=sale.id,
            sales_return_id=return_id,
            transaction_type="REVERSAL",
            points_delta=points_delta,
            reference_key=reference_key,
            description=description,
            created_by=created_by,
        )
    )


def reverse_sale_loyalty(
    db: Session,
    sale: Sale,
    *,
    reason: str,
    sales_return: SalesReturn | None = None,
    created_by: int | None = None,
) -> None:
    if sale.customer_id is None:
        return
    customer = db.scalar(
        select(Customer)
        .where(Customer.id == sale.customer_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if customer is None:
        raise HTTPException(status_code=404, detail="Sale customer not found.")

    if sales_return is None:
        earn_reversed = db.scalar(
            select(func.coalesce(func.sum(-LoyaltyTransaction.points_delta), 0)).where(
                LoyaltyTransaction.sale_id == sale.id,
                LoyaltyTransaction.transaction_type == "REVERSAL",
                LoyaltyTransaction.points_delta < 0,
            )
        ) or 0
        redeem_restored = db.scalar(
            select(func.coalesce(func.sum(LoyaltyTransaction.points_delta), 0)).where(
                LoyaltyTransaction.sale_id == sale.id,
                LoyaltyTransaction.transaction_type == "REVERSAL",
                LoyaltyTransaction.points_delta > 0,
            )
        ) or 0
        to_restore = max(sale.loyalty_redeemed_points - int(redeem_restored), 0)
        _record_reversal(
            db, sale=sale, customer=customer,
            points_delta=to_restore, reference_key=f"sale:{sale.id}:cancel:redeem",
            description=f"Redeemed points restored on cancellation: {reason}",
            created_by=created_by,
        )
        to_reverse = max(sale.loyalty_earned_points - int(earn_reversed), 0)
        if to_reverse > customer.loyalty_points:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "The customer has spent earned points from this invoice; "
                    "cancellation cannot proceed without creating a negative balance."
                ),
            )
        _record_reversal(
            db, sale=sale, customer=customer,
            points_delta=-to_reverse, reference_key=f"sale:{sale.id}:cancel:earn",
            description=f"Earned points reversed on cancellation: {reason}",
            created_by=created_by,
        )
        return

    returned_eligible = db.scalar(
        select(
            func.coalesce(
                func.sum(
                    SaleItem.taxable_amount
                    * SalesReturnItem.quantity
                    / SaleItem.quantity
                ),
                0,
            )
        )
        .join(SalesReturnItem, SalesReturnItem.sale_item_id == SaleItem.id)
        .join(SalesReturn, SalesReturn.id == SalesReturnItem.sales_return_id)
        .where(SalesReturn.sale_id == sale.id)
    ) or ZERO
    if sale.taxable_amount <= ZERO:
        return
    ratio = min(Decimal(returned_eligible) / sale.taxable_amount, Decimal("1"))
    target_earn_reverse = (
        sale.loyalty_earned_points
        if ratio == 1
        else int((sale.loyalty_earned_points * ratio).to_integral_value(rounding=ROUND_FLOOR))
    )
    target_redeem_restore = (
        sale.loyalty_redeemed_points
        if ratio == 1
        else int((sale.loyalty_redeemed_points * ratio).to_integral_value(rounding=ROUND_FLOOR))
    )
    reversed_earned = int(
        db.scalar(
            select(func.coalesce(func.sum(-LoyaltyTransaction.points_delta), 0)).where(
                LoyaltyTransaction.sale_id == sale.id,
                LoyaltyTransaction.transaction_type == "REVERSAL",
                LoyaltyTransaction.points_delta < 0,
            )
        ) or 0
    )
    restored_redeemed = int(
        db.scalar(
            select(func.coalesce(func.sum(LoyaltyTransaction.points_delta), 0)).where(
                LoyaltyTransaction.sale_id == sale.id,
                LoyaltyTransaction.transaction_type == "REVERSAL",
                LoyaltyTransaction.points_delta > 0,
            )
        ) or 0
    )
    return_key = f"return:{sales_return.id}"
    restore = max(target_redeem_restore - restored_redeemed, 0)
    _record_reversal(
        db, sale=sale, customer=customer,
        points_delta=restore, reference_key=f"{return_key}:redeem",
        return_id=sales_return.id, description="Redeemed points restored for returned items",
        created_by=created_by,
    )
    reverse = max(target_earn_reverse - reversed_earned, 0)
    if reverse > customer.loyalty_points:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The customer has spent earned points from this invoice; "
                "the return cannot proceed without creating a negative balance."
            ),
        )
    _record_reversal(
        db, sale=sale, customer=customer,
        points_delta=-reverse, reference_key=f"{return_key}:earn",
        return_id=sales_return.id, description="Earned points reversed for returned items",
        created_by=created_by,
    )
