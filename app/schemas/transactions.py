from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from app.schemas.payment import PaymentMode, PaymentStatus


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PurchaseOrderItemCreate(BaseModel):
    product_id: int = Field(gt=0)
    batch_number: str = Field(min_length=1, max_length=100)
    manufacture_date: date | None = None
    expiry_date: date
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    free_quantity: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=12, decimal_places=3
    )
    unit_cost: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    mrp: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    selling_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    discount_amount: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=12, decimal_places=2
    )
    gst_rate_id: int | None = Field(default=None, gt=0)

    @field_validator("batch_number")
    @classmethod
    def batch_number_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Batch number is required.")
        return value

    @model_validator(mode="after")
    def validate_batch_and_discount(self):
        if self.manufacture_date and self.expiry_date <= self.manufacture_date:
            raise ValueError("Expiry date must be later than manufacture date.")
        if self.discount_amount > self.quantity * self.unit_cost:
            raise ValueError("Discount cannot exceed the purchase line amount.")
        return self


class PurchaseOrderCreate(BaseModel):
    supplier_id: int = Field(gt=0)
    warehouse_id: int | None = Field(default=None, gt=0)
    invoice_number: str | None = Field(default=None, max_length=100)
    purchase_date: date = Field(default_factory=date.today)
    tax_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    is_interstate: bool = False
    notes: str | None = None
    items: list[PurchaseOrderItemCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def reject_duplicate_product_batches(self):
        seen: set[tuple[int, str]] = set()
        for item in self.items:
            key = (item.product_id, item.batch_number.casefold())
            if key in seen:
                raise ValueError(
                    f"Batch '{item.batch_number}' is listed more than once for the same product."
                )
            seen.add(key)
        return self


class PurchaseOrderItemRead(ORMModel):
    id: int
    product_id: int
    batch_id: int | None
    batch_number: str | None
    manufacture_date: date | None
    expiry_date: date | None
    quantity: Decimal
    free_quantity: Decimal
    unit_cost: Decimal
    mrp: Decimal | None
    selling_price: Decimal | None
    discount_amount: Decimal
    gst_rate_id: int | None
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    line_total: Decimal


class PurchaseOrderRead(ORMModel):
    id: int
    supplier_id: int
    warehouse_id: int
    invoice_number: str | None
    purchase_date: date
    status: str
    subtotal: Decimal
    discount_amount: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    amount_paid: Decimal
    is_interstate: bool
    notes: str | None
    created_at: datetime
    updated_at: datetime
    items: list[PurchaseOrderItemRead]


class PurchaseOrderImportItemPreview(BaseModel):
    row_number: int
    product_id: Any = None
    sku: Any = None
    product_name: Any = None
    batch_number: Any = None
    manufacture_date: Any = None
    expiry_date: Any = None
    quantity: Any = None
    free_quantity: Any = None
    purchase_price: Any = None
    selling_price: Any = None
    mrp: Any = None
    discount_amount: Any = None
    validation_errors: list[str] = Field(default_factory=list)
    matched_product_id: int | None = None
    matched_product_name: str | None = None


class PurchaseOrderImportPreview(BaseModel):
    total_rows: int
    valid_rows: int
    invalid_rows: int
    items: list[PurchaseOrderImportItemPreview]


class SaleItemCreate(BaseModel):
    batch_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    unit_price: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2
    )


