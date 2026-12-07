import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

PrintFormat = Literal["A4", "A5", "80mm", "58mm"]


class CompanyProfileFields(BaseModel):
    company_name: str = Field(min_length=1, max_length=200)
    company_display_name: str | None = Field(default=None, max_length=200)
    address_line1: str | None = Field(default=None, max_length=250)
    address_line2: str | None = Field(default=None, max_length=250)
    city: str | None = Field(default=None, max_length=100)
    district: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    pincode: str | None = Field(default=None, max_length=10)
    phone_number: str | None = Field(default=None, max_length=32)
    mobile_number: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    website: str | None = Field(default=None, max_length=255)
    gstin: str | None = Field(default=None, max_length=15)
    pan_number: str | None = Field(default=None, max_length=10)
    drug_license_number_1: str | None = Field(default=None, max_length=100)
    drug_license_number_2: str | None = Field(default=None, max_length=100)
    fssai_license_number: str | None = Field(default=None, max_length=100)
    invoice_prefix: str | None = Field(default=None, max_length=30)
    invoice_footer: str | None = None
    terms_and_conditions: str | None = None
    default_print_format: PrintFormat = "A4"

    @field_validator("*", mode="before")
    @classmethod
    def normalize_optional_text(cls, value, info):
        if info.field_name != "company_name" and isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("company_name")
    @classmethod
    def validate_company_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Company name cannot be blank.")
        return value

    @field_validator("phone_number", "mobile_number")
    @classmethod
    def validate_phone_number(cls, value: str | None) -> str | None:
        if value is not None:
            value = value.strip()
            digits = re.sub(r"\D", "", value)
            if not re.fullmatch(r"\+?[0-9().\-\s]+", value) or not 7 <= len(digits) <= 15:
                raise ValueError("Enter a valid phone number with 7 to 15 digits.")
        return value

    @field_validator("pincode")
    @classmethod
    def validate_pincode(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"\d{6}", value.strip()):
            raise ValueError("Pincode must contain exactly 6 digits.")
        return value.strip() if value is not None else None

    @field_validator("gstin")
    @classmethod
    def validate_gstin(cls, value: str | None) -> str | None:
        if value is not None:
            value = value.strip().upper()
            if not re.fullmatch(
                r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", value
            ):
                raise ValueError("Enter a valid 15-character GSTIN.")
        return value

    @field_validator("pan_number")
    @classmethod
    def normalize_pan(cls, value: str | None) -> str | None:
        if value is not None:
            value = value.strip().upper()
            if not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", value):
                raise ValueError("Enter a valid 10-character PAN number.")
        return value


class CompanyProfileCreate(CompanyProfileFields):
    pass


class CompanyProfilePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_name: str | None = Field(default=None, min_length=1, max_length=200)
    company_display_name: str | None = Field(default=None, max_length=200)
    address_line1: str | None = Field(default=None, max_length=250)
    address_line2: str | None = Field(default=None, max_length=250)
    city: str | None = Field(default=None, max_length=100)
    district: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    pincode: str | None = Field(default=None, max_length=10)
    phone_number: str | None = Field(default=None, max_length=32)
    mobile_number: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    website: str | None = Field(default=None, max_length=255)
    gstin: str | None = Field(default=None, max_length=15)
    pan_number: str | None = Field(default=None, max_length=10)
    drug_license_number_1: str | None = Field(default=None, max_length=100)
    drug_license_number_2: str | None = Field(default=None, max_length=100)
    fssai_license_number: str | None = Field(default=None, max_length=100)
    invoice_prefix: str | None = Field(default=None, max_length=30)
    invoice_footer: str | None = None
    terms_and_conditions: str | None = None
    default_print_format: PrintFormat | None = None

    @field_validator("*", mode="before")
    @classmethod
    def normalize_optional_text(cls, value, info):
        if info.field_name != "company_name" and isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("company_name")
    @classmethod
    def validate_company_name(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Company name cannot be blank.")
        return value.strip() if value is not None else None

    @field_validator("phone_number", "mobile_number")
    @classmethod
    def validate_phone_number(cls, value: str | None) -> str | None:
        return CompanyProfileFields.validate_phone_number(value)

    @field_validator("pincode")
    @classmethod
    def validate_pincode(cls, value: str | None) -> str | None:
        return CompanyProfileFields.validate_pincode(value)

    @field_validator("gstin")
    @classmethod
    def validate_gstin(cls, value: str | None) -> str | None:
        return CompanyProfileFields.validate_gstin(value)

    @field_validator("pan_number")
    @classmethod
    def normalize_pan(cls, value: str | None) -> str | None:
        return CompanyProfileFields.normalize_pan(value)


class CompanyProfileRead(CompanyProfileFields):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_logo: str | None
    created_at: datetime
    updated_at: datetime
