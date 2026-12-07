from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.hrms import (
    Attendance,
    AttendanceCorrection,
    Department,
    Designation,
    Employee,
    EmployeeLeave,
    EmployeeShift,
    LeaveType,
    Shift,
    ShiftBreak,
)
from app.schemas.hrms import (
    MonthlyAttendanceEmployeeSummary,
    MonthlyAttendanceSummaryTotals,
)

ZERO = Decimal("0")
ONE = Decimal("1")
HALF = Decimal("0.5")
HOUR = Decimal("60")
WORKING_STATUSES = {"present", "late", "half day", "work from home"}
WEEKDAYS = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "tues": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}


def _as_decimal(value: int | Decimal | None) -> Decimal:
    if value is None:
        return ZERO
    return value if isinstance(value, Decimal) else Decimal(value)


def _day_offs(value: str | None) -> set[int]:
    if not value:
        return set()
    result: set[int] = set()
    normalized_value = (
        value.replace("[", "")
        .replace("]", "")
        .replace('"', "")
        .replace("'", "")
        .replace(";", ",")
    )
    for token in normalized_value.split(","):
        normalized = token.strip().lower()
        if normalized in WEEKDAYS:
            result.add(WEEKDAYS[normalized])
        elif normalized.isdigit() and int(normalized) in range(7):
            result.add(int(normalized))
    return result


