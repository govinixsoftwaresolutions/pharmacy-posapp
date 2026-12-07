from __future__ import annotations

import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, aliased

from app.core.database import get_db
from app.models import (
    Brand,
    Category,
    GstRate,
    HsnCode,
    MedicineBatch,
    Payment,
    Product,
    Purchase,
    PurchaseItem,
    Sale,
    SaleItem,
    SaleItemTax,
    SalesReturn,
    SalesReturnItem,
)

router = APIRouter(prefix="/reports", tags=["Reports"])
logger = logging.getLogger("govinix.reports")


def _resolve_date_range(
    period: str = "last_30_days",
    start_date: date | None = None,
    end_date: date | None = None,
) -> tuple[date, date]:
    today = date.today()
    if start_date is not None and end_date is not None:
        return start_date, end_date

    if period == "today":
        return today, today
    if period == "last_7_days":
        return today - timedelta(days=6), today
    if period == "last_30_days":
        return today - timedelta(days=29), today
    if period == "last_90_days":
        return today - timedelta(days=89), today
    if period == "last_6_months":
        return today.replace(day=1) - timedelta(days=180), today
    if period == "monthly":
        return today.replace(day=1), today
    if period == "quarterly":
        quarter_start_month = ((today.month - 1) // 3) * 3 + 1
        return date(today.year, quarter_start_month, 1), today
    if period == "financial_year":
        fiscal_year_start = date(today.year if today.month >= 4 else today.year - 1, 4, 1)
        return fiscal_year_start, today

    return today - timedelta(days=29), today


def _resolve_sales_summary_date_range(
    period: str,
    start_date: date | None,
    end_date: date | None,
) -> tuple[date, date]:
    if (start_date is None) != (end_date is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Both start_date and end_date are required together.",
        )
    if period == "custom" and (start_date is None or end_date is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Custom period requires start_date and end_date.",
        )
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_date must be on or before end_date.",
        )
    return _resolve_date_range(period, start_date, end_date)


