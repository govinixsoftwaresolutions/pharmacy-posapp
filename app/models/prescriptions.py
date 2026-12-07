from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Doctor(Base):
    __tablename__ = "doctors"
    __table_args__ = (
        UniqueConstraint("doctor_code", name="uq_doctors_doctor_code"),
        UniqueConstraint("registration_number", name="uq_doctors_registration_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    doctor_code: Mapped[str | None] = mapped_column(String(50), index=True)
    doctor_name: Mapped[str] = mapped_column(String(200), index=True)
    registration_number: Mapped[str | None] = mapped_column(String(100), index=True)
    qualification: Mapped[str | None] = mapped_column(String(150))
    specialization: Mapped[str | None] = mapped_column(String(150))
    hospital_name: Mapped[str | None] = mapped_column(String(200))
    phone_number: Mapped[str | None] = mapped_column(String(32), index=True)
    email: Mapped[str | None] = mapped_column(String(254), index=True)
    address: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(100))
    pincode: Mapped[str | None] = mapped_column(String(10))
    notes: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    prescriptions: Mapped[list["Prescription"]] = relationship(back_populates="doctor")

    @property
    def display_name(self) -> str:
        return self.doctor_name


class Prescription(Base):
    __tablename__ = "prescriptions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('Uploaded', 'Pending Verification', 'Verified','Rejected','Partially Dispensed','Fully Dispensed','Expired','Cancelled')",
            name="ck_prescriptions_status",
        ),
        UniqueConstraint("prescription_number", name="uq_prescriptions_prescription_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    prescription_number: Mapped[str] = mapped_column(String(100))
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="RESTRICT"), index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id", ondelete="RESTRICT"), index=True)
    issue_date: Mapped[date] = mapped_column(Date, index=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(
        String(30), default="Uploaded", server_default="Uploaded"
    )
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(Integer, index=True)
    verified_by: Mapped[int | None] = mapped_column(Integer, index=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[int | None] = mapped_column(Integer, index=True)
    cancelled_reason: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    customer: Mapped["Customer"] = relationship(back_populates="prescriptions")
    doctor: Mapped[Doctor] = relationship(back_populates="prescriptions")
    items: Mapped[list["PrescriptionItem"]] = relationship(
        back_populates="prescription", cascade="all, delete-orphan"
    )
    documents: Mapped[list["PrescriptionDocument"]] = relationship(
        back_populates="prescription", cascade="all, delete-orphan"
    )
    status_history: Mapped[list["PrescriptionStatusHistory"]] = relationship(
        back_populates="prescription", cascade="all, delete-orphan"
    )
    dispensing_records: Mapped[list["PrescriptionDispensingRecord"]] = relationship(
        back_populates="prescription", cascade="all, delete-orphan"
    )
    repeat_records: Mapped[list["PrescriptionRepeatRecord"]] = relationship(
        back_populates="prescription",
        cascade="all, delete-orphan",
        foreign_keys="PrescriptionRepeatRecord.prescription_id",
    )
    original_repeat_records: Mapped[list["PrescriptionRepeatRecord"]] = relationship(
        back_populates="original_prescription",
        foreign_keys="PrescriptionRepeatRecord.original_prescription_id",
    )
    audit_logs: Mapped[list["PrescriptionAuditLog"]] = relationship(
        back_populates="prescription", cascade="all, delete-orphan"
    )


class PrescriptionItem(Base):
    __tablename__ = "prescription_items"
    __table_args__ = (
        CheckConstraint("quantity_prescribed >= 0", name="ck_prescription_item_quantity_prescribed_nonnegative"),
        CheckConstraint("quantity_dispensed >= 0", name="ck_prescription_item_quantity_dispensed_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    prescription_id: Mapped[int] = mapped_column(
        ForeignKey("prescriptions.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[int | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), index=True
    )
    batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("medicine_batches.id", ondelete="SET NULL"), index=True
    )
    medicine_name: Mapped[str] = mapped_column(String(200), index=True)
    strength: Mapped[str | None] = mapped_column(String(100))
    dosage: Mapped[str | None] = mapped_column(String(150))
    frequency: Mapped[str | None] = mapped_column(String(150))
    duration_days: Mapped[int | None] = mapped_column(Integer)
    quantity_prescribed: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=Decimal("0"), server_default="0")
    quantity_dispensed: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=Decimal("0"), server_default="0")
    instructions: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    prescription: Mapped[Prescription] = relationship(back_populates="items")
    product: Mapped["Product | None"] = relationship()
    batch: Mapped["MedicineBatch | None"] = relationship()


class PrescriptionDocument(Base):
    __tablename__ = "prescription_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    prescription_id: Mapped[int] = mapped_column(
        ForeignKey("prescriptions.id", ondelete="CASCADE"), index=True
    )
    file_name: Mapped[str] = mapped_column(String(255))
    stored_path: Mapped[str] = mapped_column(String(500))
    mime_type: Mapped[str] = mapped_column(String(80), index=True)
    file_size_bytes: Mapped[int] = mapped_column(Integer)
    checksum: Mapped[str] = mapped_column(String(128), index=True)
    uploaded_by: Mapped[int | None] = mapped_column(Integer, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    prescription: Mapped[Prescription] = relationship(back_populates="documents")


class PrescriptionStatusHistory(Base):
    __tablename__ = "prescription_status_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    prescription_id: Mapped[int] = mapped_column(
        ForeignKey("prescriptions.id", ondelete="CASCADE"), index=True
    )
    previous_status: Mapped[str | None] = mapped_column(String(30))
    new_status: Mapped[str] = mapped_column(String(30), index=True)
    changed_by: Mapped[int | None] = mapped_column(Integer, index=True)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    prescription: Mapped[Prescription] = relationship(back_populates="status_history")


