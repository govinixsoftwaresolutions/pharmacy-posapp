"""Add employee, attendance, leave, and shift management tables

Revision ID: 59f1b5444e35
Revises: 9c8f6e4d3a80
Create Date: 2026-11-11
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "59f1b5444e35"
down_revision: Union[str, Sequence[str], None] = "9c8f6e4d3a80"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "departments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_departments_name"), "departments", ["name"], unique=True)

    op.create_table(
        "designations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_designations_name"), "designations", ["name"], unique=True)

    op.create_table(
        "employees",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("employee_code", sa.String(length=50), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("employee_name", sa.String(length=200), nullable=False),
        sa.Column("profile_image", sa.String(length=255), nullable=True),
        sa.Column("gender", sa.String(length=20), nullable=True),
        sa.Column("date_of_birth", sa.Date(), nullable=True),
        sa.Column("mobile_number", sa.String(length=32), nullable=True),
        sa.Column("alternate_mobile", sa.String(length=32), nullable=True),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("city", sa.String(length=100), nullable=True),
        sa.Column("state", sa.String(length=100), nullable=True),
        sa.Column("pincode", sa.String(length=10), nullable=True),
        sa.Column("emergency_contact_name", sa.String(length=200), nullable=True),
        sa.Column("emergency_contact_number", sa.String(length=32), nullable=True),
        sa.Column("designation", sa.String(length=150), nullable=True),
        sa.Column("department", sa.String(length=150), nullable=True),
        sa.Column("joining_date", sa.Date(), nullable=True),
        sa.Column("employment_type", sa.String(length=30), server_default="Full Time", nullable=True),
        sa.Column("reporting_manager_id", sa.Integer(), nullable=True),
        sa.Column("basic_salary", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False),
        sa.Column("bank_name", sa.String(length=200), nullable=True),
        sa.Column("bank_account_number_encrypted", sa.Text(), nullable=True),
        sa.Column("bank_ifsc", sa.String(length=30), nullable=True),
        sa.Column("pan_number_encrypted", sa.String(length=50), nullable=True),
        sa.Column("employment_status", sa.String(length=20), server_default="Active", nullable=False),
        sa.Column("resignation_date", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reporting_manager_id"], ["employees.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("employee_code", name="uq_employees_employee_code"),
        sa.UniqueConstraint("user_id", name="uq_employees_user_id"),
    )
    op.create_index(op.f("ix_employees_employee_code"), "employees", ["employee_code"], unique=True)
    op.create_index(op.f("ix_employees_user_id"), "employees", ["user_id"], unique=True)
    op.create_index(op.f("ix_employees_employee_name"), "employees", ["employee_name"], unique=False)
    op.create_index(op.f("ix_employees_mobile_number"), "employees", ["mobile_number"], unique=False)
    op.create_index(op.f("ix_employees_email"), "employees", ["email"], unique=False)
    op.create_index(op.f("ix_employees_reporting_manager_id"), "employees", ["reporting_manager_id"], unique=False)
    op.create_check_constraint(
        "ck_employees_employment_status",
        "employees",
        "employment_status IN ('Active', 'Inactive', 'On Leave', 'Resigned', 'Terminated')",
    )
    op.create_check_constraint(
        "ck_employees_employment_type",
        "employees",
        "employment_type IN ('Full Time', 'Part Time', 'Contract', 'Temporary', 'Internship')",
    )

    op.create_table(
        "shifts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("shift_code", sa.String(length=50), nullable=False),
        sa.Column("shift_name", sa.String(length=100), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.Column("break_duration_minutes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("grace_period_minutes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("weekly_off_days", sa.String(length=200), nullable=True),
        sa.Column("is_overnight", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("shift_code", name="uq_shifts_shift_code"),
    )
    op.create_index(op.f("ix_shifts_shift_code"), "shifts", ["shift_code"], unique=True)
    op.create_index(op.f("ix_shifts_shift_name"), "shifts", ["shift_name"], unique=False)

    op.create_table(
        "shift_breaks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("shift_id", sa.Integer(), nullable=False),
        sa.Column("break_start", sa.Time(), nullable=False),
        sa.Column("break_end", sa.Time(), nullable=False),
        sa.Column("break_duration_minutes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["shift_id"], ["shifts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "employee_shifts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("shift_id", sa.Integer(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["shift_id"], ["shifts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "attendance",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("attendance_date", sa.Date(), nullable=False),
        sa.Column("shift_id", sa.Integer(), nullable=True),
        sa.Column("check_in_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("check_out_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_work_minutes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("break_minutes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("late_minutes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("overtime_minutes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("attendance_status", sa.String(length=20), server_default="Present", nullable=False),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["shift_id"], ["shifts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("employee_id", "attendance_date", name="uq_attendance_employee_date"),
    )
    op.create_index(op.f("ix_attendance_employee_id"), "attendance", ["employee_id"], unique=False)
    op.create_index(op.f("ix_attendance_attendance_date"), "attendance", ["attendance_date"], unique=False)
    op.create_index(op.f("ix_attendance_shift_id"), "attendance", ["shift_id"], unique=False)
    op.create_index(op.f("ix_attendance_approved_by"), "attendance", ["approved_by"], unique=False)
    op.create_check_constraint(
        "ck_attendance_attendance_status",
        "attendance",
        "attendance_status IN ('Present', 'Absent', 'Half Day', 'Late', 'On Leave', 'Weekly Off', 'Holiday', 'Work From Home')",
    )

    op.create_table(
        "attendance_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("attendance_id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=40), server_default="check_in", nullable=False),
        sa.Column("event_time", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("device_info", sa.String(length=255), nullable=True),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["attendance_id"], ["attendance.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_attendance_logs_attendance_id"), "attendance_logs", ["attendance_id"], unique=False)
    op.create_index(op.f("ix_attendance_logs_employee_id"), "attendance_logs", ["employee_id"], unique=False)

    op.create_table(
        "attendance_corrections",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("attendance_id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("requested_by", sa.Integer(), nullable=True),
        sa.Column("original_status", sa.String(length=20), nullable=True),
        sa.Column("corrected_status", sa.String(length=20), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["attendance_id"], ["attendance.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_attendance_corrections_attendance_id"), "attendance_corrections", ["attendance_id"], unique=False)
    op.create_index(op.f("ix_attendance_corrections_employee_id"), "attendance_corrections", ["employee_id"], unique=False)
    op.create_index(op.f("ix_attendance_corrections_requested_by"), "attendance_corrections", ["requested_by"], unique=False)
    op.create_index(op.f("ix_attendance_corrections_approved_by"), "attendance_corrections", ["approved_by"], unique=False)

    op.create_table(
        "leave_types",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_paid", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("max_days_per_year", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_leave_types_name"), "leave_types", ["name"], unique=True)

    op.create_table(
        "leave_balances",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("leave_type_id", sa.Integer(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("available_days", sa.Numeric(precision=7, scale=2), server_default="0", nullable=False),
        sa.Column("used_days", sa.Numeric(precision=7, scale=2), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["leave_type_id"], ["leave_types.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("employee_id", "leave_type_id", "year", name="uq_leave_balances_employee_type_year"),
    )
    op.create_index(op.f("ix_leave_balances_employee_id"), "leave_balances", ["employee_id"], unique=False)
    op.create_index(op.f("ix_leave_balances_leave_type_id"), "leave_balances", ["leave_type_id"], unique=False)
    op.create_index(op.f("ix_leave_balances_year"), "leave_balances", ["year"], unique=False)

    op.create_table(
        "employee_leaves",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("leave_type_id", sa.Integer(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("number_of_days", sa.Numeric(precision=5, scale=2), server_default="0", nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["leave_type_id"], ["leave_types.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_employee_leaves_employee_id"), "employee_leaves", ["employee_id"], unique=False)
    op.create_index(op.f("ix_employee_leaves_leave_type_id"), "employee_leaves", ["leave_type_id"], unique=False)
    op.create_index(op.f("ix_employee_leaves_start_date"), "employee_leaves", ["start_date"], unique=False)
    op.create_index(op.f("ix_employee_leaves_approved_by"), "employee_leaves", ["approved_by"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_employee_leaves_approved_by"), table_name="employee_leaves")
    op.drop_index(op.f("ix_employee_leaves_start_date"), table_name="employee_leaves")
    op.drop_index(op.f("ix_employee_leaves_leave_type_id"), table_name="employee_leaves")
    op.drop_index(op.f("ix_employee_leaves_employee_id"), table_name="employee_leaves")
    op.drop_table("employee_leaves")

    op.drop_index(op.f("ix_leave_balances_year"), table_name="leave_balances")
    op.drop_index(op.f("ix_leave_balances_leave_type_id"), table_name="leave_balances")
    op.drop_index(op.f("ix_leave_balances_employee_id"), table_name="leave_balances")
    op.drop_table("leave_balances")

    op.drop_index(op.f("ix_leave_types_name"), table_name="leave_types")
    op.drop_table("leave_types")

    op.drop_index(op.f("ix_attendance_corrections_approved_by"), table_name="attendance_corrections")
    op.drop_index(op.f("ix_attendance_corrections_requested_by"), table_name="attendance_corrections")
    op.drop_index(op.f("ix_attendance_corrections_employee_id"), table_name="attendance_corrections")
    op.drop_index(op.f("ix_attendance_corrections_attendance_id"), table_name="attendance_corrections")
    op.drop_table("attendance_corrections")

    op.drop_index(op.f("ix_attendance_logs_employee_id"), table_name="attendance_logs")
    op.drop_index(op.f("ix_attendance_logs_attendance_id"), table_name="attendance_logs")
    op.drop_table("attendance_logs")

    op.drop_index(op.f("ix_attendance_approved_by"), table_name="attendance")
    op.drop_index(op.f("ix_attendance_shift_id"), table_name="attendance")
    op.drop_index(op.f("ix_attendance_attendance_date"), table_name="attendance")
    op.drop_index(op.f("ix_attendance_employee_id"), table_name="attendance")
    op.drop_table("attendance")

    op.drop_table("employee_shifts")
    op.drop_table("shift_breaks")

    op.drop_index(op.f("ix_shifts_shift_name"), table_name="shifts")
    op.drop_index(op.f("ix_shifts_shift_code"), table_name="shifts")
    op.drop_table("shifts")

    op.drop_index(op.f("ix_employees_reporting_manager_id"), table_name="employees")
    op.drop_index(op.f("ix_employees_email"), table_name="employees")
    op.drop_index(op.f("ix_employees_mobile_number"), table_name="employees")
    op.drop_index(op.f("ix_employees_employee_name"), table_name="employees")
    op.drop_index(op.f("ix_employees_user_id"), table_name="employees")
    op.drop_index(op.f("ix_employees_employee_code"), table_name="employees")
    op.drop_table("employees")

    op.drop_index(op.f("ix_designations_name"), table_name="designations")
    op.drop_table("designations")

    op.drop_index(op.f("ix_departments_name"), table_name="departments")
    op.drop_table("departments")
