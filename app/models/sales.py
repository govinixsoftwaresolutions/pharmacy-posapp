from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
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


class Sale(Base):
    __tablename__ = "sales"
    __table_args__ = (
        CheckConstraint("subtotal >= 0", name="ck_sale_subtotal_nonnegative"),
        CheckConstraint("discount_amount >= 0", name="ck_sale_discount_nonnegative"),
        CheckConstraint("tax_amount >= 0", name="ck_sale_tax_nonnegative"),
        CheckConstraint("total_amount >= 0", name="ck_sale_total_nonnegative"),
        CheckConstraint("amount_paid >= 0", name="ck_sale_paid_nonnegative"),
        CheckConstraint(
            "loyalty_redeemed_points >= 0", name="ck_sale_loyalty_redeemed_nonnegative"
        ),
        CheckConstraint(
            "loyalty_earned_points >= 0", name="ck_sale_loyalty_earned_nonnegative"
        ),
        CheckConstraint(
            "payment_mode IN ('CASH', 'UPI', 'CARD', 'BANK_TRANSFER', 'CREDIT')",
            name="ck_sale_payment_mode",
        ),
        CheckConstraint(
            "refund_status IN ('not_refunded', 'pending', 'refunded')",
            name="ck_sale_refund_status",
        ),
        UniqueConstraint("idempotency_key", name="uq_sales_idempotency_key"),
        CheckConstraint(
            "status IN ('completed', 'voided', 'refunded')", name="ck_sale_status"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sale_number: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    customer_id: Mapped[int | None] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), index=True
    )
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True
    )
    sale_date: Mapped[date] = mapped_column(Date, index=True)
    doctor_name: Mapped[str | None] = mapped_column(String(200))
    prescription_number: Mapped[str | None] = mapped_column(String(100))
    patient_name: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(
        String(20), default="completed", server_default="completed"
    )
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    bill_discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=0, server_default="0"
    )
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=0, server_default="0"
    )
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    amount_paid: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    loyalty_redeemed_points: Mapped[int] = mapped_column(default=0, server_default="0")
    loyalty_earned_points: Mapped[int] = mapped_column(default=0, server_default="0")
    payment_mode: Mapped[str] = mapped_column(
        String(20), nullable=False, default="CASH", server_default="CASH"
    )
    taxable_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    cgst_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    sgst_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    igst_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    round_off: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    is_interstate: Mapped[bool] = mapped_column(default=False, server_default="false")
    prices_include_tax: Mapped[bool] = mapped_column(default=False, server_default="false")
    idempotency_key: Mapped[str | None] = mapped_column(String(255))
    idempotency_fingerprint: Mapped[str | None] = mapped_column(String(64))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    refund_status: Mapped[str] = mapped_column(
        String(20), default="not_refunded", server_default="not_refunded"
    )
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    customer: Mapped["Customer | None"] = relationship(back_populates="sales")
    warehouse: Mapped["Warehouse"] = relationship()
    items: Mapped[list["SaleItem"]] = relationship(
        back_populates="sale", cascade="all, delete-orphan"
    )
    payments: Mapped[list["Payment"]] = relationship(back_populates="sale")
    returns: Mapped[list["SalesReturn"]] = relationship(back_populates="sale")

    @property
    def change_due(self) -> Decimal:
        return max(self.paid_amount - self.total_amount, Decimal("0.00"))

    @property
    def balance_amount(self) -> Decimal:
        return self.unpaid_balance

    @property
    def unpaid_balance(self) -> Decimal:
        if self.status == "voided":
            return Decimal("0.00")
        return max(
            (self.total_amount or Decimal("0.00")) - self.paid_amount,
            Decimal("0.00"),
        )

    @property
    def sale_id(self) -> int:
        return self.id

    @property
    def paid_amount(self) -> Decimal:
        return self.amount_paid or Decimal("0.00")

    @property
    def payment_status(self) -> str:
        if self.status == "voided":
            return "PARTIAL" if self.paid_amount > 0 else "UNPAID"
        if self.balance_amount == 0:
            return "PAID"
        if self.paid_amount > 0:
            return "PARTIAL"
        return "UNPAID"

    @property
    def invoice_number(self) -> str:
        return self.sale_number

    @property
    def invoice_date(self) -> datetime:
        return self.created_at

    @property
    def customer_name(self) -> str | None:
        return self.customer.name if self.customer else None

    @property
    def customer_mobile(self) -> str | None:
        return self.customer.phone if self.customer else None


