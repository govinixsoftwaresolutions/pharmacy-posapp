import csv
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.models import (
    Attendance,
    AttendanceCorrection,
    Department,
    Designation,
    Employee,
    EmployeeLeave,
    LeaveBalance,
    LeaveApprovalHistory,
    LeaveType,
    Permission,
    RolePermission,
    Shift,
    User,
)
from app.core.exceptions import AppException, integrity_error_http_exception
from app.schemas.hrms import (
    AttendanceCorrectionCreate,
    AttendanceCorrectionRead,
    AttendanceCreate,
    AttendanceRead,
    AttendanceUpdate,
    DepartmentCreate,
    DepartmentRead,
    DesignationCreate,
    DesignationRead,
    EmployeeCreate,
    EmployeeRead,
    EmployeeUpdate,
    LeaveBalanceRead,
    LeaveApprovalHistoryRead,
    LeaveRequestDecision,
    LeaveRequestCreate,
    LeaveRequestRead,
    LeaveTypeCreate,
    LeaveTypeRead,
    MonthlyAttendanceEmployeeRead,
    MonthlyAttendanceEmployeeSummary,
    MonthlyAttendanceSummaryRead,
    ShiftCreate,
    ShiftRead,
    ShiftUpdate,
)
from app.services.hrms_attendance_summary import get_monthly_attendance_summary

router = APIRouter(prefix="/hrms", tags=["HRMS"])


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        raise integrity_error_http_exception(exc, db) from exc


def _get_or_404(db: Session, model, record_id: int):
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"{model.__name__} not found")
    return record


def _get_leave_for_update(db: Session, leave_request_id: int) -> EmployeeLeave:
    leave_request = db.scalar(
        select(EmployeeLeave)
        .where(EmployeeLeave.id == leave_request_id)
        .with_for_update()
    )
    if leave_request is None:
        raise HTTPException(status_code=404, detail="EmployeeLeave not found")
    return leave_request


