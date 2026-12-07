from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from app.schemas.payment import PaymentMode


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class GstRateCreate(BaseModel):
    rate: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)
    is_active: bool = True


class GstRateUpdate(BaseModel):
    rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    is_active: bool | None = None


class GstRateRead(ORMModel):
    id: int
    rate: Decimal
    cgst_percentage: Decimal
    sgst_percentage: Decimal
    igst_percentage: Decimal
    is_active: bool
    created_at: datetime
    updated_at: datetime


class HsnCreate(BaseModel):
    code: str = Field(pattern=r"^\d{2}(?:\d{2}){0,3}$", min_length=2, max_length=8)
    description: str = Field(min_length=1, max_length=2000)
    gst_rate_id: int = Field(gt=0)
    cgst_percentage: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)
    sgst_percentage: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)
    igst_percentage: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)
    is_active: bool = True


class HsnUpdate(BaseModel):
    code: str | None = Field(default=None, pattern=r"^\d{2}(?:\d{2}){0,3}$", min_length=2, max_length=8)
    description: str | None = Field(default=None, min_length=1, max_length=2000)
    gst_rate_id: int | None = Field(default=None, gt=0)
    cgst_percentage: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    sgst_percentage: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    igst_percentage: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    is_active: bool | None = None


class HsnRead(ORMModel):
    id: int
    code: str
    description: str
    gst_rate_id: int
    cgst_percentage: Decimal
    sgst_percentage: Decimal
    igst_percentage: Decimal
    is_active: bool
    created_at: datetime
    updated_at: datetime


class NameCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    is_active: bool = True


class NameRead(ORMModel):
    id: int
    name: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class BarcodeGenerate(BaseModel):
    product_id: int = Field(gt=0)
    symbology: str = Field(default="CODE128", pattern="^(CODE128|EAN13)$")
    barcode: str | None = Field(default=None, min_length=1, max_length=64)
    replace: bool = False


class BarcodeValidate(BaseModel):
    barcode: str = Field(min_length=1, max_length=64)
    symbology: str = Field(default="CODE128", pattern="^(CODE128|EAN13)$")


class BarcodeRead(BaseModel):
    product_id: int
    barcode: str
    symbology: str
    product_name: str


class BillingItemInput(BaseModel):
    product_id: int | None = Field(default=None, gt=0)
    batch_id: int | None = Field(default=None, gt=0)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    discount_percentage: Decimal = Field(default=Decimal("0"), ge=0, le=100, max_digits=5, decimal_places=2)

    @model_validator(mode="after")
    def require_product_or_batch(self):
        if self.product_id is None and self.batch_id is None:
            raise ValueError("Provide a product_id, a batch_id, or both.")
        return self


class BillingCalculateInput(BaseModel):
    warehouse_id: int | None = Field(default=None, gt=0)
    customer_id: int | None = Field(default=None, gt=0)
    redeem_points: int = Field(default=0, ge=0)
    items: list[BillingItemInput] = Field(min_length=1)
    bill_discount_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    bill_discount_percentage: Decimal = Field(default=Decimal("0"), ge=0, le=100, max_digits=5, decimal_places=2)
    is_interstate: bool = False
    prices_include_tax: bool = False

    @model_validator(mode="after")
    def only_one_bill_discount(self):
        if self.bill_discount_amount and self.bill_discount_percentage:
            raise ValueError("Provide either bill discount amount or percentage, not both.")
        return self

    @model_validator(mode="after")
    def reject_duplicate_batches(self):
        batch_ids = [item.batch_id for item in self.items if item.batch_id is not None]
        if len(set(batch_ids)) != len(batch_ids):
            raise ValueError("A batch may only appear once in a billing request.")
        return self


class BillingPaymentInput(BaseModel):
    payment_method: PaymentMode = Field(
        validation_alias=AliasChoices("payment_method", "payment_mode", "method")
    )
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    reference_number: str | None = Field(default=None, max_length=100)
    notes: str | None = None

    @model_validator(mode="after")
    def reject_credit_transaction(self):
        if self.payment_method == PaymentMode.CREDIT:
            raise ValueError("CREDIT is a balance, not a payment transaction.")
        return self


class BillingSaleCreate(BillingCalculateInput):
    doctor_name: str | None = Field(default=None, max_length=200)
    patient_name: str | None = Field(default=None, max_length=200)
    prescription_number: str | None = Field(default=None, max_length=100)
    sale_number: str | None = Field(default=None, min_length=1, max_length=100)
    sale_date: date = Field(default_factory=date.today)
    total_amount: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2
    )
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
    payments: list[BillingPaymentInput] = Field(default_factory=list)
    notes: str | None = None

    @model_validator(mode="after")
    def credit_mode_must_be_unpaid(self):
        if self.payment_mode == PaymentMode.CREDIT:
            if self.amount_paid != 0 or self.payments:
                raise ValueError("CREDIT payment mode requires paid_amount to be zero.")
            if self.customer_id is None:
                raise ValueError("CREDIT payment mode requires a customer.")
        if self.payments and self.amount_paid not in (Decimal("0"), sum(
            (payment.amount for payment in self.payments), Decimal("0")
        )):
            raise ValueError("amount_paid must equal the sum of payment transactions.")
        return self


class BillingCalculationItem(BaseModel):
    product_id: int
    product_name: str
    product_image_path: str | None
    batch_id: int
    batch_number: str
    expiry_date: date
    available_stock: Decimal
    quantity: Decimal
    mrp: Decimal
    selling_price: Decimal
    unit_price: Decimal
    gross_amount: Decimal
    discount_percentage: Decimal
    discount_amount: Decimal
    discount: Decimal
    taxable_amount: Decimal
    rate: Decimal
    gst_percentage: Decimal
    cgst_rate: Decimal
    sgst_rate: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    hsn_code: str | None


class BillingCalculationRead(BaseModel):
    items: list[BillingCalculationItem]
    subtotal: Decimal
    discount_amount: Decimal
    bill_discount_amount: Decimal
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    tax_amount: Decimal
    round_off: Decimal
    total_amount: Decimal
    grand_total: Decimal
    amount_received: Decimal
    balance_amount: Decimal
    warehouse_id: int
    points_balance: int = 0
    loyalty_enabled: bool = False
    points_redeemed: int = 0
    redemption_amount: Decimal = Decimal("0.00")
    points_earned: int = 0


class BillingBatchRead(BaseModel):
    id: int
    batch_id: int
    product_id: int
    product_name: str
    batch_number: str
    expiry_date: date
    warehouse_id: int
    available_stock: Decimal
    available_quantity: Decimal
    mrp: Decimal
    selling_price: Decimal
    gst_percentage: Decimal
    discount: Decimal
    manufacturer: str | None
    stock_status: Literal["expired", "out_of_stock", "near_expiry", "in_stock"]
    is_near_expiry: bool