class PrescriptionDispensingRecord(Base):
    __tablename__ = "prescription_dispensing_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    prescription_id: Mapped[int] = mapped_column(
        ForeignKey("prescriptions.id", ondelete="CASCADE"), index=True
    )
    sale_id: Mapped[int | None] = mapped_column(ForeignKey("sales.id", ondelete="SET NULL"), index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"), index=True)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("medicine_batches.id", ondelete="SET NULL"), index=True)
    quantity_dispensed: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=Decimal("0"), server_default="0")
    quantity_prescribed: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=Decimal("0"), server_default="0")
    dispensed_by: Mapped[int | None] = mapped_column(Integer, index=True)
    override_used: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    override_reason: Mapped[str | None] = mapped_column(Text)
    dispensed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    prescription: Mapped[Prescription] = relationship(back_populates="dispensing_records")


class PrescriptionRepeatRecord(Base):
    __tablename__ = "prescription_repeat_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    prescription_id: Mapped[int] = mapped_column(
        ForeignKey("prescriptions.id", ondelete="CASCADE"), index=True
    )
    original_prescription_id: Mapped[int | None] = mapped_column(
        ForeignKey("prescriptions.id", ondelete="SET NULL"), index=True
    )
    repeat_request_date: Mapped[date | None] = mapped_column(Date, index=True)
    authorization_status: Mapped[str] = mapped_column(
        String(30), default="pending", server_default="pending"
    )
    pharmacist_verified_by: Mapped[int | None] = mapped_column(Integer, index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    prescription: Mapped[Prescription] = relationship(
        back_populates="repeat_records",
        foreign_keys=[prescription_id],
    )
    original_prescription: Mapped[Prescription | None] = relationship(
        back_populates="original_repeat_records",
        foreign_keys=[original_prescription_id],
        remote_side="Prescription.id",
    )


class PrescriptionAuditLog(Base):
    __tablename__ = "prescription_audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    prescription_id: Mapped[int] = mapped_column(
        ForeignKey("prescriptions.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int | None] = mapped_column(Integer, index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    field_name: Mapped[str | None] = mapped_column(String(100), index=True)
    previous_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    prescription: Mapped[Prescription] = relationship(back_populates="audit_logs")
