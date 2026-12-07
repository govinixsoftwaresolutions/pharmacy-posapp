import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.business_assistant import (
    format_sales_summary,
    identify_intent,
    month_start,
)
from app.core.config import settings
from app.core.database import get_db
from app.models import (
    MedicineBatch,
    Product,
    Purchase,
    PurchaseItem,
    Sale,
    SaleItem,
    SalesReturn,
    SalesReturnItem,
)
from app.schemas.ai import (
    BusinessAssistantRequest,
    BusinessAssistantResponse,
    DashboardResponse,
    ExpiryRiskItem,
    ExpiryRiskResponse,
    ExpiryRiskSummary,
    Page,
    PurchaseRecommendationItem,
    SalesForecastItem,
    SalesForecastResponse,
    SlowMovingItem,
    StockForecastItem,
)
from app.services.ai.expiry_service import ExpiryAIService
from app.services.ai.inventory_service import InventoryAIService
from app.services.ai.purchase_recommendation_service import (
    PurchaseRecommendationService,
)
from app.services.ai.sales_analysis_service import SalesAnalysisService
from app.services.ai.slow_moving_service import SlowMovingAIService

logger = logging.getLogger("govinix.ai")


def audit_ai_access(request: Request) -> None:
    client_host = request.client.host if request.client else "unknown"
    logger.info(
        "AI endpoint accessed: method=%s path=%s client=%s",
        request.method,
        request.url.path,
        client_host,
    )


router = APIRouter(
    prefix="/ai",
    tags=["AI intelligence"],
    dependencies=[Depends(audit_ai_access)],
)


@router.get("/stock-forecast", response_model=Page[StockForecastItem])
def stock_forecast(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    product_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
):
    rows, total = InventoryAIService(db).forecasts(
        offset=offset, limit=limit, product_id=product_id
    )
    return {
        "items": rows,
        "total": total,
        "offset": offset,
        "limit": limit,
    }


@router.get("/expiry-risk", response_model=ExpiryRiskResponse)
def expiry_risk(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    risk: Literal["expired", "high", "medium", "low", "none"] | None = None,
    product_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
):
    summary, rows, total = ExpiryAIService(db).analyze(
        offset=offset, limit=limit, risk=risk, product_id=product_id
    )
    return {
        "summary": ExpiryRiskSummary(**summary),
        "page": Page[ExpiryRiskItem](
            items=rows, total=total, offset=offset, limit=limit
        ),
    }


@router.get(
    "/purchase-recommendations", response_model=Page[PurchaseRecommendationItem]
)
def purchase_recommendations(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    product_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
):
    rows, total = PurchaseRecommendationService(db).recommendations(
        offset=offset, limit=limit, product_id=product_id
    )
    return {"items": rows, "total": total, "offset": offset, "limit": limit}


@router.get("/sales-forecast", response_model=SalesForecastResponse)
def sales_forecast(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    product_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
):
    service = SalesAnalysisService(db)
    rows, total = service.forecasts(
        offset=offset, limit=limit, product_id=product_id
    )
    return {
        "page": Page[SalesForecastItem](
            items=rows, total=total, offset=offset, limit=limit
        ),
        "monthly_trend": service.monthly_trend(),
    }


@router.get("/slow-moving", response_model=Page[SlowMovingItem])
def slow_moving(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    product_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
):
    rows, total = SlowMovingAIService(db).analyze(
        offset=offset, limit=limit, product_id=product_id
    )
    return {"items": rows, "total": total, "offset": offset, "limit": limit}


