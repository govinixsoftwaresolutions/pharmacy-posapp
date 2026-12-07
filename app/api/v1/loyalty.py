from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_permission
from app.models import Customer, LoyaltySetting, LoyaltyTransaction, Warehouse
from app.models.accounts import User
from app.schemas.loyalty import (
    LoyaltyCustomerRead,
    LoyaltyCustomerSummary,
    LoyaltyRedemptionRead,
    LoyaltyRedemptionRequest,
    LoyaltyReportSummary,
    LoyaltySettingRead,
    LoyaltySettingUpdate,
    LoyaltyTransactionRead,
    LoyaltyTransactionType,
)
from app.services.sales_payments import sale_transaction
from app.services.loyalty import redeem_sale_points
from app.services.warehouse_stock import get_default_warehouse

router = APIRouter(prefix="/loyalty", tags=["Customer loyalty"])
loyalty_view = require_permission("loyalty.view")
loyalty_manage = require_permission("loyalty.manage")


def _warehouse_id(db: Session, warehouse_id: int | None) -> int:
    if warehouse_id is None:
        return get_default_warehouse(db).id
    warehouse = db.get(Warehouse, warehouse_id)
    if warehouse is None or not warehouse.is_active:
        raise HTTPException(status_code=404, detail="Active branch not found.")
    return warehouse.id


@router.get(
    "/settings",
    response_model=LoyaltySettingRead,
    summary="Get branch loyalty settings",
    description=(
        "Returns the selected branch's loyalty rules. Branches without saved "
        "settings default to disabled, 0.01 points per currency unit, and "
        "1 currency unit per point."
    ),
)
def get_loyalty_settings(
    warehouse_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    _actor: User = Depends(loyalty_view),
):
    branch_id = _warehouse_id(db, warehouse_id)
    setting = db.scalar(
        select(LoyaltySetting).where(LoyaltySetting.warehouse_id == branch_id)
    )
    if setting is not None:
        return setting
    return {
        "warehouse_id": branch_id,
        "is_enabled": False,
        "points_per_currency": Decimal("0.0100"),
        "redemption_value": Decimal("1.0000"),
        "updated_at": None,
    }


@router.put(
    "/settings",
    response_model=LoyaltySettingRead,
    summary="Configure branch loyalty settings",
    description=(
        "Create or update the loyalty program for a branch. points_per_currency "
        "is earned points per eligible currency unit; redemption_value is "
        "currency units per point."
    ),
)
def update_loyalty_settings(
    payload: LoyaltySettingUpdate,
    warehouse_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    _actor: User = Depends(loyalty_manage),
):
    branch_id = _warehouse_id(db, warehouse_id)
    setting = db.scalar(
        select(LoyaltySetting)
        .where(LoyaltySetting.warehouse_id == branch_id)
        .with_for_update()
    )
    with sale_transaction(db):
        if setting is None:
            setting = LoyaltySetting(warehouse_id=branch_id)
            db.add(setting)
        setting.is_enabled = payload.is_enabled
        setting.points_per_currency = payload.points_per_currency
        setting.redemption_value = payload.redemption_value
    return db.scalar(
        select(LoyaltySetting).where(LoyaltySetting.warehouse_id == branch_id)
    )


@router.get(
    "/customers/lookup",
    response_model=LoyaltyCustomerSummary,
    summary="Find a loyalty customer by mobile number",
)
def get_customer_by_mobile(
    mobile_number: str = Query(min_length=1, max_length=32),
    warehouse_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    _actor: User = Depends(loyalty_view),
):
    if warehouse_id is not None:
        _warehouse_id(db, warehouse_id)
    mobile = "".join(character for character in mobile_number if character.isdigit())
    if not mobile:
        raise HTTPException(status_code=422, detail="A valid mobile number is required.")
    customer = db.scalar(
        select(Customer).where(
            Customer.is_active.is_(True),
            (Customer.mobile_number == mobile) | (Customer.phone == mobile),
        )
    )
    if customer is None:
        raise HTTPException(status_code=404, detail="Active customer not found.")
    history = db.scalars(
        select(LoyaltyTransaction)
        .where(LoyaltyTransaction.customer_id == customer.id)
        .order_by(LoyaltyTransaction.created_at.desc(), LoyaltyTransaction.id.desc())
        .limit(100)
    ).all()
    return LoyaltyCustomerSummary(
        customer_id=customer.id,
        customer_name=customer.display_name,
        mobile_number=customer.mobile_number or customer.phone,
        points_balance=customer.loyalty_points,
        transactions=history,
    )