def _shift_minutes(shift: Shift, break_minutes: int) -> int:
    start = datetime.combine(date(2000, 1, 1), shift.start_time)
    end = datetime.combine(date(2000, 1, 1), shift.end_time)
    if shift.is_overnight or end <= start:
        end += timedelta(days=1)
    return max(0, int((end - start).total_seconds() // 60) - break_minutes)


def _elapsed_minutes(start: datetime, end: datetime, overnight: bool) -> int:
    if start.tzinfo is not None and end.tzinfo is not None:
        start = start.astimezone(timezone.utc)
        end = end.astimezone(timezone.utc)
    else:
        start = start.replace(tzinfo=None)
        end = end.replace(tzinfo=None)
    difference = end - start
    if difference.total_seconds() < 0 and overnight:
        difference += timedelta(days=1)
    return max(0, int(difference.total_seconds() // 60))


def _late_for_shift(
    attendance: Attendance, shift: Shift | None, final_status: str
) -> bool:
    if attendance.late_minutes > 0 or final_status == "late":
        return True
    if shift is None or attendance.check_in_time is None:
        return False
    checked_in = attendance.check_in_time.replace(tzinfo=None)
    if (
        (shift.is_overnight or shift.end_time <= shift.start_time)
        and checked_in.date() == attendance.attendance_date
        and checked_in.time() < shift.start_time
    ):
        checked_in += timedelta(days=1)
    expected = datetime.combine(attendance.attendance_date, shift.start_time) + timedelta(
        minutes=shift.grace_period_minutes
    )
    return checked_in > expected


def _early_departure_for_shift(
    attendance: Attendance, shift: Shift | None
) -> bool:
    if shift is None or attendance.check_out_time is None:
        return False
    overnight = shift.is_overnight or shift.end_time <= shift.start_time
    expected_date = (
        attendance.attendance_date + timedelta(days=1)
        if overnight
        else attendance.attendance_date
    )
    expected_end = datetime.combine(expected_date, shift.end_time)
    actual_end = attendance.check_out_time.replace(tzinfo=None)
    if (
        overnight
        and actual_end.date() == attendance.attendance_date
        and actual_end.time() <= shift.start_time
    ):
        actual_end += timedelta(days=1)
    return actual_end < expected_end


def _work_minutes(attendance: Attendance, shift: Shift | None) -> int:
    if attendance.total_work_minutes > 0:
        return attendance.total_work_minutes
    if attendance.check_in_time is None or attendance.check_out_time is None:
        return 0
    overnight = shift is not None and (
        shift.is_overnight or shift.end_time <= shift.start_time
    )
    return max(
        0,
        _elapsed_minutes(attendance.check_in_time, attendance.check_out_time, overnight)
        - attendance.break_minutes,
    )


def get_monthly_attendance_summary(
    db: Session,
    *,
    month: int,
    year: int,
    employee_id: int | None = None,
    department_id: int | None = None,
    designation_id: int | None = None,
    attendance_status: str | None = None,
) -> tuple[list[MonthlyAttendanceEmployeeSummary], MonthlyAttendanceSummaryTotals]:
    """Calculate live metrics from monthly attendance, schedules, corrections, and approved leave.

    Holidays are identified by attendance status because this schema has no holiday
    calendar. Unscheduled dates without an attendance or leave record are not
    treated as working days or absences.
    """
    month_start = date(year, month, 1)
    month_end = date(year, month, calendar.monthrange(year, month)[1])

    query = select(
        Employee.id,
        Employee.employee_code,
        Employee.employee_name,
        Employee.department,
        Employee.designation,
        Employee.joining_date,
        Employee.resignation_date,
    )
    if employee_id is not None:
        query = query.where(Employee.id == employee_id)
    if department_id is not None:
        department = db.get(Department, department_id)
        if department is None:
            raise HTTPException(status_code=404, detail="Department not found")
        query = query.where(Employee.department == department.name)
    if designation_id is not None:
        designation = db.get(Designation, designation_id)
        if designation is None:
            raise HTTPException(status_code=404, detail="Designation not found")
        query = query.where(Employee.designation == designation.name)

    employee_rows = db.execute(query.order_by(Employee.id)).all()
    if not employee_rows:
        return [], MonthlyAttendanceSummaryTotals(
            total_employees=0,
            total_calendar_days=0,
            working_days=0,
            present_days=ZERO,
            absent_days=ZERO,
            paid_leave_days=ZERO,
            unpaid_leave_days=ZERO,
            half_days=ZERO,
            holidays=0,
            weekly_offs=0,
            late_days=0,
            early_departure_days=0,
            total_working_hours=ZERO,
            overtime_hours=ZERO,
            missing_check_in_days=0,
            missing_check_out_days=0,
        )

    employee_ids = [row.id for row in employee_rows]
    attendance_rows = db.scalars(
        select(Attendance)
        .where(
            Attendance.employee_id.in_(employee_ids),
            Attendance.attendance_date >= month_start,
            Attendance.attendance_date <= month_end,
        )
        .order_by(Attendance.employee_id, Attendance.attendance_date)
    ).all()
    attendance_by_employee_day = {
        (row.employee_id, row.attendance_date): row for row in attendance_rows
    }

    correction_rows = db.execute(
        select(
            AttendanceCorrection.attendance_id,
            AttendanceCorrection.corrected_status,
        )
        .join(Attendance, Attendance.id == AttendanceCorrection.attendance_id)
        .where(
            Attendance.employee_id.in_(employee_ids),
            Attendance.attendance_date >= month_start,
            Attendance.attendance_date <= month_end,
            func.lower(AttendanceCorrection.status) == "approved",
            AttendanceCorrection.corrected_status.is_not(None),
        )
        .order_by(
            AttendanceCorrection.attendance_id,
            AttendanceCorrection.updated_at.desc(),
            AttendanceCorrection.id.desc(),
        )
    ).all()
    corrected_status_by_attendance: dict[int, str] = {}
    for correction in correction_rows:
        corrected_status_by_attendance.setdefault(
            correction.attendance_id, correction.corrected_status
        )

    leave_rows = db.execute(
        select(EmployeeLeave, LeaveType.is_paid)
        .join(LeaveType, LeaveType.id == EmployeeLeave.leave_type_id)
        .where(
            EmployeeLeave.employee_id.in_(employee_ids),
            func.lower(EmployeeLeave.status) == "approved",
            EmployeeLeave.start_date <= month_end,
            EmployeeLeave.end_date >= month_start,
        )
        .order_by(EmployeeLeave.employee_id, EmployeeLeave.start_date, EmployeeLeave.id)
    ).all()
    leaves_by_employee: dict[int, list[tuple[EmployeeLeave, bool]]] = defaultdict(list)
    for leave, is_paid in leave_rows:
        leaves_by_employee[leave.employee_id].append((leave, is_paid))

    assignments = db.execute(
        select(
            EmployeeShift.employee_id,
            EmployeeShift.shift_id,
            EmployeeShift.effective_from,
            EmployeeShift.effective_to,
            EmployeeShift.id,
        )
        .where(
            EmployeeShift.employee_id.in_(employee_ids),
            (EmployeeShift.effective_from.is_(None))
            | (EmployeeShift.effective_from <= month_end),
            (EmployeeShift.effective_to.is_(None))
            | (EmployeeShift.effective_to >= month_start),
        )
        .order_by(EmployeeShift.employee_id, EmployeeShift.effective_from, EmployeeShift.id)
    ).all()
    assignments_by_employee: dict[int, list[tuple]] = defaultdict(list)
    for assignment in assignments:
        assignments_by_employee[assignment.employee_id].append(assignment)

    shift_ids = {row.shift_id for row in assignments}
    shift_ids.update(
        row.shift_id for row in attendance_rows if row.shift_id is not None
    )
    shifts = {
        shift.id: shift
        for shift in db.scalars(select(Shift).where(Shift.id.in_(shift_ids))).all()
    } if shift_ids else {}
    break_rows = db.execute(
        select(ShiftBreak.shift_id, func.sum(ShiftBreak.break_duration_minutes))
        .where(ShiftBreak.shift_id.in_(shift_ids))
        .group_by(ShiftBreak.shift_id)
    ).all() if shift_ids else []
    configured_breaks = {
        shift_id: int(total or 0) for shift_id, total in break_rows
    }

    today = date.today()
    summaries: list[MonthlyAttendanceEmployeeSummary] = []
    status_filter = attendance_status.lower() if attendance_status else None
    for employee in employee_rows:
        first_day = max(month_start, employee.joining_date or month_start)
        last_day = min(month_end, employee.resignation_date or month_end)
        if first_day > last_day:
            continue
        eligible_days = [
            month_start + timedelta(days=offset)
            for offset in range((month_end - month_start).days + 1)
            if first_day <= month_start + timedelta(days=offset) <= last_day
        ]

        def assigned_shift_for(day: date) -> Shift | None:
            applicable = [
                assignment
                for assignment in assignments_by_employee[employee.id]
                if (assignment.effective_from is None or assignment.effective_from <= day)
                and (assignment.effective_to is None or assignment.effective_to >= day)
            ]
            if not applicable:
                return None
            assignment = max(
                applicable,
                key=lambda item: (item.effective_from or date.min, item.id),
            )
            return shifts.get(assignment.shift_id)

        daily_leave: dict[date, list[tuple[Decimal, bool]]] = defaultdict(list)
        for leave, is_paid in leaves_by_employee[employee.id]:
            overlap_start = max(first_day, month_start, leave.start_date)
            overlap_end = min(last_day, month_end, leave.end_date)
            total_leave_dates = (leave.end_date - leave.start_date).days + 1
            if overlap_start > overlap_end or total_leave_dates <= 0:
                continue
            per_date = _as_decimal(leave.number_of_days) / Decimal(total_leave_dates)
            for offset in range((overlap_end - overlap_start).days + 1):
                daily_leave[overlap_start + timedelta(days=offset)].append(
                    (per_date, is_paid)
                )

        metrics: dict[str, int | Decimal] = {
            "total_calendar_days": len(eligible_days),
            "working_days": 0,
            "present_days": ZERO,
            "absent_days": ZERO,
            "paid_leave_days": ZERO,
            "unpaid_leave_days": ZERO,
            "half_days": ZERO,
            "holidays": 0,
            "weekly_offs": 0,
            "late_days": 0,
            "early_departure_days": 0,
            "total_working_hours": ZERO,
            "overtime_hours": ZERO,
            "missing_check_in_days": 0,
            "missing_check_out_days": 0,
        }
        encountered_statuses: set[str] = set()
        for day in eligible_days:
            attendance = attendance_by_employee_day.get((employee.id, day))
            shift = shifts.get(attendance.shift_id) if attendance and attendance.shift_id else None
            if shift is None:
                shift = assigned_shift_for(day)
            final_status = (
                corrected_status_by_attendance.get(attendance.id, attendance.attendance_status)
                if attendance is not None
                else ""
            )
            normalized_status = final_status.lower()
            if normalized_status:
                encountered_statuses.add(normalized_status)

            weekly_off = (
                normalized_status == "weekly off"
                or (
                    shift is not None
                    and day.weekday() in _day_offs(shift.weekly_off_days)
                    and (
                        attendance is None
                        or normalized_status
                        in {"weekly off", "absent", "on leave"}
                    )
                )
            )
            holiday = normalized_status == "holiday"
            if holiday:
                metrics["holidays"] += 1
                continue
            if weekly_off:
                metrics["weekly_offs"] += 1
                continue

            remaining_day = ONE
            leave_parts = sorted(
                daily_leave.get(day, []), key=lambda item: not item[1]
            )
            if shift is None and attendance is None and not leave_parts:
                # Do not infer absences when the employee's work schedule is unknown.
                continue
            metrics["working_days"] += 1
            for amount, is_paid in leave_parts:
                counted = min(max(amount, ZERO), remaining_day)
                if is_paid:
                    metrics["paid_leave_days"] += counted
                else:
                    metrics["unpaid_leave_days"] += counted
                remaining_day -= counted

            if attendance is None:
                if day <= today:
                    metrics["absent_days"] += remaining_day
                if ZERO < remaining_day < ONE:
                    metrics["half_days"] += ONE
                continue

            if ZERO < (ONE - remaining_day) < ONE:
                metrics["half_days"] += ONE
            elif normalized_status == "half day":
                metrics["half_days"] += ONE

            if normalized_status == "half day":
                present = min(HALF, remaining_day)
            elif normalized_status in WORKING_STATUSES:
                present = min(ONE, remaining_day)
            else:
                present = ZERO
            metrics["present_days"] += present
            unaccounted = max(ZERO, remaining_day - present)
            if day <= today:
                metrics["absent_days"] += unaccounted

            if normalized_status in WORKING_STATUSES:
                if attendance.check_in_time is None:
                    metrics["missing_check_in_days"] += 1
                if attendance.check_out_time is None:
                    metrics["missing_check_out_days"] += 1
                if _late_for_shift(attendance, shift, normalized_status):
                    metrics["late_days"] += 1
                if _early_departure_for_shift(attendance, shift):
                    metrics["early_departure_days"] += 1

                worked_minutes = _work_minutes(attendance, shift)
                metrics["total_working_hours"] += Decimal(worked_minutes) / HOUR
                overtime_minutes = attendance.overtime_minutes
                if overtime_minutes <= 0 and shift is not None:
                    break_minutes = configured_breaks.get(
                        shift.id, shift.break_duration_minutes
                    ) or shift.break_duration_minutes
                    expected_minutes = _shift_minutes(shift, break_minutes)
                    overtime_minutes = max(0, worked_minutes - expected_minutes)
                metrics["overtime_hours"] += Decimal(overtime_minutes) / HOUR

        if status_filter is not None and status_filter not in encountered_statuses:
            continue
        summaries.append(
            MonthlyAttendanceEmployeeSummary(
                employee_id=employee.id,
                employee_code=employee.employee_code,
                employee_name=employee.employee_name,
                department=employee.department,
                designation=employee.designation,
                **{
                    key: (
                        value.quantize(Decimal("0.01"))
                        if isinstance(value, Decimal)
                        else value
                    )
                    for key, value in metrics.items()
                },
            )
        )

    summaries.sort(key=lambda summary: summary.employee_id)
    decimal_fields = {
        "present_days",
        "absent_days",
        "paid_leave_days",
        "unpaid_leave_days",
        "half_days",
        "total_working_hours",
        "overtime_hours",
    }
    total_values: dict[str, int | Decimal] = {
        field: sum(
            (getattr(summary, field) for summary in summaries),
            ZERO if field in decimal_fields else 0,
        )
        for field in (
            "total_calendar_days",
            "working_days",
            "present_days",
            "absent_days",
            "paid_leave_days",
            "unpaid_leave_days",
            "half_days",
            "holidays",
            "weekly_offs",
            "late_days",
            "early_departure_days",
            "total_working_hours",
            "overtime_hours",
            "missing_check_in_days",
            "missing_check_out_days",
        )
    }
    totals = MonthlyAttendanceSummaryTotals(
        total_employees=len(summaries),
        **{
            field: (
                value.quantize(Decimal("0.01"))
                if isinstance(value, Decimal)
                else value
            )
            for field, value in total_values.items()
        },
    )
    return summaries, totals