def _to_decimal(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    return Decimal(str(value))


def _classification_for_movement(
    sales_quantity: Decimal,
    current_stock: Decimal,
    observation_days: int,
    fast_threshold: Decimal = Decimal("1.5"),
    slow_threshold: Decimal = Decimal("0.25"),
) -> str:
    if sales_quantity <= Decimal("0"):
        return "non_moving"
    turnover = sales_quantity / current_stock if current_stock > 0 else Decimal("999999")
    average_daily = sales_quantity / Decimal(max(observation_days, 1))
    if average_daily >= fast_threshold or turnover >= fast_threshold:
        return "fast_moving"
    if average_daily <= slow_threshold and turnover <= slow_threshold:
        return "slow_moving"
    return "medium_moving"


@router.get("/fast-moving")
@router.get("/product-movement")
@router.get("/movement")
def product_movement_report(
    period: Literal[
        "today",
        "last_7_days",
        "last_30_days",
        "last_90_days",
        "last_6_months",
        "monthly",
        "quarterly",
        "financial_year",
    ] = "last_30_days",
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    category_id: int | None = Query(default=None, gt=0),
    brand_id: int | None = Query(default=None, gt=0),
    manufacturer_id: int | None = Query(default=None, gt=0),
    fast_threshold: Decimal = Query(default=Decimal("1.5"), ge=0),
    slow_threshold: Decimal = Query(default=Decimal("0.25"), ge=0),
    db: Session = Depends(get_db),
):
    start_dt, end_dt = _resolve_date_range(period, start_date, end_date)

    sales_rows = db.execute(
        select(
            SaleItem.product_id,
            func.sum(SaleItem.quantity).label("sales_quantity"),
            func.coalesce(func.sum(SaleItem.line_total), 0).label("sales_amount"),
            func.max(Sale.sale_date).label("last_sale_date"),
        )
        .join(Sale, Sale.id == SaleItem.sale_id)
        .join(Product, Product.id == SaleItem.product_id)
        .where(
            Sale.status == "completed",
            Sale.sale_date >= start_dt,
            Sale.sale_date <= end_dt,
            Product.is_active.is_(True),
        )
        .group_by(SaleItem.product_id)
    ).all()
    sales_by_product = {
        row.product_id: {
            "sales_quantity": _to_decimal(row.sales_quantity),
            "sales_amount": _to_decimal(row.sales_amount),
            "last_sale_date": row.last_sale_date,
        }
        for row in sales_rows
    }

    purchase_rows = db.execute(
        select(
            PurchaseItem.product_id,
            func.sum(PurchaseItem.quantity).label("purchase_quantity"),
            func.max(Purchase.purchase_date).label("last_purchase_date"),
        )
        .join(Purchase, Purchase.id == PurchaseItem.purchase_id)
        .where(
            Purchase.status == "received",
            Purchase.purchase_date >= start_dt,
            Purchase.purchase_date <= end_dt,
        )
        .group_by(PurchaseItem.product_id)
    ).all()
    purchase_by_product = {
        row.product_id: {
            "purchase_quantity": _to_decimal(row.purchase_quantity),
            "last_purchase_date": row.last_purchase_date,
        }
        for row in purchase_rows
    }

    stock_rows = db.execute(
        select(
            MedicineBatch.product_id,
            func.sum(MedicineBatch.quantity_on_hand).label("current_stock"),
        )
        .where(MedicineBatch.quantity_on_hand > 0)
        .group_by(MedicineBatch.product_id)
    ).all()
    stock_by_product = {
        row.product_id: _to_decimal(row.current_stock) for row in stock_rows
    }

    product_rows = db.execute(
        select(
            Product.id,
            Product.name,
            Product.category_id,
            Product.brand_id,
            Product.manufacturer_id,
            Product.created_at,
            Category.name.label("category_name"),
            Brand.name.label("brand_name"),
        )
        .outerjoin(Category, Category.id == Product.category_id)
        .outerjoin(Brand, Brand.id == Product.brand_id)
        .where(Product.is_active.is_(True))
    ).all()

    if category_id is not None:
        product_rows = [row for row in product_rows if row.category_id == category_id]
    if brand_id is not None:
        product_rows = [row for row in product_rows if row.brand_id == brand_id]
    if manufacturer_id is not None:
        product_rows = [row for row in product_rows if row.manufacturer_id == manufacturer_id]

    items = []
    for row in product_rows:
        product_id = row.id
        sales = sales_by_product.get(product_id, {"sales_quantity": Decimal("0"), "sales_amount": Decimal("0"), "last_sale_date": None})
        purchase = purchase_by_product.get(product_id, {"purchase_quantity": Decimal("0"), "last_purchase_date": None})
        current_stock = stock_by_product.get(product_id, Decimal("0"))
        sales_quantity = sales["sales_quantity"]
        observation_days = max((date.today() - row.created_at.date()).days + 1, 1)
        classification = _classification_for_movement(
            sales_quantity,
            current_stock,
            observation_days,
            fast_threshold=fast_threshold,
            slow_threshold=slow_threshold,
        )
        if sales_quantity <= Decimal("0"):
            classification = "non_moving"
        item = {
            "product_id": product_id,
            "product_name": row.name,
            "category_name": row.category_name,
            "brand_name": row.brand_name,
            "sales_quantity": float(sales_quantity),
            "sales_amount": float(sales["sales_amount"]),
            "purchase_quantity": float(purchase["purchase_quantity"]),
            "current_stock": float(current_stock),
            "last_sale_date": sales["last_sale_date"].isoformat() if sales["last_sale_date"] else None,
            "last_purchase_date": purchase["last_purchase_date"].isoformat() if purchase["last_purchase_date"] else None,
            "average_daily_sales": float(sales_quantity / Decimal(observation_days)),
            "average_monthly_sales": float(sales_quantity / Decimal(max(observation_days // 30, 1))),
            "stock_turnover": float((sales_quantity / current_stock) if current_stock > 0 else Decimal("0")),
            "days_since_last_sale": (date.today() - sales["last_sale_date"]).days if sales["last_sale_date"] else None,
            "classification": classification,
        }
        items.append(item)

    items.sort(key=lambda row: row["sales_quantity"], reverse=True)
    return {"period": period, "start_date": start_dt.isoformat(), "end_date": end_dt.isoformat(), "items": items}


@router.get("/brand-wise-sales")
@router.get("/brands")
def brand_wise_sales_report(
    period: str = "last_30_days",
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    category_id: int | None = Query(default=None, gt=0),
    brand_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
):
    start_dt, end_dt = _resolve_date_range(period, start_date, end_date)
    query = (
        select(
            Brand.id.label("brand_id"),
            Brand.name.label("brand_name"),
            func.count(Product.id).label("total_products"),
            func.sum(SaleItem.quantity).label("total_sales_quantity"),
            func.sum(SaleItem.line_total).label("total_sales_amount"),
            func.sum(SaleItem.discount_amount).label("discount_amount"),
            func.sum(SaleItem.taxable_amount).label("taxable_amount"),
            func.sum(SaleItem.tax_amount).label("gst_amount"),
            func.sum(SaleItem.line_total - SaleItem.discount_amount).label("net_sales"),
        )
        .join(Product, Product.brand_id == Brand.id)
        .join(SaleItem, SaleItem.product_id == Product.id)
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(
            Sale.status == "completed",
            Sale.sale_date >= start_dt,
            Sale.sale_date <= end_dt,
        )
        .group_by(Brand.id, Brand.name)
        .order_by(func.sum(SaleItem.line_total).desc())
    )
    if category_id is not None:
        query = query.where(Product.category_id == category_id)
    if brand_id is not None:
        query = query.where(Brand.id == brand_id)

    rows = db.execute(query).all()
    total_sales = sum((_to_decimal(row.total_sales_amount) for row in rows), Decimal("0"))
    results = []
    for idx, row in enumerate(rows, start=1):
        total_amount = _to_decimal(row.total_sales_amount)
        results.append(
            {
                "brand_id": row.brand_id,
                "brand_name": row.brand_name,
                "total_products": row.total_products,
                "total_sales_quantity": float(_to_decimal(row.total_sales_quantity)),
                "total_sales_amount": float(total_amount),
                "discount_amount": float(_to_decimal(row.discount_amount)),
                "taxable_amount": float(_to_decimal(row.taxable_amount)),
                "gst_amount": float(_to_decimal(row.gst_amount)),
                "net_sales": float(_to_decimal(row.net_sales)),
                "sales_percentage": float((total_amount / total_sales * Decimal("100")) if total_sales else Decimal("0")),
                "brand_ranking": idx,
            }
        )
    return {"period": period, "start_date": start_dt.isoformat(), "end_date": end_dt.isoformat(), "items": results}


@router.get("/category-wise-sales")
@router.get("/categories")
def category_wise_sales_report(
    period: str = "last_30_days",
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    category_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
):
    start_dt, end_dt = _resolve_date_range(period, start_date, end_date)
    query = (
        select(
            Category.id.label("category_id"),
            Category.name.label("category_name"),
            func.count(Product.id).label("total_products"),
            func.sum(SaleItem.quantity).label("total_sales_quantity"),
            func.sum(SaleItem.line_total).label("total_sales_amount"),
            func.sum(SaleItem.discount_amount).label("discount_amount"),
            func.sum(SaleItem.taxable_amount).label("taxable_amount"),
            func.sum(SaleItem.tax_amount).label("gst_amount"),
            func.sum(SaleItem.line_total - SaleItem.discount_amount).label("net_sales"),
        )
        .join(Product, Product.category_id == Category.id)
        .join(SaleItem, SaleItem.product_id == Product.id)
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(
            Sale.status == "completed",
            Sale.sale_date >= start_dt,
            Sale.sale_date <= end_dt,
        )
        .group_by(Category.id, Category.name)
        .order_by(func.sum(SaleItem.line_total).desc())
    )
    if category_id is not None:
        query = query.where(Category.id == category_id)

    rows = db.execute(query).all()
    total_sales = sum((_to_decimal(row.total_sales_amount) for row in rows), Decimal("0"))
    results = []
    for idx, row in enumerate(rows, start=1):
        total_amount = _to_decimal(row.total_sales_amount)
        results.append(
            {
                "category_id": row.category_id,
                "category_name": row.category_name,
                "total_products": row.total_products,
                "total_sales_quantity": float(_to_decimal(row.total_sales_quantity)),
                "total_sales_amount": float(total_amount),
                "discount_amount": float(_to_decimal(row.discount_amount)),
                "taxable_amount": float(_to_decimal(row.taxable_amount)),
                "gst_amount": float(_to_decimal(row.gst_amount)),
                "net_sales": float(_to_decimal(row.net_sales)),
                "sales_contribution_percentage": float((total_amount / total_sales * Decimal("100")) if total_sales else Decimal("0")),
                "category_ranking": idx,
            }
        )
    return {"period": period, "start_date": start_dt.isoformat(), "end_date": end_dt.isoformat(), "items": results}


@router.get("/sales-summary")
@router.get("/sales")
def sales_summary_report(
    period: Literal[
        "today",
        "last_7_days",
        "last_30_days",
        "last_90_days",
        "monthly",
        "quarterly",
        "financial_year",
        "custom",
    ] = "last_30_days",
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
):
    start_dt, end_dt = _resolve_sales_summary_date_range(
        period, start_date, end_date
    )

    item_totals = (
        select(
            SaleItem.sale_id.label("sale_id"),
            func.coalesce(func.sum(SaleItem.quantity), 0).label("items_sold"),
        )
        .group_by(SaleItem.sale_id)
        .subquery()
    )
    payment_totals = (
        select(
            Payment.sale_id.label("sale_id"),
            func.coalesce(
                func.sum(
                    case(
                        (Payment.payment_method == "cash", Payment.amount),
                        else_=0,
                    )
                ),
                0,
            ).label("cash_sales"),
            func.coalesce(
                func.sum(
                    case(
                        (Payment.payment_method == "card", Payment.amount),
                        else_=0,
                    )
                ),
                0,
            ).label("card_sales"),
            func.coalesce(
                func.sum(
                    case(
                        (Payment.payment_method == "upi", Payment.amount),
                        else_=0,
                    )
                ),
                0,
            ).label("upi_sales"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Payment.payment_method.notin_(["cash", "card", "upi"]),
                            Payment.amount,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("other_sales"),
            func.coalesce(func.sum(Payment.amount), 0).label("paid_total"),
        )
        .where(Payment.sale_id.is_not(None))
        .group_by(Payment.sale_id)
        .subquery()
    )
    paid_total = func.coalesce(payment_totals.c.paid_total, 0)
    unpaid_balance = Sale.total_amount - paid_total
    query = (
        select(
            Sale.sale_date,
            func.count(Sale.id).label("invoices"),
            func.coalesce(func.sum(item_totals.c.items_sold), 0).label("items_sold"),
            func.coalesce(func.sum(Sale.subtotal), 0).label("gross_sales"),
            func.coalesce(func.sum(Sale.discount_amount), 0).label("discount"),
            func.coalesce(func.sum(Sale.taxable_amount), 0).label("taxable_sales"),
            func.coalesce(func.sum(Sale.tax_amount), 0).label("gst"),
            func.coalesce(func.sum(Sale.total_amount), 0).label("total_sales"),
            func.coalesce(func.sum(payment_totals.c.cash_sales), 0).label("cash_sales"),
            func.coalesce(func.sum(payment_totals.c.card_sales), 0).label("card_sales"),
            func.coalesce(func.sum(payment_totals.c.upi_sales), 0).label("upi_sales"),
            func.coalesce(func.sum(payment_totals.c.other_sales), 0).label("other_sales"),
            func.coalesce(
                func.sum(case((unpaid_balance > 0, unpaid_balance), else_=0)), 0
            ).label("credit_sales"),
        )
        .outerjoin(item_totals, item_totals.c.sale_id == Sale.id)
        .outerjoin(payment_totals, payment_totals.c.sale_id == Sale.id)
        .where(
            Sale.status == "completed",
            Sale.sale_date >= start_dt,
            Sale.sale_date <= end_dt,
        )
        .group_by(Sale.sale_date)
        .order_by(Sale.sale_date)
    )

    try:
        rows = db.execute(query).all()
        total_returns = db.scalar(
            select(func.coalesce(func.sum(SalesReturn.total_amount), 0)).where(
                SalesReturn.return_date >= start_dt,
                SalesReturn.return_date <= end_dt,
            )
        )
    except SQLAlchemyError:
        logger.exception(
            "Sales summary report query failed (period=%s start_date=%s end_date=%s)",
            period,
            start_dt,
            end_dt,
        )
        raise

    result = []
    totals = {
        "total_invoices": 0,
        "total_quantity_sold": Decimal("0"),
        "gross_sales": Decimal("0"),
        "total_sales": Decimal("0"),
        "total_discount": Decimal("0"),
        "taxable_sales": Decimal("0"),
        "total_gst": Decimal("0"),
        "cash_sales": Decimal("0"),
        "card_sales": Decimal("0"),
        "upi_sales": Decimal("0"),
        "credit_sales": Decimal("0"),
        "other_sales": Decimal("0"),
    }
    for row in rows:
        total_sales = _to_decimal(row.total_sales)
        totals["total_invoices"] += row.invoices
        totals["total_quantity_sold"] += _to_decimal(row.items_sold)
        totals["gross_sales"] += _to_decimal(row.gross_sales)
        totals["total_sales"] += total_sales
        totals["total_discount"] += _to_decimal(row.discount)
        totals["taxable_sales"] += _to_decimal(row.taxable_sales)
        totals["total_gst"] += _to_decimal(row.gst)
        totals["cash_sales"] += _to_decimal(row.cash_sales)
        totals["card_sales"] += _to_decimal(row.card_sales)
        totals["upi_sales"] += _to_decimal(row.upi_sales)
        totals["credit_sales"] += _to_decimal(row.credit_sales)
        totals["other_sales"] += _to_decimal(row.other_sales)
        result.append(
            {
                "sale_date": row.sale_date.isoformat() if row.sale_date else None,
                "invoices": row.invoices,
                "items_sold": float(_to_decimal(row.items_sold)),
                "gross_sales": float(_to_decimal(row.gross_sales)),
                "discount": float(_to_decimal(row.discount)),
                "taxable_sales": float(_to_decimal(row.taxable_sales)),
                "gst": float(_to_decimal(row.gst)),
                "net_sales": float(total_sales),
                "cash_sales": float(_to_decimal(row.cash_sales)),
                "card_sales": float(_to_decimal(row.card_sales)),
                "upi_sales": float(_to_decimal(row.upi_sales)),
                "credit_sales": float(_to_decimal(row.credit_sales)),
                "other_sales": float(_to_decimal(row.other_sales)),
            }
        )
    total_returns = _to_decimal(total_returns)
    return {
        "period": period,
        "start_date": start_dt.isoformat(),
        "end_date": end_dt.isoformat(),
        "total_sales": float(totals["total_sales"]),
        "total_invoices": totals["total_invoices"],
        "total_quantity_sold": float(totals["total_quantity_sold"]),
        "total_discount": float(totals["total_discount"]),
        "total_gst": float(totals["total_gst"]),
        "total_returns": float(total_returns),
        "net_sales": float(totals["total_sales"] - total_returns),
        "cash_sales": float(totals["cash_sales"]),
        "card_sales": float(totals["card_sales"]),
        "upi_sales": float(totals["upi_sales"]),
        "credit_sales": float(totals["credit_sales"]),
        "items": result,
    }


@router.get("/expiry-loss")
def expiry_loss_report(
    period: Literal["already_expired", "expiring_7_days", "expiring_15_days", "expiring_30_days", "expiring_60_days", "expiring_90_days", "custom"] = "already_expired",
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
):
    today = date.today()
    if period == "already_expired":
        start_dt, end_dt = date(1970, 1, 1), today
        expiry_filter = MedicineBatch.expiry_date <= today
    elif period == "expiring_7_days":
        start_dt, end_dt = today, today + timedelta(days=7)
        expiry_filter = MedicineBatch.expiry_date.between(today, today + timedelta(days=7))
    elif period == "expiring_15_days":
        start_dt, end_dt = today, today + timedelta(days=15)
        expiry_filter = MedicineBatch.expiry_date.between(today, today + timedelta(days=15))
    elif period == "expiring_30_days":
        start_dt, end_dt = today, today + timedelta(days=30)
        expiry_filter = MedicineBatch.expiry_date.between(today, today + timedelta(days=30))
    elif period == "expiring_60_days":
        start_dt, end_dt = today, today + timedelta(days=60)
        expiry_filter = MedicineBatch.expiry_date.between(today, today + timedelta(days=60))
    elif period == "expiring_90_days":
        start_dt, end_dt = today, today + timedelta(days=90)
        expiry_filter = MedicineBatch.expiry_date.between(today, today + timedelta(days=90))
    else:
        start_dt, end_dt = _resolve_date_range("custom", start_date, end_date) if start_date and end_date else (today, today)
        expiry_filter = MedicineBatch.expiry_date.between(start_dt, end_dt)

    rows = db.execute(
        select(
            MedicineBatch.id,
            MedicineBatch.product_id,
            MedicineBatch.batch_number,
            MedicineBatch.expiry_date,
            MedicineBatch.quantity_on_hand,
            MedicineBatch.purchase_price,
            Product.name.label("product_name"),
        )
        .join(Product, Product.id == MedicineBatch.product_id)
        .where(expiry_filter, MedicineBatch.quantity_on_hand > 0)
        .order_by(MedicineBatch.expiry_date)
    ).all()

    total_expired_value = Decimal("0")
    total_near_expiry_value = Decimal("0")
    items = []
    for row in rows:
        unit_cost = _to_decimal(row.purchase_price)
        quantity = _to_decimal(row.quantity_on_hand)
        value = quantity * unit_cost
        if row.expiry_date <= today:
            total_expired_value += value
        else:
            total_near_expiry_value += value
        items.append(
            {
                "batch_id": row.id,
                "product_id": row.product_id,
                "product_name": row.product_name,
                "batch_number": row.batch_number,
                "expiry_date": row.expiry_date.isoformat() if row.expiry_date else None,
                "quantity_on_hand": float(quantity),
                "unit_cost": float(unit_cost),
                "estimated_loss": float(value if row.expiry_date <= today else Decimal("0")),
                "near_expiry_value": float(value if row.expiry_date > today else Decimal("0")),
            }
        )
    return {
        "period": period,
        "start_date": start_dt.isoformat(),
        "end_date": end_dt.isoformat(),
        "total_expired_stock_value": float(total_expired_value),
        "total_near_expiry_stock_value": float(total_near_expiry_value),
        "items": items,
    }


@router.get("/gst")
def gst_report(
    period: Literal[
        "today",
        "last_7_days",
        "last_30_days",
        "last_90_days",
        "monthly",
        "quarterly",
        "financial_year",
        "custom",
    ] = "last_30_days",
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    hsn_code_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
):
    start_dt, end_dt = _resolve_sales_summary_date_range(
        period, start_date, end_date
    )
    snapshot_hsn = aliased(HsnCode)
    product_hsn = aliased(HsnCode)
    snapshot_gst_rate = aliased(GstRate)
    product_hsn_gst_rate = aliased(GstRate)
    product_gst_rate = aliased(GstRate)

    item_taxes = (
        select(
            SaleItemTax.sale_item_id.label("sale_item_id"),
            func.coalesce(
                func.sum(SaleItemTax.taxable_amount), 0
            ).label("taxable_amount"),
            func.coalesce(func.sum(SaleItemTax.cgst_amount), 0).label("cgst_amount"),
            func.coalesce(func.sum(SaleItemTax.sgst_amount), 0).label("sgst_amount"),
            func.coalesce(func.sum(SaleItemTax.igst_amount), 0).label("igst_amount"),
            func.max(SaleItemTax.hsn_code).label("hsn_code"),
            func.max(SaleItemTax.gst_rate).label("gst_rate"),
        )
        .group_by(SaleItemTax.sale_item_id)
        .subquery()
    )
    returned_items = (
        select(
            SalesReturnItem.sale_item_id.label("sale_item_id"),
            func.coalesce(func.sum(SalesReturnItem.quantity), 0).label(
                "returned_quantity"
            ),
            func.coalesce(func.sum(SalesReturnItem.line_total), 0).label(
                "returned_amount"
            ),
        )
        .join(SalesReturn, SalesReturn.id == SalesReturnItem.sales_return_id)
        .where(
            SalesReturn.return_date >= start_dt,
            SalesReturn.return_date <= end_dt,
        )
        .group_by(SalesReturnItem.sale_item_id)
        .subquery()
    )

    hsn_id = func.coalesce(snapshot_hsn.id, Product.hsn_code_id)
    hsn_code = func.coalesce(item_taxes.c.hsn_code, product_hsn.code)
    hsn_description = func.coalesce(
        snapshot_hsn.description, product_hsn.description
    )
    gst_rate = func.coalesce(
        item_taxes.c.gst_rate,
        snapshot_gst_rate.rate,
        product_hsn_gst_rate.rate,
        product_gst_rate.rate,
        Product.gst_percentage,
        0,
    )
    has_tax_snapshot = item_taxes.c.sale_item_id.is_not(None)
    stored_tax = func.coalesce(SaleItem.tax_amount, 0)
    taxable_amount = case(
        (
            has_tax_snapshot,
            func.coalesce(item_taxes.c.taxable_amount, 0),
        ),
        else_=func.coalesce(SaleItem.taxable_amount, 0),
    )
    cgst_amount = case(
        (
            has_tax_snapshot,
            func.coalesce(item_taxes.c.cgst_amount, 0),
        ),
        (Sale.is_interstate.is_(True), 0),
        else_=stored_tax / 2,
    )
    sgst_amount = case(
        (
            has_tax_snapshot,
            func.coalesce(item_taxes.c.sgst_amount, 0),
        ),
        (Sale.is_interstate.is_(True), 0),
        else_=stored_tax / 2,
    )
    igst_amount = case(
        (
            has_tax_snapshot,
            func.coalesce(item_taxes.c.igst_amount, 0),
        ),
        (Sale.is_interstate.is_(True), stored_tax),
        else_=0,
    )
    returned_quantity = func.coalesce(returned_items.c.returned_quantity, 0)
    quantity_ratio = case(
        (
            SaleItem.quantity > 0,
            returned_quantity / SaleItem.quantity,
        ),
        else_=0,
    )
    sale_in_period = and_(
        Sale.status == "completed",
        Sale.sale_date >= start_dt,
        Sale.sale_date <= end_dt,
    )
    reported_taxable = (
        case((sale_in_period, taxable_amount), else_=0)
        - taxable_amount * quantity_ratio
    )
    reported_cgst = (
        case((sale_in_period, cgst_amount), else_=0)
        - cgst_amount * quantity_ratio
    )
    reported_sgst = (
        case((sale_in_period, sgst_amount), else_=0)
        - sgst_amount * quantity_ratio
    )
    reported_igst = (
        case((sale_in_period, igst_amount), else_=0)
        - igst_amount * quantity_ratio
    )
    query = (
        select(
            hsn_id.label("hsn_code_id"),
            hsn_code.label("hsn_code"),
            hsn_description.label("description"),
            gst_rate.label("gst_rate"),
            func.coalesce(func.sum(reported_taxable), 0).label("taxable_amount"),
            func.coalesce(func.sum(reported_cgst), 0).label("cgst_amount"),
            func.coalesce(func.sum(reported_sgst), 0).label("sgst_amount"),
            func.coalesce(func.sum(reported_igst), 0).label("igst_amount"),
            func.coalesce(
                func.sum(
                    case((sale_in_period, func.coalesce(SaleItem.line_total, 0)), else_=0)
                    - func.coalesce(returned_items.c.returned_amount, 0)
                ),
                0,
            ).label("total_sales_amount"),
            func.coalesce(
                func.sum(
                    case((sale_in_period, SaleItem.quantity), else_=0)
                    - returned_quantity
                ),
                0,
            ).label("total_quantity"),
            func.count(
                func.distinct(case((sale_in_period, Sale.id), else_=None))
            ).label("invoice_count"),
        )
        .select_from(SaleItem)
        .join(Sale, Sale.id == SaleItem.sale_id)
        .join(Product, Product.id == SaleItem.product_id)
        .outerjoin(item_taxes, item_taxes.c.sale_item_id == SaleItem.id)
        .outerjoin(
            returned_items, returned_items.c.sale_item_id == SaleItem.id
        )
        .outerjoin(snapshot_hsn, snapshot_hsn.code == item_taxes.c.hsn_code)
        .outerjoin(product_hsn, product_hsn.id == Product.hsn_code_id)
        .outerjoin(
            snapshot_gst_rate,
            snapshot_gst_rate.id == snapshot_hsn.gst_rate_id,
        )
        .outerjoin(
            product_hsn_gst_rate,
            product_hsn_gst_rate.id == product_hsn.gst_rate_id,
        )
        .outerjoin(product_gst_rate, product_gst_rate.id == Product.gst_rate_id)
        .where(or_(sale_in_period, returned_items.c.sale_item_id.is_not(None)))
        .group_by(hsn_id, hsn_code, hsn_description, gst_rate)
        .order_by(hsn_code, gst_rate)
    )
    try:
        if hsn_code_id is not None and db.get(HsnCode, hsn_code_id) is None:
            raise HTTPException(
                status_code=422,
                detail="hsn_code_id does not identify an existing HSN code.",
            )
        if hsn_code_id is not None:
            query = query.where(hsn_id == hsn_code_id)
        rows = db.execute(query).all()
    except SQLAlchemyError:
        logger.exception(
            "GST report query failed (period=%s start_date=%s end_date=%s hsn_code_id=%s)",
            period,
            start_dt,
            end_dt,
            hsn_code_id,
        )
        raise

    return {
        "period": period,
        "start_date": start_dt.isoformat(),
        "end_date": end_dt.isoformat(),
        "items": [
            {
                "hsn_code_id": row.hsn_code_id,
                "hsn_code": row.hsn_code,
                "description": row.description,
                "hsn_description": row.description,
                "gst_rate": float(_to_decimal(row.gst_rate)),
                "taxable_value": float(_to_decimal(row.taxable_amount)),
                "taxable_amount": float(_to_decimal(row.taxable_amount)),
                "cgst_amount": float(_to_decimal(row.cgst_amount)),
                "sgst_amount": float(_to_decimal(row.sgst_amount)),
                "igst_amount": float(_to_decimal(row.igst_amount)),
                "total_tax_amount": float(
                    _to_decimal(row.cgst_amount)
                    + _to_decimal(row.sgst_amount)
                    + _to_decimal(row.igst_amount)
                ),
                "total_gst_amount": float(
                    _to_decimal(row.cgst_amount)
                    + _to_decimal(row.sgst_amount)
                    + _to_decimal(row.igst_amount)
                ),
                "total_sales_amount": float(_to_decimal(row.total_sales_amount)),
                "total_quantity": float(_to_decimal(row.total_quantity)),
                "invoice_count": row.invoice_count,
            }
            for row in rows
        ],
    }


@router.get("/dashboard")
def reports_dashboard(
    period: str = "last_30_days",
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
):
    start_dt, end_dt = _resolve_date_range(period, start_date, end_date)
    sales_row = db.execute(
        select(
            func.count(Sale.id).label("total_invoices"),
            func.coalesce(func.sum(Sale.total_amount), 0).label("net_sales"),
            func.coalesce(func.sum(Sale.discount_amount), 0).label("discount"),
            func.coalesce(func.sum(Sale.tax_amount), 0).label("gst"),
        )
        .where(
            Sale.status == "completed",
            Sale.sale_date >= start_dt,
            Sale.sale_date <= end_dt,
        )
    ).one()
    return {
        "period": period,
        "start_date": start_dt.isoformat(),
        "end_date": end_dt.isoformat(),
        "total_invoices": sales_row.total_invoices or 0,
        "net_sales": float(_to_decimal(sales_row.net_sales)),
        "discount": float(_to_decimal(sales_row.discount)),
        "gst": float(_to_decimal(sales_row.gst)),
    }
