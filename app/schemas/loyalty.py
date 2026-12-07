from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class LoyaltyTransactionType(str, Enum):
    EARN = "EARN"
    REDEEM = "REDEEM"
    REVERSAL = "REVERSAL"
    ADJUSTMENT = "ADJUSTMENT"


class LoyaltySettingUpdate(BaseModel):
    is_enabled: bool
    points_per_currency: Decimal = Field(gt=0, le=10000, max_digits=12, decimal_places=4)
    redemption_value: Decimal = Field(gt=0, le=10000, max_digits=12, decimal_places=4)


class LoyaltySettingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    warehouse_id: int
    is_enabled: bool
    points_per_currency: Decimal
    redemption_value: Decimal
    updated_at: datetime | None = None


class LoyaltyTransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_id: int
    warehouse_id: int
    invoice_id: int
    sale_id: int
    sales_return_id: int | None
    transaction_type: LoyaltyTransactionType
    points: int
    points_delta: int
    description: str | None
    created_by: int | None
    transaction_date: datetime
    created_at: datetime


class LoyaltyCustomerRead(BaseModel):
    customer_id: int
    customer_name: str
    mobile_number: str | None
    points_balance: int
    is_active: bool


class LoyaltyCustomerSummary(BaseModel):
    customer_id: int
    customer_name: str
    mobile_number: str | None
    points_balance: int
    transactions: list[LoyaltyTransactionRead]


class LoyaltyRedemptionRequest(BaseModel):
    sale_id: int = Field(gt=0)
    customer_id: int | None = Field(default=None, gt=0)
    warehouse_id: int | None = Field(default=None, gt=0)
    points: int = Field(gt=0)
    description: str | None = Field(default=None, max_length=500)


class LoyaltyRedemptionRead(BaseModel):
    success: bool
    sale_id: int
    customer_id: int
    points_redeemed: int
    redemption_value_per_point: Decimal
    redemption_amount: Decimal
    discount_amount: Decimal
    previous_outstanding_balance: Decimal
    updated_outstanding_balance: Decimal
    remaining_loyalty_points: int
    points_balance: int
    available_points: int
    invoice_total: Decimal
    remaining_invoice_balance: Decimal
    unpaid_balance: Decimal
    points_earned: int
    transaction: LoyaltyTransactionRead


class LoyaltyReportSummary(BaseModel):
    warehouse_id: int | None
    transactions: int
    points_earned: int
    points_redeemed: int
    points_reversed: int
    customers: int
