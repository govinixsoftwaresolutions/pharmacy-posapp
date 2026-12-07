from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DoctorCreate(BaseModel):
    doctor_code: str | None = Field(default=None, max_length=50)
    doctor_name: str = Field(..., min_length=1, max_length=200)
    registration_number: str | None = Field(default=None, max_length=100)
    qualification: str | None = Field(default=None, max_length=150)
    specialization: str | None = Field(default=None, max_length=150)
    hospital_name: str | None = Field(default=None, max_length=200)
    phone_number: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=254)
    address: str | None = None
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    pincode: str | None = Field(default=None, max_length=10)
    notes: str | None = None
    is_active: bool = True


class DoctorUpdate(BaseModel):
    doctor_code: str | None = Field(default=None, max_length=50)
    doctor_name: str | None = Field(default=None, min_length=1, max_length=200)
    registration_number: str | None = Field(default=None, max_length=100)
    qualification: str | None = Field(default=None, max_length=150)
    specialization: str | None = Field(default=None, max_length=150)
    hospital_name: str | None = Field(default=None, max_length=200)
    phone_number: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=254)
    address: str | None = None
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    pincode: str | None = Field(default=None, max_length=10)
    notes: str | None = None
    is_active: bool | None = None


class DoctorRead(ORMModel):
    id: int
    doctor_code: str | None
    doctor_name: str
    registration_number: str | None
    qualification: str | None
    specialization: str | None
    hospital_name: str | None
    phone_number: str | None
    email: str | None
    address: str | None
    city: str | None
    state: str | None
    pincode: str | None
    notes: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class PrescriptionItemCreate(BaseModel):
    product_id: int | None = Field(default=None, gt=0)
    batch_id: int | None = Field(default=None, gt=0)
    medicine_name: str = Field(..., min_length=1, max_length=200)
    strength: str | None = Field(default=None, max_length=100)
    dosage: str | None = Field(default=None, max_length=150)
    frequency: str | None = Field(default=None, max_length=150)
    duration_days: int | None = Field(default=None, ge=0)
    quantity_prescribed: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=3)
    quantity_dispensed: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=3)
    instructions: str | None = None
    notes: str | None = None


class PrescriptionItemUpdate(BaseModel):
    product_id: int | None = Field(default=None, gt=0)
    batch_id: int | None = Field(default=None, gt=0)
    medicine_name: str | None = Field(default=None, min_length=1, max_length=200)
    strength: str | None = Field(default=None, max_length=100)
    dosage: str | None = Field(default=None, max_length=150)
    frequency: str | None = Field(default=None, max_length=150)
    duration_days: int | None = Field(default=None, ge=0)
    quantity_prescribed: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    quantity_dispensed: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    instructions: str | None = None
    notes: str | None = None


class PrescriptionItemRead(ORMModel):
    id: int
    prescription_id: int
    product_id: int | None
    batch_id: int | None
    medicine_name: str
    strength: str | None
    dosage: str | None
    frequency: str | None
    duration_days: int | None
    quantity_prescribed: Decimal
    quantity_dispensed: Decimal
    instructions: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class PrescriptionDocumentRead(ORMModel):
    id: int
    prescription_id: int
    file_name: str
    stored_path: str
    mime_type: str
    file_size_bytes: int
    checksum: str
    uploaded_by: int | None
    is_active: bool
    created_at: datetime


class PrescriptionStatusHistoryRead(ORMModel):
    id: int
    prescription_id: int
    previous_status: str | None
    new_status: str
    changed_by: int | None
    reason: str | None
    created_at: datetime


class PrescriptionDispensingRecordRead(ORMModel):
    id: int
    prescription_id: int
    sale_id: int | None
    product_id: int | None
    batch_id: int | None
    quantity_dispensed: Decimal
    quantity_prescribed: Decimal
    dispensed_by: int | None
    override_used: bool
    override_reason: str | None
    dispensed_at: datetime


class PrescriptionRepeatRecordRead(ORMModel):
    id: int
    prescription_id: int
    original_prescription_id: int | None
    repeat_request_date: date | None
    authorization_status: str
    pharmacist_verified_by: int | None
    notes: str | None
    created_at: datetime


class PrescriptionAuditLogRead(ORMModel):
    id: int
    prescription_id: int
    user_id: int | None
    action: str
    field_name: str | None
    previous_value: str | None
    new_value: str | None
    notes: str | None
    created_at: datetime


class PrescriptionCreate(BaseModel):
    prescription_number: str | None = Field(default=None, max_length=100)
    patient_id: int = Field(..., gt=0)
    doctor_id: int = Field(..., gt=0)
    issue_date: date
    expiry_date: date | None = None
    status: str = Field(default="Uploaded", max_length=30)
    notes: str | None = None
    items: list[PrescriptionItemCreate] = Field(default_factory=list)


class PrescriptionUpdate(BaseModel):
    prescription_number: str | None = Field(default=None, max_length=100)
    patient_id: int | None = Field(default=None, gt=0)
    doctor_id: int | None = Field(default=None, gt=0)
    issue_date: date | None = None
    expiry_date: date | None = None
    status: str | None = Field(default=None, max_length=30)
    notes: str | None = None


class PrescriptionRead(ORMModel):
    id: int
    prescription_number: str
    customer_id: int
    doctor_id: int
    issue_date: date
    expiry_date: date | None
    status: str
    notes: str | None
    created_by: int | None
    verified_by: int | None
    verified_at: datetime | None
    cancelled_by: int | None
    cancelled_reason: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    items: list[PrescriptionItemRead] = []
    documents: list[PrescriptionDocumentRead] = []
    status_history: list[PrescriptionStatusHistoryRead] = []
    dispensing_records: list[PrescriptionDispensingRecordRead] = []
    repeat_records: list[PrescriptionRepeatRecordRead] = []
    audit_logs: list[PrescriptionAuditLogRead] = []


class PrescriptionVerifyIn(BaseModel):
    verified_by: int | None = None
    reason: str | None = None


class PrescriptionDispenseIn(BaseModel):
    dispensed_by: int | None = None
    sale_id: int | None = Field(default=None, gt=0)
    override_used: bool = False
    override_reason: str | None = None
    items: list[PrescriptionItemUpdate] = Field(default_factory=list)
