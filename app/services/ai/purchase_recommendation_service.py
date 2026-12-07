from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.ai.reorder_recommendation import (
    calculate_reorder_quantity,
    estimate_reorder_date,
)
from app.core.config import settings
from app.models import (
    MedicineBatch,
    Product,
    Purchase,
    PurchaseItem,
    Sale,
    SaleItem,
    SalesReturn,
    SalesReturnItem,
    Supplier,
)
from app.services.ai.inventory_service import InventoryAIService


class PurchaseRecommendationService:
    def __init__(self, db: Session):
        self.db = db
        self.inventory = InventoryAIService(db)

    def recommendations(
        self, *, offset: int, limit: int, product_id: int | None = None
    ) -> tuple[list[dict], int]:
        today = date.today()
        start = today - timedelta(days=settings.ai_history_days - 1)
        stock_query = (
            select(
                MedicineBatch.product_id.label("product_id"),
                func.sum(MedicineBatch.quantity_on_hand).label("quantity"),
            )
            .where(MedicineBatch.expiry_date > today)
            .group_by(MedicineBatch.product_id)
            .subquery()
        )
        sales_query = (
            select(
                SaleItem.product_id.label("product_id"),
                func.sum(SaleItem.quantity).label("quantity"),
                func.count(func.distinct(Sale.sale_date)).label("active_days"),
            )
            .join(Sale, Sale.id == SaleItem.sale_id)
            .where(
                Sale.status == "completed",
                Sale.sale_date >= start,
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
            .join(SalesReturnItem, SalesReturnItem.sale_item_id == SaleItem.id)
            .join(SalesReturn, SalesReturn.id == SalesReturnItem.sales_return_id)
            .where(
                SalesReturn.restock.is_(True),
                SalesReturn.return_date >= start,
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
        stock_amount = func.coalesce(stock_query.c.quantity, 0)
        pending_amount = func.coalesce(pending_query.c.quantity, 0)
        sold_amount = func.coalesce(sales_query.c.quantity, 0)
        returned_amount = func.coalesce(returns_query.c.quantity, 0)
        net_sales = case(
            (sold_amount > returned_amount, sold_amount - returned_amount),
            else_=0,
        )
        average_demand = net_sales / settings.ai_history_days
        target_stock = average_demand * (
            settings.ai_target_coverage_days + settings.ai_safety_stock_days
        )
        reorder_threshold = case(
            (
                and_(
                    func.coalesce(sales_query.c.active_days, 0)
                    >= settings.ai_min_active_sales_days,
                    target_stock > Product.reorder_level,
                ),
                target_stock,
            ),
            else_=Product.reorder_level,
        )
        candidates = (
            select(Product)
            .outerjoin(stock_query, stock_query.c.product_id == Product.id)
            .outerjoin(sales_query, sales_query.c.product_id == Product.id)
            .outerjoin(returns_query, returns_query.c.product_id == Product.id)
            .outerjoin(pending_query, pending_query.c.product_id == Product.id)
            .where(
                Product.is_active.is_(True),
                stock_amount + pending_amount < reorder_threshold,
            )
        )
        if product_id is not None:
            candidates = candidates.where(Product.id == product_id)
        total = self.db.scalar(
            select(func.count()).select_from(candidates.subquery())
        ) or 0
        products = list(
            self.db.scalars(
                candidates.order_by(Product.id).offset(offset).limit(limit)
            ).all()
        )
        ids = [product.id for product in products]
        if not ids:
            return [], total

        stock = self.inventory.stock_by_product(ids)
        series, active_days = self.inventory.sales_series(ids)
        pending_rows = self.db.execute(
            select(PurchaseItem.product_id, func.sum(PurchaseItem.quantity))
            .join(Purchase, Purchase.id == PurchaseItem.purchase_id)
            .where(Purchase.status == "draft", PurchaseItem.product_id.in_(ids))
            .group_by(PurchaseItem.product_id)
        )
        pending = {
            product_id: Decimal(quantity) for product_id, quantity in pending_rows
        }

        supplier_rows = self.db.execute(
            select(
                PurchaseItem.product_id,
                Supplier.id,
                Supplier.name,
                func.max(Purchase.purchase_date),
            )
            .join(Purchase, Purchase.id == PurchaseItem.purchase_id)
            .join(Supplier, Supplier.id == Purchase.supplier_id)
            .where(
                Purchase.status == "received",
                Supplier.is_active.is_(True),
                PurchaseItem.product_id.in_(ids),
            )
            .group_by(PurchaseItem.product_id, Supplier.id, Supplier.name)
        )
        preferred_supplier: dict[int, tuple[date, int, str]] = {}
        for product_key, supplier_id, supplier_name, last_purchase in supplier_rows:
            previous = preferred_supplier.get(product_key)
            if previous is None or last_purchase > previous[0]:
                preferred_supplier[product_key] = (
                    last_purchase,
                    supplier_id,
                    supplier_name,
                )

        items = []
        for product in products:
            on_hand = stock.get(product.id, Decimal("0"))
            pending_quantity = pending.get(product.id, Decimal("0"))
            observed_days = active_days.get(product.id, 0)
            has_demand = observed_days >= settings.ai_min_active_sales_days
            average = (
                sum(series[product.id]) / settings.ai_history_days
                if has_demand
                else 0.0
            )
            if has_demand:
                suggested = calculate_reorder_quantity(
                    average_daily_demand=average,
                    current_stock=on_hand,
                    pending_quantity=pending_quantity,
                    safety_stock_days=settings.ai_safety_stock_days,
                    target_coverage_days=settings.ai_target_coverage_days,
                )
                target = Decimal(str(average)) * Decimal(
                    settings.ai_target_coverage_days + settings.ai_safety_stock_days
                )
                if product.reorder_level > target:
                    suggested = max(
                        suggested,
                        product.reorder_level - on_hand - pending_quantity,
                    )
                coverage = float(on_hand / Decimal(str(average))) if average else None
            else:
                suggested = max(
                    Decimal("0"),
                    product.reorder_level - on_hand - pending_quantity,
                ).quantize(Decimal("0.001"))
                coverage = None
            if suggested <= 0:
                continue

            supplier = preferred_supplier.get(product.id)
            reason = (
                f"Projected demand requires replenishment to cover "
                f"{settings.ai_target_coverage_days} target days plus "
                f"{settings.ai_safety_stock_days} safety days."
                if has_demand
                else "Historical sales are insufficient; recommendation uses the configured product reorder level."
            )
            if pending_quantity > 0:
                reason += f" {pending_quantity} units are already in draft purchase orders."
            items.append(
                {
                    "product_id": product.id,
                    "product_name": product.name,
                    "current_stock": on_hand,
                    "pending_purchase_quantity": pending_quantity,
                    "average_daily_sales": round(average, 3) if has_demand else None,
                    "estimated_stock_coverage_days": (
                        round(coverage, 1) if coverage is not None else None
                    ),
                    "suggested_purchase_quantity": suggested,
                    "suggested_reorder_date": estimate_reorder_date(
                        current_stock=on_hand,
                        pending_quantity=pending_quantity,
                        average_daily_demand=average,
                        safety_stock_days=settings.ai_safety_stock_days,
                    ),
                    "supplier_id": supplier[1] if supplier else None,
                    "supplier_name": supplier[2] if supplier else None,
                    "recommendation_reason": reason,
                    "approval_required": True,
                }
            )
        return items, total
