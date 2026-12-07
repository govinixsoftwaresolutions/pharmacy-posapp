from datetime import datetime
from typing import ClassVar

from sqlalchemy import CheckConstraint, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class CompanyProfile(Base):
    __tablename__ = "company_profiles"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_company_profiles_singleton"),
        CheckConstraint(
            "default_print_format IN ('A4', 'A5', '80mm', '58mm')",
            name="ck_company_profiles_print_format",
        ),
    )

    PRINT_FORMATS: ClassVar[tuple[str, ...]] = ("A4", "A5", "80mm", "58mm")

    id: Mapped[int] = mapped_column(primary_key=True)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    company_display_name: Mapped[str | None] = mapped_column(String(200))
    company_logo: Mapped[str | None] = mapped_column(String(500))
    address_line1: Mapped[str | None] = mapped_column(String(250))
    address_line2: Mapped[str | None] = mapped_column(String(250))
    city: Mapped[str | None] = mapped_column(String(100))
    district: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(100))
    country: Mapped[str | None] = mapped_column(String(100))
    pincode: Mapped[str | None] = mapped_column(String(10))
    phone_number: Mapped[str | None] = mapped_column(String(32))
    mobile_number: Mapped[str | None] = mapped_column(String(32))
    email: Mapped[str | None] = mapped_column(String(254))
    website: Mapped[str | None] = mapped_column(String(255))
    gstin: Mapped[str | None] = mapped_column(String(15))
    pan_number: Mapped[str | None] = mapped_column(String(10))
    drug_license_number_1: Mapped[str | None] = mapped_column(String(100))
    drug_license_number_2: Mapped[str | None] = mapped_column(String(100))
    fssai_license_number: Mapped[str | None] = mapped_column(String(100))
    invoice_prefix: Mapped[str | None] = mapped_column(String(30))
    invoice_footer: Mapped[str | None] = mapped_column(Text)
    terms_and_conditions: Mapped[str | None] = mapped_column(Text)
    default_print_format: Mapped[str] = mapped_column(
        String(10), nullable=False, default="A4", server_default="A4"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
