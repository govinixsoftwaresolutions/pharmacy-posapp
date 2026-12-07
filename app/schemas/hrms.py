from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DepartmentCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str | None = None
    is_active: bool = True


class DepartmentRead(ORMModel):
    id: int
    name: str
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class DesignationCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str | None = None
    is_active: bool = True


class DesignationRead(ORMModel):
    id: int
    name: str
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class EmployeeCreate(BaseModel):
    employee_code: str | None = Field(default=None, max_length=50)
    user_id: int | None = None
    employee_name: str = Field(..., min_length=1, max_length=200)
    profile_image: str | None = None
    gender: str | None = Field(default=None, max_length=20)
    date_of_birth: date | None = None
    mobile_number: str | None = Field(default=None, max_length=32)
    alternate_mobile: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    address: str | None = None
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    pincode: str | None = Field(default=None, max_length=10)
    emergency_contact_name: str | None = Field(default=None, max_length=200)
    emergency_contact_number: str | None = Field(default=None, max_length=32)
    designation: str | None = Field(default=None, max_length=150)
    department: str | None = Field(default=None, max_length=150)
    joining_date: date | None = None
    employment_type: str | None = Field(default="Full Time", max_length=30)
    reporting_manager_id: int | None = None
    basic_salary: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=2)
    bank_name: str | None = Field(default=None, max_length=200)
    bank_account_number_encrypted: str | None = None
    bank_ifsc: str | None = Field(default=None, max_length=30)
    pan_number_encrypted: str | None = Field(default=None, max_length=50)
    employment_status: str = Field(default="Active", max_length=20)
    resignation_date: date | None = None

    @field_validator("employee_code")
    @classmethod
    def validate_employee_code(cls, value: str | None) -> str | None:
        if value is not None:
            value = value.strip()
            return value or None
        return value


class EmployeeUpdate(BaseModel):
    employee_code: str | None = Field(default=None, max_length=50)
    user_id: int | None = None
    employee_name: str | None = Field(default=None, min_length=1, max_length=200)
    profile_image: str | None = None
    gender: str | None = Field(default=None, max_length=20)
    date_of_birth: date | None = None
    mobile_number: str | None = Field(default=None, max_length=32)
    alternate_mobile: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    address: str | None = None
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    pincode: str | None = Field(default=None, max_length=10)
    emergency_contact_name: str | None = Field(default=None, max_length=200)
    emergency_contact_number: str | None = Field(default=None, max_length=32)
    designation: str | None = Field(default=None, max_length=150)
    department: str | None = Field(default=None, max_length=150)
    joining_date: date | None = None
    employment_type: str | None = Field(default=None, max_length=30)
    reporting_manager_id: int | None = None
    basic_salary: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    bank_name: str | None = Field(default=None, max_length=200)
    bank_account_number_encrypted: str | None = None
    bank_ifsc: str | None = Field(default=None, max_length=30)
    pan_number_encrypted: str | None = Field(default=None, max_length=50)
    employment_status: str | None = Field(default=None, max_length=20)
    resignation_date: date | None = None


class EmployeeRead(ORMModel):
    id: int
    employee_code: str
    user_id: int | None
    employee_name: str
    profile_image: str | None
    gender: str | None
    date_of_birth: date | None
    mobile_number: str | None
    alternate_mobile: str | None
    email: str | None
    address: str | None
    city: str | None
    state: str | None
    pincode: str | None
    emergency_contact_name: str | None
    emergency_contact_number: str | None
    designation: str | None
    department: str | None
    joining_date: date | None
    employment_type: str | None
    reporting_manager_id: int | None
    basic_salary: Decimal
    bank_name: str | None
    bank_account_number_encrypted: str | None
    bank_ifsc: str | None
    pan_number_encrypted: str | None
    employment_status: str
    resignation_date: date | None
    created_at: datetime
    updated_at: datetime


class ShiftCreate(BaseModel):
    shift_code: str = Field(..., min_length=1, max_length=50)
    shift_name: str = Field(..., min_length=1, max_length=100)
    start_time: time
    end_time: time
    break_duration_minutes: int = Field(default=0, ge=0)
    grace_period_minutes: int = Field(default=0, ge=0)
    weekly_off_days: str | None = Field(default=None, max_length=200)
    is_overnight: bool = False
    is_active: bool = True


class ShiftUpdate(BaseModel):
    shift_code: str | None = Field(default=None, min_length=1, max_length=50)
    shift_name: str | None = Field(default=None, min_length=1, max_length=100)
    start_time: time | None = None
    end_time: time | None = None
    break_duration_minutes: int | None = Field(default=None, ge=0)
    grace_period_minutes: int | None = Field(default=None, ge=0)
    weekly_off_days: str | None = Field(default=None, max_length=200)
    is_overnight: bool | None = None
    is_active: bool | None = None


class ShiftRead(ORMModel):
    id: int
    shift_code: str
    shift_name: str
    start_time: time
    end_time: time
    break_duration_minutes: int
    grace_period_minutes: int
    weekly_off_days: str | None
    is_overnight: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime


class AttendanceCreate(BaseModel):
    employee_id: int = Field(..., gt=0)
    attendance_date: date | None = None
    shift_id: int | None = None
    check_in_time: datetime | None = None
    check_out_time: datetime | None = None
    total_work_minutes: int = Field(default=0, ge=0)
    break_minutes: int = Field(default=0, ge=0)
    late_minutes: int = Field(default=0, ge=0)
    overtime_minutes: int = Field(default=0, ge=0)
    attendance_status: Literal[
        "Present",
        "Absent",
        "Half Day",
        "Late",
        "On Leave",
        "Weekly Off",
        "Holiday",
        "Work From Home",
    ] = "Present"
    remarks: str | None = None
    approved_by: int | None = None