@router.get("/dashboard", response_model=DashboardResponse)
def ai_dashboard(db: Session = Depends(get_db)):
    today = date.today()
    month_beginning = month_start(today)
    stock_query = (
        select(
            MedicineBatch.product_id.label("product_id"),
            func.sum(MedicineBatch.quantity_on_hand).label("quantity"),
        )
        .where(MedicineBatch.expiry_date > today)
        .group_by(MedicineBatch.product_id)
        .subquery()
    )
    sales_start = today - timedelta(days=settings.ai_history_days - 1)
    sales_query = (
        select(
            SaleItem.product_id.label("product_id"),
            func.sum(SaleItem.quantity).label("quantity"),
            func.count(func.distinct(Sale.sale_date)).label("active_days"),
        )
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(
            Sale.status == "completed",
            Sale.sale_date >= sales_start,
            Sale.sale_date <= today,
        )
        .group_by(SaleItem.product_id)
        .subquery()
    )
    returns_query = (
        select(
            SaleItem.product_id.label("product_id"),
            func.sum(SalesReturnItem.quantity).label("quantity"),
        )
        .select_from(SalesReturnItem)
        .join(SaleItem, SaleItem.id == SalesReturnItem.sale_item_id)
        .join(SalesReturn, SalesReturn.id == SalesReturnItem.sales_return_id)
        .where(
            SalesReturn.restock.is_(True),
            SalesReturn.return_date >= sales_start,
            SalesReturn.return_date <= today,
        )
        .group_by(SaleItem.product_id)
        .subquery()
    )
    pending_query = (
        select(
            PurchaseItem.product_id.label("product_id"),
            func.sum(PurchaseItem.quantity).label("quantity"),
        )
        .join(Purchase, Purchase.id == PurchaseItem.purchase_id)
        .where(Purchase.status == "draft")
        .group_by(PurchaseItem.product_id)
        .subquery()
    )
    active_products = db.scalar(
        select(func.count()).select_from(Product).where(Product.is_active.is_(True))
    ) or 0
    rows = db.execute(
        select(
            Product.reorder_level,
            func.coalesce(stock_query.c.quantity, 0),
            func.coalesce(sales_query.c.quantity, 0),
            func.coalesce(returns_query.c.quantity, 0),
            func.coalesce(pending_query.c.quantity, 0),
            func.coalesce(sales_query.c.active_days, 0),
        )
        .outerjoin(stock_query, stock_query.c.product_id == Product.id)
        .outerjoin(sales_query, sales_query.c.product_id == Product.id)
        .outerjoin(returns_query, returns_query.c.product_id == Product.id)
        .outerjoin(pending_query, pending_query.c.product_id == Product.id)
        .where(Product.is_active.is_(True))
    )
    low_stock_count = 0
    predicted_stockouts = 0
    recommendations_count = 0
    for reorder_level, stock, sales_quantity, returned_quantity, pending, active_days in rows:
        stock_value = Decimal(stock)
        pending_value = Decimal(pending)
        net_sales = max(Decimal("0"), Decimal(sales_quantity) - Decimal(returned_quantity))
        average = (
            float(net_sales) / settings.ai_history_days
            if active_days >= settings.ai_min_active_sales_days
            else 0.0
        )
        if stock_value <= Decimal(reorder_level):
            low_stock_count += 1
        if average > 0 and float(stock_value) <= average * 7:
            predicted_stockouts += 1
        target = (
            Decimal(str(average))
            * Decimal(settings.ai_target_coverage_days + settings.ai_safety_stock_days)
            if average > 0
            else Decimal("0")
        )
        if stock_value + pending_value < max(Decimal(reorder_level), target):
            recommendations_count += 1

    expiry_summary, _, _ = ExpiryAIService(db).analyze(offset=0, limit=1)
    sales_service = SalesAnalysisService(db)
    today_count, today_total = sales_service.sales_totals(today, today)
    month_count, month_total = sales_service.sales_totals(month_beginning, today)
    return DashboardResponse(
        active_products=active_products,
        low_stock_products=low_stock_count,
        predicted_stockouts_within_7_days=predicted_stockouts,
        expired_batches=expiry_summary["expired_batches"],
        expiring_batches_within_30_days=expiry_summary["expiring_within_30_days"],
        expiring_batches_within_60_days=expiry_summary["expiring_within_60_days"],
        expiring_batches_within_90_days=expiry_summary["expiring_within_90_days"],
        purchase_recommendations=recommendations_count,
        today_sales_count=today_count,
        today_sales_total=today_total,
        month_sales_count=month_count,
        month_sales_total=month_total,
    )


