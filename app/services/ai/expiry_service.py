from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.ai.expiry_prediction import classify_expiry, estimated_expiry_value
from app.core.config import settings
from app.models import MedicineBatch, Product
from app.services.ai.inventory_service import InventoryAIService


class ExpiryAIService:
    def __init__(self, db: Session):
        self.db = db

    def analyze(
        self,
        *,
        offset: int,
        limit: int,
        risk: str | None = None,
        product_id: int | None = None,
    ) -> tuple[dict, list[dict], int]:
        today = date.today()
        base = (
            select(MedicineBatch, Product)
            .join(Product)
            .where(MedicineBatch.quantity_on_hand > 0)
        )
        if product_id is not None:
            base = base.where(Product.id == product_id)
        summary_query = select(
            func.coalesce(
                func.sum(
                    case(
                        (MedicineBatch.expiry_date <= today, 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            MedicineBatch.expiry_date.between(
                                today + timedelta(days=1), today + timedelta(days=30)
                            ),
                            1,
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
                            MedicineBatch.expiry_date.between(
                                today + timedelta(days=1), today + timedelta(days=60)
                            ),
                            1,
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
                            MedicineBatch.expiry_date.between(
                                today + timedelta(days=1), today + timedelta(days=90)
                            ),
                            1,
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
                            MedicineBatch.expiry_date <= today + timedelta(days=90),
                            MedicineBatch.quantity_on_hand
                            * MedicineBatch.purchase_price,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
        ).select_from(MedicineBatch).join(
            Product, Product.id == MedicineBatch.product_id
        ).where(MedicineBatch.quantity_on_hand > 0)
        if product_id is not None:
            summary_query = summary_query.where(Product.id == product_id)
        (
            expired_count,
            expiring_30,
            expiring_60,
            expiring_90,
            total_value,
        ) = self.db.execute(summary_query).one()

        if risk == "expired":
            base = base.where(MedicineBatch.expiry_date <= today)
        elif risk == "high":
            base = base.where(
                MedicineBatch.expiry_date > today,
                MedicineBatch.expiry_date <= today + timedelta(days=30),
            )
        elif risk == "medium":
            base = base.where(
                MedicineBatch.expiry_date > today + timedelta(days=30),
                MedicineBatch.expiry_date <= today + timedelta(days=60),
            )
        elif risk == "low":
            base = base.where(
                MedicineBatch.expiry_date > today + timedelta(days=60),
                MedicineBatch.expiry_date <= today + timedelta(days=90),
            )
        elif risk == "none":
            base = base.where(MedicineBatch.expiry_date > today + timedelta(days=90))
        elif risk is not None:
            raise ValueError(f"Unknown expiry risk filter: {risk}")

        count_query = select(func.count()).select_from(base.subquery())
        total = self.db.scalar(count_query) or 0
        rows = list(
            self.db.execute(
                base.order_by(MedicineBatch.expiry_date, MedicineBatch.id)
                .offset(offset)
                .limit(limit)
            )
        )
        product_ids = list({product.id for _, product in rows})
        _, active_sales_days = InventoryAIService(self.db).sales_series(product_ids)
        filtered = []
        for batch, product in rows:
            prediction = classify_expiry(expiry_date=batch.expiry_date, today=today)
            observation_days = min(
                settings.ai_history_days,
                max((today - product.created_at.date()).days + 1, 0),
            )
            slow_moving = observation_days >= settings.ai_slow_moving_days and (
                active_sales_days.get(product.id, 0) <= settings.ai_slow_sales_days
            )
            recommendation = prediction["recommendation"]
            if slow_moving and prediction["risk"] != "expired":
                recommendation = (
                    "Slow-moving stock: review approved near-expiry handling and "
                    "supplier return options. Do not sell after expiry."
                )
            filtered.append(
                {
                    "product_id": product.id,
                    "product_name": product.name,
                    "batch_id": batch.id,
                    "batch_number": batch.batch_number,
                    "expiry_date": batch.expiry_date,
                    "days_until_expiry": prediction["days_until_expiry"],
                    "quantity_on_hand": batch.quantity_on_hand,
                    "estimated_stock_value": estimated_expiry_value(
                        batch.quantity_on_hand, batch.purchase_price
                    ),
                    "risk": prediction["risk"],
                    "slow_moving": slow_moving,
                    "recommendation": recommendation,
                }
            )

        return (
            {
                "expired_batches": expired_count,
                "expiring_within_30_days": expiring_30,
                "expiring_within_60_days": expiring_60,
                "expiring_within_90_days": expiring_90,
                "estimated_expiry_stock_value": Decimal(total_value).quantize(
                    Decimal("0.01")
                ),
            },
            filtered,
            total,
        )
