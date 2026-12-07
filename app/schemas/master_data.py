from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = None


class CategoryRead(ORMModel):
    id: int
    name: str
    description: str | None
    created_at: datetime
    updated_at: datetime


class ProductCreate(BaseModel):
    category_id: int = Field(gt=0)
    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    generic_name: str | None = Field(default=None, max_length=200)
    manufacturer: str | None = Field(default=None, max_length=200)
    brand_id: int | None = Field(default=None, gt=0)
    generic_name_id: int | None = Field(default=None, gt=0)
    manufacturer_id: int | None = Field(default=None, gt=0)
    unit_id: int | None = Field(default=None, gt=0)
    dosage_form: str | None = Field(default=None, max_length=80)
    strength: str | None = Field(default=None, max_length=80)
    hsn_code_id: int | None = Field(default=None, gt=0)
    gst_rate_id: int | None = Field(default=None, gt=0)
    gst_percentage: Decimal = Field(default=Decimal("0"), ge=0, le=100, max_digits=5, decimal_places=2)
    mrp: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    purchase_price: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    selling_price: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    minimum_stock: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=3)
    maximum_stock: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=3)
    safety_stock: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=3)
    barcode: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = None
    unit: str = Field(default="unit", min_length=1, max_length=32)
    reorder_level: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=3)
    is_active: bool = True


class ProductUpdate(BaseModel):
    category_id: int | None = Field(default=None, gt=0)
    sku: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    generic_name: str | None = Field(default=None, max_length=200)
    manufacturer: str | None = Field(default=None, max_length=200)
    brand_id: int | None = Field(default=None, gt=0)
    generic_name_id: int | None = Field(default=None, gt=0)
    manufacturer_id: int | None = Field(default=None, gt=0)
    unit_id: int | None = Field(default=None, gt=0)
    dosage_form: str | None = Field(default=None, max_length=80)
    strength: str | None = Field(default=None, max_length=80)
    hsn_code_id: int | None = Field(default=None, gt=0)
    gst_rate_id: int | None = Field(default=None, gt=0)
    gst_percentage: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    mrp: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    purchase_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    selling_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    minimum_stock: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    maximum_stock: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    safety_stock: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    barcode: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = None
    unit: str | None = Field(default=None, min_length=1, max_length=32)
    reorder_level: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=3
    )
    is_active: bool | None = None


class ProductRead(ORMModel):
    id: int
    category_id: int
    sku: str
    name: str
    generic_name: str | None
    manufacturer: str | None
    brand_id: int | None
    generic_name_id: int | None
    manufacturer_id: int | None
    unit_id: int | None
    dosage_form: str | None
    strength: str | None
    hsn_code_id: int | None
    gst_rate_id: int | None
    gst_percentage: Decimal
    mrp: Decimal
    purchase_price: Decimal
    selling_price: Decimal
    minimum_stock: Decimal
    maximum_stock: Decimal
    safety_stock: Decimal
    product_image_path: str | None
    barcode: str | None
    description: str | None
    unit: str
    reorder_level: Decimal
    is_active: bool
    created_at: datetime
    updated_at: datetime


class MedicineBatchCreate(BaseModel):
    product_id: int = Field(gt=0)
    warehouse_id: int | None = Field(default=None, gt=0)
    batch_number: str = Field(min_length=1, max_length=100)
    manufacture_date: date | None = None
    expiry_date: date
    quantity_received: Decimal = Field(ge=0, max_digits=12, decimal_places=3)
    quantity_on_hand: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=12, decimal_places=3
    )
    purchase_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    mrp: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    selling_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class MedicineBatchUpdate(BaseModel):
    product_id: int | None = Field(default=None, gt=0)
    batch_number: str | None = Field(default=None, min_length=1, max_length=100)
    manufacture_date: date | None = None
    expiry_date: date | None = None
    quantity_received: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=3
    )
    quantity_on_hand: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=3
    )
    purchase_price: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2
    )
    mrp: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    selling_price: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2
    )


class MedicineBatchRead(ORMModel):
    id: int
    product_id: int
    batch_number: str
    manufacture_date: date | None
    expiry_date: date
    quantity_received: Decimal
    quantity_on_hand: Decimal
    purchase_price: Decimal
    mrp: Decimal
    selling_price: Decimal
    created_at: datetime
    updated_at: datetime


class SupplierCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    contact_person: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    address: str | None = None
    tax_number: str | None = Field(default=None, max_length=64)
    lead_time_days: int = Field(default=7, ge=0, le=3650)
    is_active: bool = True


class SupplierUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    contact_person: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    address: str | None = None
    tax_number: str | None = Field(default=None, max_length=64)
    lead_time_days: int | None = Field(default=None, ge=0, le=3650)
    is_active: bool | None = None


