from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AccountCreate(BaseModel):
    account_code: str = Field(min_length=1, max_length=50)
    account_name: str = Field(min_length=1, max_length=200)
    account_type: str = Field(pattern="^(ASSET|LIABILITY|EQUITY|INCOME|REVENUE|EXPENSE)$")
    normal_balance: str = Field(pattern="^(DEBIT|CREDIT)$")
    parent_account_id: int | None = None
    opening_balance: Decimal = Field(
        default=Decimal("0.00"), ge=0, max_digits=14, decimal_places=2
    )
    is_system_account: bool = True
    is_active: bool = True

    @field_validator("account_type", mode="before")
    @classmethod
    def normalize_account_type(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        normalized = value.strip().upper()
        return "INCOME" if normalized == "REVENUE" else normalized

    @field_validator("account_code")
    @classmethod
    def normalize_account_code(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Account code cannot be blank.")
        return normalized


class AccountUpdate(BaseModel):
    account_code: str | None = Field(default=None, min_length=1, max_length=50)
    account_name: str | None = Field(default=None, min_length=1, max_length=200)
    account_type: str | None = Field(default=None, pattern="^(ASSET|LIABILITY|EQUITY|INCOME|REVENUE|EXPENSE)$")
    normal_balance: str | None = Field(default=None, pattern="^(DEBIT|CREDIT)$")
    parent_account_id: int | None = None
    opening_balance: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )
    is_system_account: bool | None = None
    is_active: bool | None = None

    @field_validator("account_type", mode="before")
    @classmethod
    def normalize_account_type(cls, value: Any) -> Any:
        if value is None or not isinstance(value, str):
            return None
        normalized = value.strip().upper()
        return "INCOME" if normalized == "REVENUE" else normalized

    @field_validator("account_code")
    @classmethod
    def normalize_account_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Account code cannot be blank.")
        return normalized


class AccountRead(ORMModel):
    id: int
    account_code: str
    account_name: str
    account_type: str
    normal_balance: str
    parent_account_id: int | None
    opening_balance: Decimal
    is_system_account: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime


class JournalEntryLineCreate(BaseModel):
    account_id: int
    debit_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    credit_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    description: str | None = None
    customer_id: int | None = None
    supplier_id: int | None = None

    def model_post_init(self, __context):
        if self.debit_amount > 0 and self.credit_amount > 0:
            raise ValueError("A journal line cannot have both debit and credit amounts.")


class JournalEntryCreate(BaseModel):
    journal_number: str | None = Field(default=None, min_length=1, max_length=50)
    transaction_date: date
    reference_type: str | None = None
    reference_id: int | None = None
    description: str | None = None
    lines: list[JournalEntryLineCreate]
    status: str = "posted"


class JournalEntryRead(ORMModel):
    id: int
    journal_number: str
    transaction_date: date
    reference_type: str | None
    reference_id: int | None
    description: str | None
    status: str
    total_debit: Decimal
    total_credit: Decimal
    created_by: int | None
    approved_by: int | None
    created_at: datetime
    updated_at: datetime


class JournalEntryLineRead(ORMModel):
    id: int
    journal_entry_id: int
    account_id: int
    debit_amount: Decimal
    credit_amount: Decimal
    description: str | None
    customer_id: int | None
    supplier_id: int | None


class FinancialAccountCreate(BaseModel):
    account_name: str = Field(min_length=1, max_length=200)
    account_type: str = Field(pattern="^(BANK|UPI|CARD|CASH|OTHER)$")
    bank_name: str | None = Field(default=None, max_length=200)
    branch_name: str | None = Field(default=None, max_length=200)
    account_number: str | None = Field(default=None, max_length=100)
    current_balance: Decimal = Field(default=Decimal("0.00"), ge=0)
    currency: str = Field(default="INR", max_length=10)
    is_active: bool = True


class FinancialAccountRead(ORMModel):
    id: int
    account_name: str
    account_type: str
    bank_name: str | None
    branch_name: str | None
    account_number: str | None
    current_balance: Decimal
    currency: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class CashTransactionRead(ORMModel):
    id: int
    transaction_number: str
    transaction_date: date
    transaction_type: str
    account_id: int
    reference_type: str | None
    reference_id: int | None
    description: str | None
    debit_amount: Decimal
    credit_amount: Decimal
    balance_after: Decimal
    payment_method: str | None
    created_by: int | None
    created_at: datetime