@router.post(
    "/business-assistant", response_model=BusinessAssistantResponse
)
def business_assistant(
    payload: BusinessAssistantRequest,
    db: Session = Depends(get_db),
):
    intent = identify_intent(payload.question)
    data: dict = {}
    answer: str

    if intent in {"today_sales", "month_sales", "sales_summary"}:
        today = date.today()
        start = today if intent == "today_sales" else month_start(today)
        period = "Today's completed sales" if start == today else "This month's completed sales"
        count, amount = SalesAnalysisService(db).sales_totals(start, today)
        answer = format_sales_summary(amount=amount, count=count, period=period)
        data = {
            "period_start": start,
            "period_end": today,
            "completed_sale_count": count,
            "stored_sale_total": amount,
        }
    elif intent == "top_selling":
        data["medicines"] = SalesAnalysisService(db).top_selling(limit=5)
        answer = "Top-selling medicines are ranked by units sold in the last 30 days."
    elif intent in {"low_stock", "stockout"}:
        service = InventoryAIService(db)
        _, total_products = service.get_products(offset=0, limit=1)
        matches = []
        for offset in range(0, total_products, 100):
            items, _ = service.forecasts(offset=offset, limit=100)
            if intent == "low_stock":
                matches.extend(
                    item for item in items if item["low_stock_prediction"] is True
                )
            else:
                matches.extend(
                    item
                    for item in items
                    if item["days_of_stock_remaining"] is not None
                    and item["days_of_stock_remaining"] <= 7
                )
        matches.sort(
            key=lambda item: (
                item["days_of_stock_remaining"]
                if item["days_of_stock_remaining"] is not None
                else float("inf"),
                item["product_id"],
            )
        )
        data = {
            "medicines": matches[:20],
            "total_matches": len(matches),
            "truncated": len(matches) > 20,
        }
        answer = (
            "Medicines at or below their reorder threshold or with at most 7 days of stock are listed."
            if intent == "low_stock"
            else "Medicines with estimated stock coverage of 7 days or less are listed."
        )
    elif intent == "expiry_risk":
        summary, rows, _ = ExpiryAIService(db).analyze(offset=0, limit=5)
        data = {"summary": summary, "batches": rows}
        answer = "Expiry-risk batches are ranked by expiry date; expired batches are not recommended for sale."
    elif intent == "purchase_recommendations":
        rows, _ = PurchaseRecommendationService(db).recommendations(
            offset=0, limit=5
        )
        data["recommendations"] = rows
        answer = "These are data-based purchase suggestions only; each requires user approval."
    elif intent == "slow_moving":
        service = SlowMovingAIService(db)
        _, total_products = service.inventory.get_products(offset=0, limit=1)
        matches = []
        for offset in range(0, total_products, 100):
            rows, _ = service.analyze(offset=offset, limit=100)
            matches.extend(
                row
                for row in rows
                if row["status"] in {"slow_moving", "non_moving"}
            )
        data = {
            "medicines": matches[:20],
            "total_matches": len(matches),
            "truncated": len(matches) > 20,
        }
        answer = "Slow- and non-moving medicines are identified from sales frequency over the configured history window."
    else:
        answer = (
            "I can answer questions about low stock, near-term stock-outs, expiry risk, "
            "purchase recommendations, slow-moving medicines, top sellers, and completed sales totals."
        )

    logger.info("Business assistant query handled: intent=%s", intent)
    return BusinessAssistantResponse(
        question=payload.question,
        intent=intent,
        answer=answer,
        data=data,
    )
