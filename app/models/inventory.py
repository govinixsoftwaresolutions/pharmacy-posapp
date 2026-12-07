from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class OpeningStock(Base):
    __tablename__ = "opening_stocks"
    __table_args__ = (
        UniqueConstraint("product_id", "batch_id", name="uq_opening_stock_product_batch"),
        CheckConstraint("quantity >= 0", name="ck_opening_stock_quantity_nonnegative"),
        CheckConstraint("unit_cost >= 0", name="ck_opening_stock_cost_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), index=True
    )
    batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("medicine_batches.id", ondelete="RESTRICT"), index=True
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    notes: Mapped[str | None] = mapped_column(Text)

    product: Mapped["Product"] = relationship(back_populates="opening_stocks")
    batch: Mapped["MedicineBatch | None"] = relationship(
        back_populates="opening_stocks"
    )


class StockTransaction(Base):
    __tablename__ = "stock_transactions"
    __table_args__ = (
        CheckConstraint("quantity != 0", name="ck_stock_transaction_quantity_nonzero"),
        CheckConstraint(
            "transaction_type IN ('purchase', 'sale', 'return', 'adjustment', 'opening', "
            "'transfer_out', 'transfer_in', 'damage', 'expired_return', 'audit')",
            name="ck_stock_transaction_type",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), index=True
    )
    batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("medicine_batches.id", ondelete="RESTRICT"), index=True
    )
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True
    )
    transaction_type: Mapped[str] = mapped_column(String(20), index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    previous_quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    new_quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    reference_type: Mapped[str | None] = mapped_column(String(30))
    reference_id: Mapped[int | None] = mapped_column(index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    product: Mapped["Product"] = relationship(back_populates="stock_transactions")
    batch: Mapped["MedicineBatch | None"] = relationship(
        back_populates="stock_transactions"
    )
