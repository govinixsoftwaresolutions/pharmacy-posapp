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


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    products: Mapped[list["Product"]] = relationship(
        back_populates="category", passive_deletes="all"
    )


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("reorder_level >= 0", name="ck_products_reorder_level_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), index=True
    )
    sku: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    generic_name: Mapped[str | None] = mapped_column(String(200))
    manufacturer: Mapped[str | None] = mapped_column(String(200))
    brand_id: Mapped[int | None] = mapped_column(
        ForeignKey("brands.id", ondelete="SET NULL"), index=True
    )
    generic_name_id: Mapped[int | None] = mapped_column(
        ForeignKey("generic_names.id", ondelete="SET NULL"), index=True
    )
    manufacturer_id: Mapped[int | None] = mapped_column(
        ForeignKey("manufacturers.id", ondelete="SET NULL"), index=True
    )
    unit_id: Mapped[int | None] = mapped_column(
        ForeignKey("units.id", ondelete="SET NULL"), index=True
    )
    dosage_form: Mapped[str | None] = mapped_column(String(80))
    strength: Mapped[str | None] = mapped_column(String(80))
    hsn_code_id: Mapped[int | None] = mapped_column(
        ForeignKey("hsn_codes.id", ondelete="SET NULL"), index=True
    )
    gst_rate_id: Mapped[int | None] = mapped_column(
        ForeignKey("gst_rates.id", ondelete="SET NULL"), index=True
    )
    gst_percentage: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), default=0, server_default="0"
    )
    mrp: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=0, server_default="0"
    )
    purchase_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=0, server_default="0"
    )
    selling_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=0, server_default="0"
    )
    minimum_stock: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    maximum_stock: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    safety_stock: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    product_image_path: Mapped[str | None] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(String(32), default="unit", server_default="unit")
    reorder_level: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), default=0, server_default="0"
    )
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    category: Mapped[Category] = relationship(back_populates="products")
    barcode_record: Mapped["ProductBarcode | None"] = relationship(
        back_populates="product", uselist=False, cascade="all, delete-orphan"
    )
    hsn_code: Mapped["HsnCode | None"] = relationship()
    gst_rate: Mapped["GstRate | None"] = relationship()
    batches: Mapped[list["MedicineBatch"]] = relationship(back_populates="product")
    purchase_items: Mapped[list["PurchaseItem"]] = relationship(back_populates="product")
    sale_items: Mapped[list["SaleItem"]] = relationship(back_populates="product")
    stock_transactions: Mapped[list["StockTransaction"]] = relationship(
        back_populates="product"
    )
    opening_stocks: Mapped[list["OpeningStock"]] = relationship(
        back_populates="product"
    )

    @property
    def barcode(self) -> str | None:
        return self.barcode_record.barcode if self.barcode_record else None


class MedicineBatch(Base):
    __tablename__ = "medicine_batches"
    __table_args__ = (
        UniqueConstraint("product_id", "batch_number", name="uq_batch_product_number"),
        CheckConstraint("quantity_received >= 0", name="ck_batch_received_nonnegative"),
        CheckConstraint("quantity_on_hand >= 0", name="ck_batch_on_hand_nonnegative"),
        CheckConstraint("purchase_price >= 0", name="ck_batch_purchase_price_nonnegative"),
        CheckConstraint("mrp >= 0", name="ck_batch_mrp_nonnegative"),
        CheckConstraint("selling_price >= 0", name="ck_batch_selling_price_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), index=True
    )
    batch_number: Mapped[str] = mapped_column(String(100))
    manufacture_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date] = mapped_column(Date, index=True)
    quantity_received: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    quantity_on_hand: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    mrp: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    selling_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    product: Mapped[Product] = relationship(back_populates="batches")
    purchase_items: Mapped[list["PurchaseItem"]] = relationship(
        back_populates="batch"
    )
    sale_items: Mapped[list["SaleItem"]] = relationship(back_populates="batch")
    stock_transactions: Mapped[list["StockTransaction"]] = relationship(
        back_populates="batch"
    )
    opening_stocks: Mapped[list["OpeningStock"]] = relationship(
        back_populates="batch"
    )