def _can_view_all_leave(db: Session, actor: User) -> bool:
    return (
        db.scalar(
            select(RolePermission.permission_id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(
                RolePermission.role_id == actor.role_id,
                Permission.code == "hrms.leave.view_all",
            )
        )
        is not None
    )


def _employee_id_for_user(db: Session, actor: User) -> int | None:
    return db.scalar(select(Employee.id).where(Employee.user_id == actor.id))


def _normalize_phone(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = "".join(ch for ch in str(value).strip() if ch.isdigit())
    return cleaned or None


def _generate_employee_code(db: Session) -> str:
    last = db.scalar(
        select(Employee.employee_code)
        .where(Employee.employee_code.like("EMP-%"))
        .order_by(Employee.id.desc())
        .limit(1)
    )
    if not last:
        return "EMP-0001"
    try:
        suffix = int(str(last).split("-")[-1])
    except ValueError:
        suffix = 0
    return f"EMP-{suffix + 1:04d}"


@router.get("/departments", response_model=list[DepartmentRead])
def list_departments(db: Session = Depends(get_db)):
    return db.scalars(select(Department).order_by(Department.id)).all()


@router.post("/departments", response_model=DepartmentRead, status_code=status.HTTP_201_CREATED)
def create_department(payload: DepartmentCreate, db: Session = Depends(get_db)):
    department = Department(**payload.model_dump())
    db.add(department)
    _commit(db)
    db.refresh(department)
    return department


@router.get("/designations", response_model=list[DesignationRead])
def list_designations(db: Session = Depends(get_db)):
    return db.scalars(select(Designation).order_by(Designation.id)).all()


@router.post("/designations", response_model=DesignationRead, status_code=status.HTTP_201_CREATED)
def create_designation(payload: DesignationCreate, db: Session = Depends(get_db)):
    designation = Designation(**payload.model_dump())
    db.add(designation)
    _commit(db)
    db.refresh(designation)
    return designation


@router.get("/employees", response_model=list[EmployeeRead])
def list_employees(
    q: str | None = Query(default=None),
    department: str | None = Query(default=None),
    employment_status: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    query = select(Employee)
    if q:
        query = query.where(
            or_(
                Employee.employee_name.ilike(f"%{q}%"),
                Employee.employee_code.ilike(f"%{q}%"),
                Employee.mobile_number.ilike(f"%{q}%"),
            )
        )
    if department:
        query = query.where(Employee.department == department)
    if employment_status:
        query = query.where(Employee.employment_status == employment_status)
    query = query.order_by(Employee.id)
    return db.scalars(query).all()


@router.post("/employees", response_model=EmployeeRead, status_code=status.HTTP_201_CREATED)
def create_employee(payload: EmployeeCreate, db: Session = Depends(get_db)):
    data = payload.model_dump(exclude_unset=True)
    if not data.get("employee_code"):
        data["employee_code"] = _generate_employee_code(db)
    if data.get("user_id") is not None:
        user = db.get(User, data["user_id"])
        if user is None:
            raise HTTPException(status_code=404, detail="user_id not found")
    if data.get("mobile_number"):
        normalized = _normalize_phone(data["mobile_number"])
        if normalized:
            if db.scalar(
                select(Employee.id).where(Employee.mobile_number == normalized).limit(1)
            ):
                raise HTTPException(
                    status_code=409,
                    detail="An employee with this mobile number already exists.",
                )
            data["mobile_number"] = normalized
    if data.get("employee_name"):
        data["employee_name"] = str(data["employee_name"]).strip()
    if not data.get("employee_name"):
        raise HTTPException(status_code=422, detail="employee_name is required")

    employee = Employee(**data)
    db.add(employee)
    _commit(db)
    db.refresh(employee)
    return employee


@router.get("/employees/{employee_id}", response_model=EmployeeRead)
def get_employee(employee_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, Employee, employee_id)


@router.patch("/employees/{employee_id}", response_model=EmployeeRead)
def update_employee(employee_id: int, payload: EmployeeUpdate, db: Session = Depends(get_db)):
    employee = _get_or_404(db, Employee, employee_id)
    data = payload.model_dump(exclude_unset=True)
    if "mobile_number" in data and data["mobile_number"]:
        mobile = _normalize_phone(data["mobile_number"])
        if mobile:
            existing = db.scalar(
                select(Employee.id)
                .where(Employee.mobile_number == mobile)
                .where(Employee.id != employee_id)
                .limit(1)
            )
            if existing is not None:
                raise HTTPException(
                    status_code=409,
                    detail="An employee with this mobile number already exists.",
                )
            data["mobile_number"] = mobile
    for field, value in data.items():
        setattr(employee, field, value)
    _commit(db)
    db.refresh(employee)
    return employee


@router.post("/employees/{employee_id}/activate", response_model=EmployeeRead)
def activate_employee(employee_id: int, db: Session = Depends(get_db)):
    employee = _get_or_404(db, Employee, employee_id)
    employee.employment_status = "Active"
    _commit(db)
    db.refresh(employee)
    return employee


@router.post("/employees/{employee_id}/deactivate", response_model=EmployeeRead)
def deactivate_employee(employee_id: int, db: Session = Depends(get_db)):
    employee = _get_or_404(db, Employee, employee_id)
    employee.employment_status = "Inactive"
    _commit(db)
    db.refresh(employee)
    return employee


@router.get("/shifts", response_model=list[ShiftRead])
def list_shifts(db: Session = Depends(get_db)):
    return db.scalars(select(Shift).order_by(Shift.id)).all()


@router.post("/shifts", response_model=ShiftRead, status_code=status.HTTP_201_CREATED)
def create_shift(payload: ShiftCreate, db: Session = Depends(get_db)):
    shift = Shift(**payload.model_dump())
    db.add(shift)
    _commit(db)
    db.refresh(shift)
    return shift


@router.patch("/shifts/{shift_id}", response_model=ShiftRead)
def update_shift(shift_id: int, payload: ShiftUpdate, db: Session = Depends(get_db)):
    shift = _get_or_404(db, Shift, shift_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(shift, field, value)
    _commit(db)
    db.refresh(shift)
    return shift


ATTENDANCE_STATUSES = {
    "Present",
    "Absent",
    "Half Day",
    "Late",
    "On Leave",
    "Weekly Off",
    "Holiday",
    "Work From Home",
}


def _monthly_summary(
    db: Session,
    *,
    month: int | None,
    year: int | None,
    employee_id: int | None,
    department_id: int | None,
    designation_id: int | None,
    attendance_status: str | None,
):
    current_date = date.today()
    selected_month = month or current_date.month
    selected_year = year or current_date.year
    if attendance_status is not None and attendance_status not in ATTENDANCE_STATUSES:
        raise HTTPException(
            status_code=422,
            detail=f"attendance_status must be one of: {', '.join(sorted(ATTENDANCE_STATUSES))}.",
        )
    employees, summary = get_monthly_attendance_summary(
        db,
        month=selected_month,
        year=selected_year,
        employee_id=employee_id,
        department_id=department_id,
        designation_id=designation_id,
        attendance_status=attendance_status,
    )
    return selected_month, selected_year, employees, summary


@router.get(
    "/attendance/monthly-summary/export",
    summary="Export monthly attendance summary as CSV",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_monthly_attendance_summary(
    month: int | None = Query(default=None, ge=1, le=12),
    year: int | None = Query(default=None, ge=1900, le=9999),
    employee_id: int | None = Query(default=None, gt=0),
    department_id: int | None = Query(default=None, gt=0),
    designation_id: int | None = Query(default=None, gt=0),
    attendance_status: str | None = Query(default=None, max_length=20),
    db: Session = Depends(get_db),
):
    selected_month, selected_year, employees, _ = _monthly_summary(
        db,
        month=month,
        year=year,
        employee_id=employee_id,
        department_id=department_id,
        designation_id=designation_id,
        attendance_status=attendance_status,
    )
    output = StringIO()
    fields = list(MonthlyAttendanceEmployeeSummary.model_fields)
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for employee in employees:
        row = employee.model_dump()
        writer.writerow(
            {
                field: str(value) if value is not None else ""
                for field, value in row.items()
            }
        )
    filename = f"attendance-summary-{selected_year}-{selected_month:02d}.csv"
    return Response(
        content=output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/attendance/monthly-summary/{employee_id}",
    summary="Get one employee's monthly attendance summary",
    response_model=MonthlyAttendanceEmployeeRead,
)
def get_employee_monthly_attendance_summary(
    employee_id: int,
    month: int | None = Query(default=None, ge=1, le=12),
    year: int | None = Query(default=None, ge=1900, le=9999),
    department_id: int | None = Query(default=None, gt=0),
    designation_id: int | None = Query(default=None, gt=0),
    attendance_status: str | None = Query(default=None, max_length=20),
    db: Session = Depends(get_db),
):
    _get_or_404(db, Employee, employee_id)
    selected_month, selected_year, employees, _ = _monthly_summary(
        db,
        month=month,
        year=year,
        employee_id=employee_id,
        department_id=department_id,
        designation_id=designation_id,
        attendance_status=attendance_status,
    )
    if not employees:
        raise HTTPException(
            status_code=404,
            detail="No attendance summary is available for this employee and month.",
        )
    return {
        "month": selected_month,
        "year": selected_year,
        "employee": employees[0],
    }


@router.get(
    "/attendance/monthly-summary",
    summary="List monthly attendance summaries",
    response_model=MonthlyAttendanceSummaryRead,
)
def list_monthly_attendance_summary(
    month: int | None = Query(default=None, ge=1, le=12),
    year: int | None = Query(default=None, ge=1900, le=9999),
    employee_id: int | None = Query(default=None, gt=0),
    department_id: int | None = Query(default=None, gt=0),
    designation_id: int | None = Query(default=None, gt=0),
    attendance_status: str | None = Query(default=None, max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
):
    selected_month, selected_year, employees, summary = _monthly_summary(
        db,
        month=month,
        year=year,
        employee_id=employee_id,
        department_id=department_id,
        designation_id=designation_id,
        attendance_status=attendance_status,
    )
    start = (page - 1) * page_size
    return {
        "month": selected_month,
        "year": selected_year,
        "summary": summary,
        "employees": employees[start : start + page_size],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total_records": len(employees),
        },
    }


@router.get("/attendance", response_model=list[AttendanceRead])
def list_attendance(
    employee_id: int | None = Query(default=None),
    attendance_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
):
    query = select(Attendance)
    if employee_id is not None:
        query = query.where(Attendance.employee_id == employee_id)
    if attendance_date is not None:
        query = query.where(Attendance.attendance_date == attendance_date)
    query = query.order_by(Attendance.attendance_date.desc(), Attendance.id.desc())
    return db.scalars(query).all()


@router.post("/attendance/check-in", response_model=AttendanceRead, status_code=status.HTTP_201_CREATED)
def check_in(payload: AttendanceCreate, db: Session = Depends(get_db)):
    employee = _get_or_404(db, Employee, payload.employee_id)
    today = payload.attendance_date or date.today()
    existing = db.scalar(
        select(Attendance).where(
            Attendance.employee_id == employee.id,
            Attendance.attendance_date == today,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="Attendance already exists for this employee on the selected date.")
    attendance = Attendance(
        employee_id=employee.id,
        attendance_date=today,
        shift_id=payload.shift_id,
        check_in_time=payload.check_in_time or None,
        check_out_time=payload.check_out_time,
        total_work_minutes=payload.total_work_minutes,
        break_minutes=payload.break_minutes,
        late_minutes=payload.late_minutes,
        overtime_minutes=payload.overtime_minutes,
        attendance_status=payload.attendance_status,
        remarks=payload.remarks,
        approved_by=payload.approved_by,
    )
    db.add(attendance)
    _commit(db)
    db.refresh(attendance)
    return attendance


@router.post("/attendance/check-out", response_model=AttendanceRead)
def check_out(payload: AttendanceUpdate, db: Session = Depends(get_db)):
    if payload.employee_id is None or payload.attendance_date is None:
        raise HTTPException(status_code=422, detail="employee_id and attendance_date are required")
    attendance = db.scalar(
        select(Attendance).where(
            Attendance.employee_id == payload.employee_id,
            Attendance.attendance_date == payload.attendance_date,
        )
    )
    if attendance is None:
        raise HTTPException(status_code=404, detail="Attendance record not found")
    if payload.check_out_time is not None:
        attendance.check_out_time = payload.check_out_time
    if payload.total_work_minutes is not None:
        attendance.total_work_minutes = payload.total_work_minutes
    if payload.break_minutes is not None:
        attendance.break_minutes = payload.break_minutes
    if payload.late_minutes is not None:
        attendance.late_minutes = payload.late_minutes
    if payload.overtime_minutes is not None:
        attendance.overtime_minutes = payload.overtime_minutes
    if payload.attendance_status is not None:
        attendance.attendance_status = payload.attendance_status
    if payload.remarks is not None:
        attendance.remarks = payload.remarks
    _commit(db)
    db.refresh(attendance)
    return attendance


@router.post("/attendance/corrections", response_model=AttendanceCorrectionRead, status_code=status.HTTP_201_CREATED)
def create_attendance_correction(payload: AttendanceCorrectionCreate, db: Session = Depends(get_db)):
    attendance = _get_or_404(db, Attendance, payload.attendance_id)
    employee = _get_or_404(db, Employee, payload.employee_id)
    if attendance.employee_id != employee.id:
        raise HTTPException(status_code=422, detail="Attendance does not belong to the provided employee")
    correction = AttendanceCorrection(**payload.model_dump())
    db.add(correction)
    _commit(db)
    db.refresh(correction)
    return correction


@router.get("/leave-types", response_model=list[LeaveTypeRead])
def list_leave_types(db: Session = Depends(get_db)):
    return db.scalars(select(LeaveType).order_by(LeaveType.id)).all()


@router.post("/leave-types", response_model=LeaveTypeRead, status_code=status.HTTP_201_CREATED)
def create_leave_type(payload: LeaveTypeCreate, db: Session = Depends(get_db)):
    leave_type = LeaveType(**payload.model_dump())
    db.add(leave_type)
    _commit(db)
    db.refresh(leave_type)
    return leave_type


@router.get("/leave-requests", response_model=list[LeaveRequestRead])
def list_leave_requests(
    employee_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("hrms.leave.view")),
):
    can_view_all = _can_view_all_leave(db, actor)
    own_employee_id = None if can_view_all else _employee_id_for_user(db, actor)
    if not can_view_all and employee_id is not None and employee_id != own_employee_id:
        return []
    query = select(EmployeeLeave)
    if can_view_all and employee_id is not None:
        query = query.where(EmployeeLeave.employee_id == employee_id)
    elif not can_view_all:
        if own_employee_id is None:
            return []
        query = query.where(EmployeeLeave.employee_id == own_employee_id)
    if status is not None:
        query = query.where(EmployeeLeave.status == status)
    query = query.order_by(EmployeeLeave.start_date.desc(), EmployeeLeave.id.desc())
    return db.scalars(query).all()


@router.post("/leave-requests", response_model=LeaveRequestRead, status_code=status.HTTP_201_CREATED)
def create_leave_request(
    payload: LeaveRequestCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("hrms.leave.create")),
):
    employee = _get_or_404(db, Employee, payload.employee_id)
    if employee.user_id != actor.id:
        raise HTTPException(
            status_code=403,
            detail="Employees may submit leave requests only for themselves.",
        )
    leave_type = _get_or_404(db, LeaveType, payload.leave_type_id)
    if not leave_type.is_active:
        raise HTTPException(status_code=422, detail="Leave type is inactive")
    if payload.status.lower() != "pending" or payload.approved_by is not None:
        raise HTTPException(
            status_code=422,
            detail="Leave requests must be submitted with pending status and no approver.",
        )
    if payload.end_date < payload.start_date:
        raise HTTPException(status_code=422, detail="end_date must be on or after start_date")
    calendar_days = Decimal((payload.end_date - payload.start_date).days + 1)
    if payload.number_of_days not in {Decimal("0"), calendar_days}:
        raise HTTPException(
            status_code=422,
            detail="number_of_days must match the inclusive calendar date range; half-day leave is not configured.",
        )
    requested_days = calendar_days
    leave_request = EmployeeLeave(
        employee_id=employee.id,
        leave_type_id=leave_type.id,
        start_date=payload.start_date,
        end_date=payload.end_date,
        number_of_days=requested_days,
        reason=payload.reason,
        status="pending",
        approved_by=None,
        approval_remarks=None,
        rejection_reason=None,
    )
    try:
        _paid_leave_balances(db, leave_request)
        db.add(leave_request)
        db.flush()
        db.add(
            LeaveApprovalHistory(
                leave_request_id=leave_request.id,
                acted_by=actor.id,
                previous_status="none",
                new_status="pending",
                remarks="Leave request submitted.",
            )
        )
        db.commit()
        db.refresh(leave_request)
        return leave_request
    except SQLAlchemyError:
        db.rollback()
        raise
    except (HTTPException, AppException):
        db.rollback()
        raise


def _leave_days_by_year(start_date: date, end_date: date) -> dict[int, Decimal]:
    totals: dict[int, Decimal] = {}
    current = start_date
    while current <= end_date:
        totals[current.year] = totals.get(current.year, Decimal("0.00")) + Decimal("1.00")
        current += timedelta(days=1)
    return totals


def _paid_leave_balances(
    db: Session, leave_request: EmployeeLeave
) -> tuple[LeaveType, list[tuple[LeaveBalance, Decimal]]]:
    leave_type = _get_or_404(db, LeaveType, leave_request.leave_type_id)
    if not leave_type.is_paid:
        return leave_type, []

    balances: list[tuple[LeaveBalance, Decimal]] = []
    for year, requested_days in _leave_days_by_year(
        leave_request.start_date, leave_request.end_date
    ).items():
        balance = db.scalar(
            select(LeaveBalance)
            .where(
                LeaveBalance.employee_id == leave_request.employee_id,
                LeaveBalance.leave_type_id == leave_request.leave_type_id,
                LeaveBalance.year == year,
            )
            .with_for_update()
        )
        if balance is None:
            raise HTTPException(
                status_code=422,
                detail=f"No leave balance is configured for year {year}.",
            )
        if balance.available_days < requested_days:
            raise HTTPException(
                status_code=422,
                detail=f"Insufficient paid leave balance for year {year}.",
            )
        balances.append((balance, requested_days))
    return leave_type, balances


def _record_leave_decision(
    db: Session,
    leave_request: EmployeeLeave,
    actor: User,
    new_status: str,
    remarks: str | None,
) -> None:
    db.add(
        LeaveApprovalHistory(
            leave_request_id=leave_request.id,
            acted_by=actor.id,
            previous_status=leave_request.status,
            new_status=new_status,
            remarks=remarks,
        )
    )
    leave_request.status = new_status


@router.get(
    "/leave-requests/pending",
    response_model=list[LeaveRequestRead],
)
def list_pending_leave_requests(
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("hrms.leave.view")),
):
    query = select(EmployeeLeave).where(EmployeeLeave.status == "pending")
    if not _can_view_all_leave(db, actor):
        own_employee_id = _employee_id_for_user(db, actor)
        if own_employee_id is None:
            return []
        query = query.where(EmployeeLeave.employee_id == own_employee_id)
    return db.scalars(query.order_by(EmployeeLeave.created_at, EmployeeLeave.id)).all()


@router.get(
    "/leave-requests/history",
    response_model=list[LeaveApprovalHistoryRead],
)
def list_leave_approval_history(
    employee_id: int | None = Query(default=None, gt=0),
    leave_request_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("hrms.leave.view")),
):
    query = (
        select(LeaveApprovalHistory)
        .join(EmployeeLeave, EmployeeLeave.id == LeaveApprovalHistory.leave_request_id)
    )
    if employee_id is not None:
        query = query.where(EmployeeLeave.employee_id == employee_id)
    if leave_request_id is not None:
        query = query.where(LeaveApprovalHistory.leave_request_id == leave_request_id)
    if not _can_view_all_leave(db, actor):
        own_employee_id = _employee_id_for_user(db, actor)
        if own_employee_id is None:
            return []
        query = query.where(EmployeeLeave.employee_id == own_employee_id)
    return db.scalars(
        query.order_by(LeaveApprovalHistory.created_at.desc(), LeaveApprovalHistory.id.desc())
    ).all()


@router.get(
    "/leave-requests/{leave_request_id}",
    response_model=LeaveRequestRead,
)
def get_leave_request(
    leave_request_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("hrms.leave.view")),
):
    leave_request = _get_or_404(db, EmployeeLeave, leave_request_id)
    if (
        not _can_view_all_leave(db, actor)
        and _employee_id_for_user(db, actor) != leave_request.employee_id
    ):
        raise HTTPException(status_code=404, detail="EmployeeLeave not found")
    return leave_request


@router.post(
    "/leave-requests/{leave_request_id}/approve",
    response_model=LeaveRequestRead,
)
def approve_leave_request(
    leave_request_id: int,
    payload: LeaveRequestDecision,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("hrms.leave.approve")),
):
    try:
        leave_request = _get_leave_for_update(db, leave_request_id)
        if leave_request.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"Only pending leave requests can be approved (current status: {leave_request.status}).",
            )
        employee_user_id = db.scalar(
            select(Employee.user_id).where(Employee.id == leave_request.employee_id)
        )
        if employee_user_id == actor.id:
            raise HTTPException(
                status_code=403,
                detail="Employees cannot approve their own leave requests.",
            )
        overlap = db.scalar(
            select(EmployeeLeave.id)
            .where(
                EmployeeLeave.employee_id == leave_request.employee_id,
                EmployeeLeave.status == "approved",
                EmployeeLeave.start_date <= leave_request.end_date,
                EmployeeLeave.end_date >= leave_request.start_date,
                EmployeeLeave.id != leave_request.id,
            )
            .limit(1)
        )
        if overlap is not None:
            raise HTTPException(
                status_code=409,
                detail="The leave dates overlap another approved leave request.",
            )
        _, balances = _paid_leave_balances(db, leave_request)
        for balance, requested_days in balances:
            balance.available_days -= requested_days
            balance.used_days += requested_days
        leave_request.approved_by = actor.id
        leave_request.approval_remarks = payload.remarks
        leave_request.rejection_reason = None
        _record_leave_decision(db, leave_request, actor, "approved", payload.remarks)
        db.commit()
        db.refresh(leave_request)
        return leave_request
    except (HTTPException, AppException):
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise


