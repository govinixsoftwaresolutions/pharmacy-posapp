from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Numeric,
    Date,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Purchase(Base):
    __tablename__ = "purchases"
    __table_args__ = (
        UniqueConstraint("supplier_id", "invoice_number", name="uq_purchase_supplier_invoice"),
        CheckConstraint("subtotal >= 0", name="ck_purchase_subtotal_nonnegative"),
        CheckConstraint(
            "discount_amount >= 0", name="ck_purchase_discount_nonnegative"
        ),
        CheckConstraint("tax_amount >= 0", name="ck_purchase_tax_nonnegative"),
        CheckConstraint("total_amount >= 0", name="ck_purchase_total_nonnegative"),
        CheckConstraint("amount_paid >= 0", name="ck_purchase_paid_nonnegative"),
        CheckConstraint(
            "status IN ('draft', 'received', 'cancelled')",
            name="ck_purchase_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(
        ForeignKey("suppliers.id", ondelete="RESTRICT"), index=True
    )
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True
    )
    invoice_number: Mapped[str | None] = mapped_column(String(100))
    purchase_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft")
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=0, server_default="0"
    )
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    amount_paid: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    is_interstate: Mapped[bool] = mapped_column(default=False, server_default="false")
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    supplier: Mapped["Supplier"] = relationship(back_populates="purchases")
    warehouse: Mapped["Warehouse"] = relationship()
    items: Mapped[list["PurchaseItem"]] = relationship(
        back_populates="purchase", cascade="all, delete-orphan"
    )
    payments: Mapped[list["Payment"]] = relationship(back_populates="purchase")


class PurchaseItem(Base):
    __tablename__ = "purchase_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_purchase_item_quantity_positive"),
        CheckConstraint("unit_cost >= 0", name="ck_purchase_item_cost_nonnegative"),
        CheckConstraint(
            "free_quantity >= 0", name="ck_purchase_item_free_quantity_nonnegative"
        ),
        CheckConstraint(
            "discount_amount >= 0", name="ck_purchase_item_discount_nonnegative"
        ),
        CheckConstraint(
            "taxable_amount >= 0", name="ck_purchase_item_taxable_nonnegative"
        ),
        CheckConstraint("cgst_amount >= 0", name="ck_purchase_item_cgst_nonnegative"),
        CheckConstraint("sgst_amount >= 0", name="ck_purchase_item_sgst_nonnegative"),
        CheckConstraint("igst_amount >= 0", name="ck_purchase_item_igst_nonnegative"),
        CheckConstraint("line_total >= 0", name="ck_purchase_item_total_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    purchase_id: Mapped[int] = mapped_column(
        ForeignKey("purchases.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), index=True
    )
    batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("medicine_batches.id", ondelete="RESTRICT"), index=True
    )
    batch_number: Mapped[str | None] = mapped_column(String(100))
    manufacture_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    free_quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    mrp: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    selling_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=0, server_default="0"
    )
    gst_rate_id: Mapped[int | None] = mapped_column(
        ForeignKey("gst_rates.id", ondelete="RESTRICT"), index=True
    )
    taxable_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=0, server_default="0"
    )
    cgst_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=0, server_default="0"
    )
    sgst_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=0, server_default="0"
    )
    igst_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=0, server_default="0"
    )
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    purchase: Mapped[Purchase] = relationship(back_populates="items")
    product: Mapped["Product"] = relationship(back_populates="purchase_items")
    batch: Mapped["MedicineBatch | None"] = relationship(
        back_populates="purchase_items"
    )
    gst_rate: Mapped["GstRate | None"] = relationship()