@router.get(
    "/customers/{customer_id}/summary",
    response_model=LoyaltyCustomerSummary,
    summary="Get customer loyalty balance and history",
)
def get_customer_loyalty_summary(
    customer_id: int,
    warehouse_id: int | None = Query(default=None, gt=0),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _actor: User = Depends(loyalty_view),
):
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    query = select(LoyaltyTransaction).where(
        LoyaltyTransaction.customer_id == customer_id
    )
    if warehouse_id is not None:
        query = query.where(
            LoyaltyTransaction.warehouse_id == _warehouse_id(db, warehouse_id)
        )
    transactions = db.scalars(
        query.order_by(
            LoyaltyTransaction.created_at.desc(), LoyaltyTransaction.id.desc()
        ).offset(offset).limit(limit)
    ).all()
    return LoyaltyCustomerSummary(
        customer_id=customer.id,
        customer_name=customer.display_name,
        mobile_number=customer.mobile_number or customer.phone,
        points_balance=customer.loyalty_points,
        transactions=transactions,
    )


@router.get(
    "/customers",
    response_model=list[LoyaltyCustomerRead],
    summary="List loyalty customers",
)
def list_loyalty_customers(
    search: str | None = Query(default=None, min_length=1, max_length=120),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _actor: User = Depends(loyalty_view),
):
    query = select(Customer)
    if search:
        search_term = search.strip()
        term = f"%{search_term}%"
        mobile = "".join(character for character in search_term if character.isdigit())
        matches = [Customer.name.ilike(term)]
        if mobile:
            mobile_term = f"%{mobile}%"
            matches.extend(
                [
                    Customer.mobile_number.ilike(mobile_term),
                    Customer.phone.ilike(mobile_term),
                ]
            )
        else:
            matches.extend(
                [
                    Customer.mobile_number.ilike(term),
                    Customer.phone.ilike(term),
                ]
            )
        query = query.where(
            matches[0] | matches[1] | matches[2]
        )
    customers = db.scalars(
        query.order_by(Customer.name, Customer.id).offset(offset).limit(limit)
    ).all()
    return [
        {
            "customer_id": customer.id,
            "customer_name": customer.display_name,
            "mobile_number": customer.mobile_number or customer.phone,
            "points_balance": customer.loyalty_points,
            "is_active": customer.is_active,
        }
        for customer in customers
    ]


@router.get(
    "/customers/{customer_id}",
    response_model=LoyaltyCustomerRead,
    summary="Get customer loyalty balance",
)
def get_loyalty_customer(
    customer_id: int,
    db: Session = Depends(get_db),
    _actor: User = Depends(loyalty_view),
):
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return {
        "customer_id": customer.id,
        "customer_name": customer.display_name,
        "mobile_number": customer.mobile_number or customer.phone,
        "points_balance": customer.loyalty_points,
        "is_active": customer.is_active,
    }


@router.get(
    "/customers/{customer_id}/transactions",
    response_model=list[LoyaltyTransactionRead],
    summary="List a customer's loyalty transaction history",
)
def list_customer_loyalty_transactions(
    customer_id: int,
    warehouse_id: int | None = Query(default=None, gt=0),
    invoice_id: int | None = Query(default=None, gt=0),
    transaction_type: LoyaltyTransactionType | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _actor: User = Depends(loyalty_view),
):
    if db.get(Customer, customer_id) is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date must be on or before end_date.")
    query = select(LoyaltyTransaction).where(
        LoyaltyTransaction.customer_id == customer_id
    )
    if warehouse_id is not None:
        query = query.where(
            LoyaltyTransaction.warehouse_id == _warehouse_id(db, warehouse_id)
        )
    if invoice_id is not None:
        query = query.where(LoyaltyTransaction.sale_id == invoice_id)
    if transaction_type is not None:
        query = query.where(
            LoyaltyTransaction.transaction_type == transaction_type.value
        )
    if start_date:
        query = query.where(func.date(LoyaltyTransaction.created_at) >= start_date)
    if end_date:
        query = query.where(func.date(LoyaltyTransaction.created_at) <= end_date)
    return list(
        db.scalars(
            query.order_by(
                LoyaltyTransaction.created_at.desc(), LoyaltyTransaction.id.desc()
            ).offset(offset).limit(limit)
        ).all()
    )