class AttendanceUpdate(BaseModel):
    employee_id: int | None = Field(default=None, gt=0)
    attendance_date: date | None = None
    shift_id: int | None = None
    check_in_time: datetime | None = None
    check_out_time: datetime | None = None
    total_work_minutes: int | None = Field(default=None, ge=0)
    break_minutes: int | None = Field(default=None, ge=0)
    late_minutes: int | None = Field(default=None, ge=0)
    overtime_minutes: int | None = Field(default=None, ge=0)
    attendance_status: Literal[
        "Present",
        "Absent",
        "Half Day",
        "Late",
        "On Leave",
        "Weekly Off",
        "Holiday",
        "Work From Home",
    ] | None = None
    remarks: str | None = None
    approved_by: int | None = None


class AttendanceRead(ORMModel):
    id: int
    employee_id: int
    attendance_date: date
    shift_id: int | None
    check_in_time: datetime | None
    check_out_time: datetime | None
    total_work_minutes: int
    break_minutes: int
    late_minutes: int
    overtime_minutes: int
    attendance_status: str
    remarks: str | None
    approved_by: int | None
    created_at: datetime
    updated_at: datetime


class AttendanceCorrectionCreate(BaseModel):
    attendance_id: int = Field(..., gt=0)
    employee_id: int = Field(..., gt=0)
    requested_by: int | None = None
    original_status: str | None = Field(default=None, max_length=20)
    corrected_status: Literal[
        "Present",
        "Absent",
        "Half Day",
        "Late",
        "On Leave",
        "Weekly Off",
        "Holiday",
        "Work From Home",
    ] | None = None
    reason: str | None = None
    status: str = Field(default="pending", max_length=20)
    approved_by: int | None = None


class AttendanceCorrectionRead(ORMModel):
    id: int
    attendance_id: int
    employee_id: int
    requested_by: int | None
    original_status: str | None
    corrected_status: str | None
    reason: str | None
    status: str
    approved_by: int | None
    created_at: datetime
    updated_at: datetime


class LeaveTypeCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    description: str | None = None
    is_paid: bool = True
    max_days_per_year: int = Field(default=0, ge=0)
    is_active: bool = True


class LeaveTypeRead(ORMModel):
    id: int
    name: str
    description: str | None
    is_paid: bool
    max_days_per_year: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class LeaveBalanceRead(ORMModel):
    id: int
    employee_id: int
    leave_type_id: int
    year: int
    available_days: Decimal
    used_days: Decimal
    created_at: datetime
    updated_at: datetime


class LeaveRequestCreate(BaseModel):
    employee_id: int = Field(..., gt=0)
    leave_type_id: int = Field(..., gt=0)
    start_date: date
    end_date: date
    number_of_days: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=5, decimal_places=2)
    reason: str | None = None
    status: str = Field(default="pending", max_length=20)
    approved_by: int | None = None


class LeaveRequestDecision(BaseModel):
    remarks: str | None = Field(default=None, max_length=2000)


class LeaveRequestRead(ORMModel):
    id: int
    employee_id: int
    leave_type_id: int
    start_date: date
    end_date: date
    number_of_days: Decimal
    reason: str | None
    status: str
    approved_by: int | None
    approval_remarks: str | None = None
    rejection_reason: str | None = None
    created_at: datetime
    updated_at: datetime


class LeaveApprovalHistoryRead(ORMModel):
    id: int
    leave_request_id: int
    acted_by: int
    previous_status: str
    new_status: str
    remarks: str | None
    created_at: datetime


class MonthlyAttendanceEmployeeSummary(BaseModel):
    employee_id: int
    employee_code: str
    employee_name: str
    department: str | None
    designation: str | None
    total_calendar_days: int
    working_days: int
    present_days: Decimal
    absent_days: Decimal
    paid_leave_days: Decimal
    unpaid_leave_days: Decimal
    half_days: Decimal
    holidays: int
    weekly_offs: int
    late_days: int
    early_departure_days: int
    total_working_hours: Decimal
    overtime_hours: Decimal
    missing_check_in_days: int
    missing_check_out_days: int


class MonthlyAttendanceSummaryTotals(BaseModel):
    total_employees: int
    total_calendar_days: int
    working_days: int
    present_days: Decimal
    absent_days: Decimal
    paid_leave_days: Decimal
    unpaid_leave_days: Decimal
    half_days: Decimal
    holidays: int
    weekly_offs: int
    late_days: int
    early_departure_days: int
    total_working_hours: Decimal
    overtime_hours: Decimal
    missing_check_in_days: int
    missing_check_out_days: int


class MonthlyAttendancePagination(BaseModel):
    page: int
    page_size: int
    total_records: int


class MonthlyAttendanceSummaryRead(BaseModel):
    month: int
    year: int
    summary: MonthlyAttendanceSummaryTotals
    employees: list[MonthlyAttendanceEmployeeSummary]
    pagination: MonthlyAttendancePagination


class MonthlyAttendanceEmployeeRead(BaseModel):
    month: int
    year: int
    employee: MonthlyAttendanceEmployeeSummary