class SupplierRead(ORMModel):
    id: int
    name: str
    contact_person: str | None
    phone: str | None
    email: str | None
    address: str | None
    tax_number: str | None
    lead_time_days: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class CustomerCreate(BaseModel):
    customer_code: str | None = Field(default=None, min_length=1, max_length=50)
    customer_name: str | None = Field(default=None, min_length=1, max_length=200)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    mobile_number: str | None = Field(default=None, max_length=32)
    phone: str | None = Field(default=None, max_length=32)
    alternate_mobile: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    gender: str | None = Field(default=None, max_length=20)
    date_of_birth: date | None = None
    address: str | None = None
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    pincode: str | None = Field(default=None, max_length=10)
    gst_number: str | None = Field(default=None, max_length=20)
    customer_type: str | None = Field(default=None, max_length=30)
    credit_limit: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    opening_balance: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    current_balance: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    loyalty_points: int | None = Field(default=None, ge=0)
    membership_id: str | None = Field(default=None, max_length=50)
    notes: str | None = None
    is_active: bool = True

    @model_validator(mode="before")
    @classmethod
    def normalize_customer_fields(cls, values):
        if not isinstance(values, dict):
            return values

        name = values.get("name")
        customer_name = values.get("customer_name")
        if customer_name is not None and not name:
            values["name"] = customer_name
        elif name is not None and not customer_name:
            values["customer_name"] = name

        phone = values.get("phone")
        mobile_number = values.get("mobile_number")
        if mobile_number is not None and not phone:
            values["phone"] = mobile_number
        elif phone is not None and not mobile_number:
            values["mobile_number"] = phone

        if not values.get("name") and not values.get("customer_name"):
            raise ValueError("Either name or customer_name is required.")

        return values


class CustomerUpdate(BaseModel):
    customer_code: str | None = Field(default=None, min_length=1, max_length=50)
    customer_name: str | None = Field(default=None, min_length=1, max_length=200)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    mobile_number: str | None = Field(default=None, max_length=32)
    phone: str | None = Field(default=None, max_length=32)
    alternate_mobile: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    gender: str | None = Field(default=None, max_length=20)
    date_of_birth: date | None = None
    address: str | None = None
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    pincode: str | None = Field(default=None, max_length=10)
    gst_number: str | None = Field(default=None, max_length=20)
    customer_type: str | None = Field(default=None, max_length=30)
    credit_limit: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    opening_balance: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    current_balance: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    loyalty_points: int | None = Field(default=None, ge=0)
    membership_id: str | None = Field(default=None, max_length=50)
    notes: str | None = None
    is_active: bool | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_customer_fields(cls, values):
        if not isinstance(values, dict):
            return values

        name = values.get("name")
        customer_name = values.get("customer_name")
        if customer_name is not None and not name:
            values["name"] = customer_name
        elif name is not None and not customer_name:
            values["customer_name"] = name

        phone = values.get("phone")
        mobile_number = values.get("mobile_number")
        if mobile_number is not None and not phone:
            values["phone"] = mobile_number
        elif phone is not None and not mobile_number:
            values["mobile_number"] = phone

        return values


class CustomerRead(ORMModel):
    id: int
    customer_code: str
    customer_name: str | None
    name: str
    mobile_number: str | None
    phone: str | None
    alternate_mobile: str | None
    email: str | None
    gender: str | None
    date_of_birth: date | None
    address: str | None
    city: str | None
    state: str | None
    pincode: str | None
    gst_number: str | None
    customer_type: str | None
    credit_limit: Decimal | None
    opening_balance: Decimal
    current_balance: Decimal
    loyalty_points: int
    membership_id: str | None
    notes: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class RoleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    description: str | None = None
    is_active: bool = True


class RoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    description: str | None = None
    is_active: bool | None = None


class RoleRead(ORMModel):
    id: int
    name: str
    description: str | None
    is_active: bool
    created_at: datetime


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_id: int = Field(gt=0)
    username: str = Field(min_length=1, max_length=80)
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=128)
    is_active: bool = True


class UserRegistrationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_id: int = Field(gt=0)
    username: str = Field(min_length=1, max_length=80)
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class UserUpdate(BaseModel):
    role_id: int | None = Field(default=None, gt=0)
    username: str | None = Field(default=None, min_length=1, max_length=80)
    email: EmailStr | None = None
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    password: str | None = Field(default=None, min_length=12, max_length=128)
    is_active: bool | None = None


class UserRead(ORMModel):
    id: int
    role_id: int
    username: str
    email: str
    full_name: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