@router.post(
    "/redeem",
    response_model=LoyaltyRedemptionRead,
    summary="Redeem points against an invoice balance",
    description=(
        "Redeems points against an existing completed invoice's unpaid balance. "
        "The invoice, customer balance, and ledger are updated atomically. Checkout "
        "may instead redeem points in the original billing request."
    ),
)
def redeem_loyalty_points(
    payload: LoyaltyRedemptionRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(loyalty_manage),
):
    return redeem_sale_points(
        db,
        sale_id=payload.sale_id,
        points=payload.points,
        actor=actor,
        customer_id=payload.customer_id,
        warehouse_id=payload.warehouse_id,
        description=payload.description,
    )


@router.get(
    "/reports/summary",
    response_model=LoyaltyReportSummary,
    summary="Summarize loyalty activity",
)
def loyalty_report_summary(
    warehouse_id: int | None = Query(default=None, gt=0),
    start_date: date | None = None,
    end_date: date | None = None,
    db: Session = Depends(get_db),
    _actor: User = Depends(loyalty_view),
):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date must be on or before end_date.")
    filters = []
    branch_id = _warehouse_id(db, warehouse_id) if warehouse_id is not None else None
    if branch_id is not None:
        filters.append(LoyaltyTransaction.warehouse_id == branch_id)
    if start_date:
        filters.append(func.date(LoyaltyTransaction.created_at) >= start_date)
    if end_date:
        filters.append(func.date(LoyaltyTransaction.created_at) <= end_date)
    report = db.execute(
        select(
            func.count(LoyaltyTransaction.id),
            func.coalesce(
                func.sum(
                    case(
                        (
                            LoyaltyTransaction.transaction_type == "EARN",
                            LoyaltyTransaction.points_delta,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            LoyaltyTransaction.transaction_type == "REDEEM",
                            -LoyaltyTransaction.points_delta,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            LoyaltyTransaction.transaction_type == "REVERSAL",
                            func.abs(LoyaltyTransaction.points_delta),
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.count(distinct(LoyaltyTransaction.customer_id)),
        ).where(*filters)
    ).one()
    return {
        "warehouse_id": branch_id,
        "transactions": report[0],
        "points_earned": report[1],
        "points_redeemed": report[2],
        "points_reversed": report[3],
        "customers": report[4],
    }


@router.get(
    "/transactions",
    response_model=list[LoyaltyTransactionRead],
    summary="List loyalty transactions",
)
def list_loyalty_transactions(
    warehouse_id: int | None = Query(default=None, gt=0),
    customer_id: int | None = Query(default=None, gt=0),
    invoice_id: int | None = Query(default=None, gt=0),
    transaction_type: LoyaltyTransactionType | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _actor: User = Depends(loyalty_view),
):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date must be on or before end_date.")
    query = select(LoyaltyTransaction)
    if warehouse_id is not None:
        query = query.where(
            LoyaltyTransaction.warehouse_id == _warehouse_id(db, warehouse_id)
        )
    if customer_id is not None:
        query = query.where(LoyaltyTransaction.customer_id == customer_id)
    if invoice_id is not None:
        query = query.where(LoyaltyTransaction.sale_id == invoice_id)
    if transaction_type is not None:
        query = query.where(
            LoyaltyTransaction.transaction_type == transaction_type.value
        )
    if start_date:
        query = query.where(func.date(LoyaltyTransaction.created_at) >= start_date)
    if end_date:
        query = query.where(func.date(LoyaltyTransaction.created_at) <= end_date)
    return list(
        db.scalars(
            query.order_by(
                LoyaltyTransaction.created_at.desc(), LoyaltyTransaction.id.desc()
            ).offset(offset).limit(limit)
        ).all()
    )