@router.post(
    "/leave-requests/{leave_request_id}/reject",
    response_model=LeaveRequestRead,
)
def reject_leave_request(
    leave_request_id: int,
    payload: LeaveRequestDecision,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("hrms.leave.reject")),
):
    try:
        leave_request = _get_leave_for_update(db, leave_request_id)
        if leave_request.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"Only pending leave requests can be rejected (current status: {leave_request.status}).",
            )
        employee_user_id = db.scalar(
            select(Employee.user_id).where(Employee.id == leave_request.employee_id)
        )
        if employee_user_id == actor.id:
            raise HTTPException(
                status_code=403,
                detail="Employees cannot reject their own leave requests.",
            )
        leave_request.approved_by = None
        leave_request.rejection_reason = payload.remarks
        _record_leave_decision(db, leave_request, actor, "rejected", payload.remarks)
        db.commit()
        db.refresh(leave_request)
        return leave_request
    except (HTTPException, AppException):
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise


@router.post(
    "/leave-requests/{leave_request_id}/cancel",
    response_model=LeaveRequestRead,
)
def cancel_leave_request(
    leave_request_id: int,
    payload: LeaveRequestDecision,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    try:
        leave_request = _get_leave_for_update(db, leave_request_id)
        employee_user_id = db.scalar(
            select(Employee.user_id).where(Employee.id == leave_request.employee_id)
        )
        if employee_user_id != actor.id:
            permitted = db.scalar(
                select(Permission.id)
                .join(RolePermission, RolePermission.permission_id == Permission.id)
                .where(
                    RolePermission.role_id == actor.role_id,
                    Permission.code == "hrms.leave.cancel",
                )
                .limit(1)
            )
            if permitted is None:
                raise HTTPException(
                    status_code=403,
                    detail="You may cancel only your own leave request.",
                )
        if leave_request.status not in {"pending", "approved"}:
            raise HTTPException(
                status_code=409,
                detail=f"Leave request cannot be cancelled from status '{leave_request.status}'.",
            )
        if leave_request.status == "approved":
            leave_type = _get_or_404(db, LeaveType, leave_request.leave_type_id)
            if leave_type.is_paid:
                for year, requested_days in _leave_days_by_year(
                    leave_request.start_date, leave_request.end_date
                ).items():
                    balance = db.scalar(
                        select(LeaveBalance)
                        .where(
                            LeaveBalance.employee_id == leave_request.employee_id,
                            LeaveBalance.leave_type_id == leave_request.leave_type_id,
                            LeaveBalance.year == year,
                        )
                        .with_for_update()
                    )
                    if balance is None or balance.used_days < requested_days:
                        raise AppException(
                            "The leave balance cannot be safely reversed.",
                            status_code=409,
                            code="leave_balance_inconsistent",
                        )
                    balance.available_days += requested_days
                    balance.used_days -= requested_days
        _record_leave_decision(db, leave_request, actor, "cancelled", payload.remarks)
        db.commit()
        db.refresh(leave_request)
        return leave_request
    except (HTTPException, AppException):
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise


@router.get("/leave-balances", response_model=list[LeaveBalanceRead])
def list_leave_balances(
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("hrms.leave.view")),
):
    query = select(LeaveBalance)
    if not _can_view_all_leave(db, actor):
        own_employee_id = _employee_id_for_user(db, actor)
        if own_employee_id is None:
            return []
        query = query.where(LeaveBalance.employee_id == own_employee_id)
    return db.scalars(
        query.order_by(LeaveBalance.employee_id, LeaveBalance.leave_type_id)
    ).all()
