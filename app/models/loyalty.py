from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class LoyaltySetting(Base):
    __tablename__ = "loyalty_settings"
    __table_args__ = (
        CheckConstraint(
            "points_per_currency > 0", name="ck_loyalty_points_per_currency_positive"
        ),
        CheckConstraint(
            "redemption_value > 0", name="ck_loyalty_redemption_value_positive"
        ),
        UniqueConstraint("warehouse_id", name="uq_loyalty_settings_warehouse"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="CASCADE"), index=True
    )
    is_enabled: Mapped[bool] = mapped_column(default=False, server_default="false")
    points_per_currency: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("0.0100"), server_default="0.0100"
    )
    redemption_value: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("1.0000"), server_default="1.0000"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    warehouse: Mapped["Warehouse"] = relationship()


class LoyaltyTransaction(Base):
    __tablename__ = "loyalty_transactions"
    __table_args__ = (
        CheckConstraint("points_delta != 0", name="ck_loyalty_points_delta_nonzero"),
        CheckConstraint(
            "transaction_type IN ('EARN', 'REDEEM', 'REVERSAL', 'ADJUSTMENT')",
            name="ck_loyalty_transaction_type",
        ),
        CheckConstraint(
            "(transaction_type = 'EARN' AND points_delta > 0) OR "
            "(transaction_type = 'REDEEM' AND points_delta < 0) OR "
            "(transaction_type IN ('REVERSAL', 'ADJUSTMENT') AND points_delta != 0)",
            name="ck_loyalty_transaction_sign",
        ),
        UniqueConstraint("reference_key", name="uq_loyalty_reference_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), index=True
    )
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True
    )
    sale_id: Mapped[int] = mapped_column(
        ForeignKey("sales.id", ondelete="RESTRICT"), index=True
    )
    sales_return_id: Mapped[int | None] = mapped_column(
        ForeignKey("sales_returns.id", ondelete="RESTRICT"), index=True
    )
    transaction_type: Mapped[str] = mapped_column(String(32))
    points_delta: Mapped[int] = mapped_column(Integer)
    reference_key: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    customer: Mapped["Customer"] = relationship()
    sale: Mapped["Sale"] = relationship()
    sales_return: Mapped["SalesReturn | None"] = relationship()
    created_by_user: Mapped["User | None"] = relationship()

    @property
    def points(self) -> int:
        return abs(self.points_delta)

    @property
    def invoice_id(self) -> int:
        return self.sale_id

    @property
    def transaction_date(self) -> datetime:
        return self.created_at