class SaleItem(Base):
    __tablename__ = "sale_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_sale_item_quantity_positive"),
        CheckConstraint("unit_price >= 0", name="ck_sale_item_price_nonnegative"),
        CheckConstraint("line_total >= 0", name="ck_sale_item_total_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sale_id: Mapped[int] = mapped_column(
        ForeignKey("sales.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), index=True
    )
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("medicine_batches.id", ondelete="RESTRICT"), index=True
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    mrp: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    taxable_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")

    sale: Mapped[Sale] = relationship(back_populates="items")
    product: Mapped["Product"] = relationship(back_populates="sale_items")
    batch: Mapped["MedicineBatch"] = relationship(back_populates="sale_items")
    taxes: Mapped[list["SaleItemTax"]] = relationship(
        back_populates="sale_item", cascade="all, delete-orphan"
    )
    returns: Mapped[list["SalesReturnItem"]] = relationship(
        back_populates="sale_item"
    )

    @property
    def returned_quantity(self) -> Decimal:
        return sum((item.quantity for item in self.returns), Decimal("0"))

    @property
    def product_name(self) -> str:
        return self.product.name

    @property
    def batch_number(self) -> str:
        return self.batch.batch_number

    @property
    def expiry_date(self) -> date:
        return self.batch.expiry_date

    @property
    def gst_percentage(self) -> Decimal:
        return self.taxes[0].gst_rate if self.taxes else Decimal("0")


class SaleItemTax(Base):
    __tablename__ = "sale_item_taxes"

    id: Mapped[int] = mapped_column(primary_key=True)
    sale_item_id: Mapped[int] = mapped_column(
        ForeignKey("sale_items.id", ondelete="CASCADE"), index=True
    )
    hsn_code: Mapped[str | None] = mapped_column(String(8))
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    cgst_percentage: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    sgst_percentage: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    igst_percentage: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    taxable_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    cgst_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    sgst_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    igst_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    sale_item: Mapped[SaleItem] = relationship(back_populates="taxes")


class SalesReturn(Base):
    __tablename__ = "sales_returns"
    __table_args__ = (
        CheckConstraint("total_amount >= 0", name="ck_sales_return_total_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sale_id: Mapped[int] = mapped_column(
        ForeignKey("sales.id", ondelete="RESTRICT"), index=True
    )
    return_date: Mapped[date] = mapped_column(Date, index=True)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    restock: Mapped[bool] = mapped_column(default=False, server_default="false")
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    sale: Mapped[Sale] = relationship(back_populates="returns")
    items: Mapped[list["SalesReturnItem"]] = relationship(
        back_populates="sales_return", cascade="all, delete-orphan"
    )


class SalesReturnItem(Base):
    __tablename__ = "sales_return_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_sales_return_item_quantity_positive"),
        CheckConstraint(
            "line_total >= 0", name="ck_sales_return_item_total_nonnegative"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sales_return_id: Mapped[int] = mapped_column(
        ForeignKey("sales_returns.id", ondelete="CASCADE"), index=True
    )
    sale_item_id: Mapped[int] = mapped_column(
        ForeignKey("sale_items.id", ondelete="RESTRICT"), index=True
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    sales_return: Mapped[SalesReturn] = relationship(back_populates="items")
    sale_item: Mapped[SaleItem] = relationship(back_populates="returns")