class SaleCreate(BaseModel):
    sale_number: str | None = Field(default=None, min_length=1, max_length=100)
    customer_id: int | None = Field(default=None, gt=0)
    warehouse_id: int | None = Field(default=None, gt=0)
    sale_date: date = Field(default_factory=date.today)
    patient_name: str | None = Field(default=None, max_length=200)
    doctor_name: str | None = Field(default=None, max_length=200)
    prescription_number: str | None = Field(default=None, max_length=100)
    discount_amount: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=12, decimal_places=2
    )
    tax_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    total_amount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    amount_paid: Decimal = Field(
        default=Decimal("0"),
        ge=0,
        max_digits=12,
        decimal_places=2,
        validation_alias=AliasChoices("amount_paid", "paid_amount"),
    )
    payment_mode: PaymentMode = PaymentMode.CASH
    payment_reference_number: str | None = Field(default=None, max_length=100)
    payment_notes: str | None = None
    notes: str | None = None
    items: list[SaleItemCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def credit_mode_must_be_unpaid(self):
        if self.payment_mode == PaymentMode.CREDIT:
            if self.amount_paid != 0:
                raise ValueError("CREDIT payment mode requires paid_amount to be zero.")
            if self.customer_id is None:
                raise ValueError("CREDIT payment mode requires a customer.")
        return self


class SaleItemRead(ORMModel):
    id: int
    product_id: int
    batch_id: int
    product_name: str
    batch_number: str
    expiry_date: date
    quantity: Decimal
    mrp: Decimal
    unit_price: Decimal
    line_total: Decimal
    discount_amount: Decimal = Decimal("0")
    taxable_amount: Decimal = Decimal("0")
    tax_amount: Decimal = Decimal("0")
    gst_percentage: Decimal = Decimal("0")
    returned_quantity: Decimal = Decimal("0")
    taxes: list["SaleItemTaxRead"] = Field(default_factory=list)

    @computed_field
    @property
    def selling_price(self) -> Decimal:
        return self.unit_price


class SaleItemTaxRead(ORMModel):
    id: int
    hsn_code: str | None
    gst_rate: Decimal
    cgst_percentage: Decimal
    sgst_percentage: Decimal
    igst_percentage: Decimal
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal


class PaymentRead(ORMModel):
    id: int
    payment_method: str
    amount: Decimal
    paid_at: datetime
    reference_number: str | None
    notes: str | None

    @computed_field
    @property
    def payment_mode(self) -> str:
        return self.payment_method.upper()

    @computed_field
    @property
    def payment_date(self) -> datetime:
        return self.paid_at


class SaleRead(ORMModel):
    id: int
    sale_number: str
    invoice_number: str
    invoice_date: datetime
    customer_id: int | None
    warehouse_id: int
    customer_name: str | None = None
    customer_mobile: str | None = None
    sale_date: date
    patient_name: str | None = None
    doctor_name: str | None = None
    prescription_number: str | None = None
    status: str
    cancelled_at: datetime | None = None
    cancellation_reason: str | None = None
    refund_status: str = "not_refunded"
    subtotal: Decimal
    discount_amount: Decimal
    bill_discount_amount: Decimal = Decimal("0")
    tax_amount: Decimal
    total_amount: Decimal
    amount_paid: Decimal
    loyalty_redeemed_points: int = 0
    loyalty_earned_points: int = 0
    payment_mode: PaymentMode
    taxable_amount: Decimal = Decimal("0")
    cgst_amount: Decimal = Decimal("0")
    sgst_amount: Decimal = Decimal("0")
    igst_amount: Decimal = Decimal("0")
    round_off: Decimal = Decimal("0")
    is_interstate: bool = False
    prices_include_tax: bool = False
    change_due: Decimal
    balance_amount: Decimal
    notes: str | None
    created_at: datetime
    items: list[SaleItemRead]
    payments: list["PaymentRead"] = Field(default_factory=list)

    @field_validator("amount_paid", mode="before")
    @classmethod
    def null_paid_amount_is_zero(cls, value: Decimal | None) -> Decimal:
        return value if value is not None else Decimal("0.00")

    @computed_field
    @property
    def sale_id(self) -> int:
        return self.id

    @computed_field
    @property
    def paid_amount(self) -> Decimal:
        return self.amount_paid

    @computed_field
    @property
    def unpaid_balance(self) -> Decimal:
        if self.status == "voided":
            return Decimal("0.00")
        return max(self.total_amount - self.amount_paid, Decimal("0.00"))

    @computed_field
    @property
    def payment_status(self) -> PaymentStatus:
        if self.unpaid_balance == 0:
            return PaymentStatus.PAID
        if self.amount_paid > 0:
            return PaymentStatus.PARTIAL
        return PaymentStatus.UNPAID


class SaleCancellationInput(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def reason_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Cancellation reason is required.")
        return value


class SalesReturnItemCreate(BaseModel):
    sale_item_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)


class SalesReturnCreate(BaseModel):
    sale_id: int = Field(gt=0)
    return_date: date = Field(default_factory=date.today)
    restock: bool = False
    reason: str | None = None
    items: list[SalesReturnItemCreate] = Field(min_length=1)


class SalesReturnItemRead(ORMModel):
    id: int
    sale_item_id: int
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal


class SalesReturnRead(ORMModel):
    id: int
    sale_id: int
    return_date: date
    total_amount: Decimal
    restock: bool
    reason: str | None
    created_at: datetime
    items: list[SalesReturnItemRead]
