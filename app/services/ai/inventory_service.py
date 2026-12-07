from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.inventory_forecast import forecast_inventory
from app.core.config import settings
from app.models import (
    MedicineBatch,
    Product,
    Sale,
    SaleItem,
    SalesReturn,
    SalesReturnItem,
)


class InventoryAIService:
    def __init__(self, db: Session):
        self.db = db

    def stock_by_product(self, product_ids: list[int] | None = None) -> dict[int, Decimal]:
        today = date.today()
        query = select(
            MedicineBatch.product_id,
            func.coalesce(func.sum(MedicineBatch.quantity_on_hand), 0),
        ).where(MedicineBatch.expiry_date > today)
        if product_ids is not None:
            if not product_ids:
                return {}
            query = query.where(MedicineBatch.product_id.in_(product_ids))
        query = query.group_by(MedicineBatch.product_id)
        return {product_id: Decimal(quantity) for product_id, quantity in self.db.execute(query)}

    def sales_series(
        self, product_ids: list[int], history_days: int | None = None
    ) -> tuple[dict[int, list[float]], dict[int, int]]:
        if not product_ids:
            return {}, {}
        days = history_days or settings.ai_history_days
        today = date.today()
        start = today - timedelta(days=days - 1)
        sales_rows = self.db.execute(
            select(
                SaleItem.product_id,
                Sale.sale_date,
                func.sum(SaleItem.quantity),
            )
            .join(Sale, Sale.id == SaleItem.sale_id)
            .where(
                Sale.status == "completed",
                Sale.sale_date >= start,
                Sale.sale_date <= today,
                SaleItem.product_id.in_(product_ids),
            )
            .group_by(SaleItem.product_id, Sale.sale_date)
        )
        returns_rows = self.db.execute(
            select(
                SaleItem.product_id,
                SalesReturn.return_date,
                func.sum(SalesReturnItem.quantity),
            )
            .join(
                SalesReturnItem,
                SalesReturnItem.sale_item_id == SaleItem.id,
            )
            .join(
                SalesReturn,
                SalesReturn.id == SalesReturnItem.sales_return_id,
            )
            .where(
                SalesReturn.restock.is_(True),
                SalesReturn.return_date >= start,
                SalesReturn.return_date <= today,
                SaleItem.product_id.in_(product_ids),
            )
            .group_by(SaleItem.product_id, SalesReturn.return_date)
        )
        daily: dict[int, dict[date, float]] = defaultdict(dict)
        for product_id, sale_date, quantity in sales_rows:
            daily[product_id][sale_date] = float(quantity)
        for product_id, return_date, quantity in returns_rows:
            daily[product_id][return_date] = daily[product_id].get(return_date, 0) - float(
                quantity
            )

        series: dict[int, list[float]] = {}
        active_days: dict[int, int] = {}
        for product_id in product_ids:
            values = [
                max(0.0, daily[product_id].get(start + timedelta(days=index), 0.0))
                for index in range(days)
            ]
            series[product_id] = values
            active_days[product_id] = sum(value > 0 for value in values)
        return series, active_days

    def forecasts(
        self, *, offset: int = 0, limit: int = 100, product_id: int | None = None
    ) -> tuple[list[dict], int]:
        query = select(Product).where(Product.is_active.is_(True))
        if product_id is not None:
            query = query.where(Product.id == product_id)
        total = self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        products = list(
            self.db.scalars(query.order_by(Product.id).offset(offset).limit(limit)).all()
        )
        ids = [product.id for product in products]
        stock = self.stock_by_product(ids)
        series, active_days = self.sales_series(ids)
        items = []
        for product in products:
            result = forecast_inventory(
                product_id=product.id,
                product_name=product.name,
                current_stock=stock.get(product.id, Decimal("0")),
                daily_sales=series.get(product.id, []),
                active_sales_days=active_days.get(product.id, 0),
                minimum_active_sales_days=settings.ai_min_active_sales_days,
                reorder_level=product.reorder_level,
                safety_stock_days=settings.ai_safety_stock_days,
                target_coverage_days=settings.ai_target_coverage_days,
            )
            result["current_stock"] = stock.get(product.id, Decimal("0"))
            items.append(result)
        return items, total

    def get_products(self, *, offset: int, limit: int, product_id: int | None = None):
        query = select(Product).where(Product.is_active.is_(True))
        if product_id is not None:
            query = query.where(Product.id == product_id)
        total = self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        products = list(
            self.db.scalars(query.order_by(Product.id).offset(offset).limit(limit)).all()
        )
        return products, total
