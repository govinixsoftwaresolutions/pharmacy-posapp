from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.sales_forecast import analyze_seasonality, forecast_sales
from app.core.config import settings
from app.models import Product, Sale, SaleItem
from app.services.ai.inventory_service import InventoryAIService


class SalesAnalysisService:
    def __init__(self, db: Session):
        self.db = db
        self.inventory = InventoryAIService(db)

    def forecasts(
        self, *, offset: int, limit: int, product_id: int | None = None
    ) -> tuple[list[dict], int]:
        products, total = self.inventory.get_products(
            offset=offset, limit=limit, product_id=product_id
        )
        ids = [product.id for product in products]
        series, active_days = self.inventory.sales_series(ids)
        seasonal_history = self.seasonal_history(ids)
        items = [
            {
                **forecast_sales(
                    product_id=product.id,
                    product_name=product.name,
                    daily_units=series.get(product.id, []),
                    active_sales_days=active_days.get(product.id, 0),
                    minimum_active_sales_days=settings.ai_min_active_sales_days,
                ),
                "seasonal_analysis_available": seasonal_history[product.id][
                    "available"
                ],
                "seasonal_peak_months": seasonal_history[product.id]["peak_months"],
            }
            for product in products
        ]
        return items, total

    def seasonal_history(self, product_ids: list[int]) -> dict[int, dict]:
        if not product_ids:
            return {}
        today = date.today()
        current_month = today.replace(day=1)
        first_month = current_month
        for _ in range(23):
            first_month = (first_month - timedelta(days=1)).replace(day=1)
        rows = self.db.execute(
            select(SaleItem.product_id, Sale.sale_date, func.sum(SaleItem.quantity))
            .join(Sale, Sale.id == SaleItem.sale_id)
            .where(
                Sale.status == "completed",
                Sale.sale_date >= first_month,
                Sale.sale_date <= today,
                SaleItem.product_id.in_(product_ids),
            )
            .group_by(SaleItem.product_id, Sale.sale_date)
        )
        monthly: dict[int, dict[date, float]] = {
            product_id: {} for product_id in product_ids
        }
        for product_key, sale_date, quantity in rows:
            month = sale_date.replace(day=1)
            monthly[product_key][month] = (
                monthly[product_key].get(month, 0.0) + float(quantity)
            )
        return {
            product_id: analyze_seasonality(values, today=today)
            for product_id, values in monthly.items()
        }

    def monthly_trend(self, *, months: int = 12) -> list[dict]:
        today = date.today()
        this_month = today.replace(day=1)
        first_month = this_month
        for _ in range(months - 1):
            first_month = (first_month - timedelta(days=1)).replace(day=1)
        rows = self.db.execute(
            select(
                Sale.sale_date,
                func.sum(SaleItem.quantity),
                func.count(func.distinct(Sale.id)),
            )
            .join(SaleItem, SaleItem.sale_id == Sale.id)
            .where(
                Sale.status == "completed",
                Sale.sale_date >= first_month,
                Sale.sale_date <= today,
            )
            .group_by(Sale.sale_date)
            .order_by(Sale.sale_date)
        )
        monthly: dict[date, dict] = {}
        for sale_date, quantity, count in rows:
            month = sale_date.replace(day=1)
            bucket = monthly.setdefault(
                month, {"month": month, "quantity": 0.0, "sales_count": 0}
            )
            bucket["quantity"] += float(quantity or 0)
            bucket["sales_count"] += count
        first_month = this_month
        for _ in range(months - 1):
            first_month = (first_month - timedelta(days=1)).replace(day=1)
        result = []
        previous_quantity: float | None = None
        month = first_month
        for _ in range(months):
            bucket = monthly.get(
                month,
                {"month": month, "quantity": 0.0, "sales_count": 0},
            )
            bucket["growth_percent"] = (
                round(
                    (bucket["quantity"] - previous_quantity)
                    / previous_quantity
                    * 100,
                    2,
                )
                if previous_quantity is not None and previous_quantity > 0
                else None
            )
            result.append(bucket)
            previous_quantity = bucket["quantity"]
            month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        return result

    def sales_totals(self, start: date, end: date) -> tuple[int, Decimal]:
        count, total = self.db.execute(
            select(
                func.count(Sale.id),
                func.coalesce(func.sum(Sale.total_amount), 0),
            ).where(
                Sale.status == "completed",
                Sale.sale_date >= start,
                Sale.sale_date <= end,
            )
        ).one()
        return count, Decimal(total)

    def top_selling(self, *, days: int = 30, limit: int = 10) -> list[dict]:
        today = date.today()
        start = today - timedelta(days=days - 1)
        rows = self.db.execute(
            select(
                Product.id,
                Product.name,
                func.sum(SaleItem.quantity),
            )
            .join(SaleItem, SaleItem.product_id == Product.id)
            .join(Sale, Sale.id == SaleItem.sale_id)
            .where(
                Product.is_active.is_(True),
                Sale.status == "completed",
                Sale.sale_date >= start,
                Sale.sale_date <= today,
            )
            .group_by(Product.id, Product.name)
            .order_by(func.sum(SaleItem.quantity).desc(), Product.id)
            .limit(limit)
        )
        return [
            {"product_id": product_id, "product_name": name, "quantity": float(quantity)}
            for product_id, name, quantity in rows
        ]
