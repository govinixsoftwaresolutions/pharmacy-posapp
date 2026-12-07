from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.slow_moving_analysis import analyze_movement
from app.core.config import settings
from app.models import MedicineBatch, Product
from app.services.ai.inventory_service import InventoryAIService


class SlowMovingAIService:
    def __init__(self, db: Session):
        self.db = db
        self.inventory = InventoryAIService(db)

    def analyze(
        self, *, offset: int, limit: int, product_id: int | None = None
    ) -> tuple[list[dict], int]:
        products, total = self.inventory.get_products(
            offset=offset, limit=limit, product_id=product_id
        )
        ids = [product.id for product in products]
        if not ids:
            return [], total
        today = date.today()
        stock = self.inventory.stock_by_product(ids)
        series, active_days = self.inventory.sales_series(ids)
        values = self.db.execute(
            select(
                MedicineBatch.product_id,
                func.sum(
                    MedicineBatch.quantity_on_hand * MedicineBatch.purchase_price
                ),
            )
            .where(
                MedicineBatch.product_id.in_(ids),
                MedicineBatch.expiry_date > today,
            )
            .group_by(MedicineBatch.product_id)
        )
        held_value = {product_key: Decimal(value) for product_key, value in values}
        expiry_values = self.db.execute(
            select(
                MedicineBatch.product_id,
                func.sum(
                    MedicineBatch.quantity_on_hand * MedicineBatch.purchase_price
                ),
            )
            .where(
                MedicineBatch.product_id.in_(ids),
                MedicineBatch.quantity_on_hand > 0,
                MedicineBatch.expiry_date <= today + timedelta(days=90),
            )
            .group_by(MedicineBatch.product_id)
        )
        potential_loss = {
            product_key: Decimal(value) for product_key, value in expiry_values
        }

        items = []
        for product in products:
            quantity = stock.get(product.id, Decimal("0"))
            sales_quantity = Decimal(str(sum(series.get(product.id, []))))
            observation_days = min(
                settings.ai_history_days,
                max((today - product.created_at.date()).days + 1, 0),
            )
            movement = analyze_movement(
                current_stock=quantity,
                sales_quantity=sales_quantity,
                active_sales_days=active_days.get(product.id, 0),
                observation_days=observation_days,
                non_moving_days=settings.ai_slow_moving_days,
                slow_sales_days=settings.ai_slow_sales_days,
            )
            items.append(
                {
                    "product_id": product.id,
                    "product_name": product.name,
                    "current_stock": quantity,
                    "sales_quantity": sales_quantity.quantize(Decimal("0.001")),
                    "active_sales_days": active_days.get(product.id, 0),
                    "observation_days": observation_days,
                    "stock_value_at_cost": held_value.get(
                        product.id, Decimal("0")
                    ).quantize(Decimal("0.01")),
                    "status": movement["status"],
                    "stock_holding_risk": movement["stock_holding_risk"],
                    "dead_stock": movement["dead_stock"],
                    "potential_expiry_loss": potential_loss.get(
                        product.id, Decimal("0")
                    ).quantize(Decimal("0.01")),
                    "recommendation_reason": movement["reason"],
                }
            )
        return items, total
