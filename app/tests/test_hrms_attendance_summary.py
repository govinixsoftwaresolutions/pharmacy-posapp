from calendar import monthrange
from datetime import date, datetime, time
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.models import (
    Attendance,
    AttendanceCorrection,
    Department,
    Designation,
    Employee,
    EmployeeLeave,
    EmployeeShift,
    LeaveType,
    Shift,
)


@pytest.fixture
def attendance_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db():
        with test_session() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, test_session
    app.dependency_overrides.clear()
    engine.dispose()


def create_employee(
    db,
    code: str,
    *,
    department: str | None = None,
    designation: str | None = None,
    joining_date: date | None = None,
    resignation_date: date | None = None,
) -> Employee:
    employee = Employee(
        employee_code=code,
        employee_name=f"Name {code}",
        department=department,
        designation=designation,
        joining_date=joining_date,
        resignation_date=resignation_date,
    )
    db.add(employee)
    db.flush()
    return employee


def create_shift(
    db,
    code: str = "DAY",
    *,
    start: time = time(9),
    end: time = time(17),
    break_minutes: int = 60,
    weekly_off_days: str | None = "Sunday",
    overnight: bool = False,
) -> Shift:
    shift = Shift(
        shift_code=code,
        shift_name=code,
        start_time=start,
        end_time=end,
        break_duration_minutes=break_minutes,
        grace_period_minutes=10,
        weekly_off_days=weekly_off_days,
        is_overnight=overnight,
        is_active=True,
    )
    db.add(shift)
    db.flush()
    return shift


def assign_shift(
    db,
    employee: Employee,
    shift: Shift,
    *,
    start: date | None = None,
    end: date | None = None,
) -> None:
    db.add(
        EmployeeShift(
            employee_id=employee.id,
            shift_id=shift.id,
            effective_from=start,
            effective_to=end,
        )
    )


def create_leave(
    db,
    employee: Employee,
    leave_type: LeaveType,
    start: date,
    end: date,
    *,
    days: Decimal = Decimal("1.00"),
    status: str = "approved",
) -> EmployeeLeave:
    leave = EmployeeLeave(
        employee_id=employee.id,
        leave_type_id=leave_type.id,
        start_date=start,
        end_date=end,
        number_of_days=days,
        status=status,
    )
    db.add(leave)
    return leave


def test_monthly_summary_calculates_attendance_leave_corrections_and_schedule(
    attendance_client,
):
    client, test_session = attendance_client
    with test_session() as db:
        department = Department(name="Pharmacy")
        designation = Designation(name="Pharmacist")
        db.add_all([department, designation])
        employee = create_employee(
            db, "EMP-SUMMARY", department="Pharmacy", designation="Pharmacist"
        )
        shift = create_shift(db)
        assign_shift(db, employee, shift, start=date(2024, 2, 1))
        paid = LeaveType(name="Paid", is_paid=True, max_days_per_year=20)
        unpaid = LeaveType(name="Unpaid", is_paid=False, max_days_per_year=20)
        db.add_all([paid, unpaid])
        db.flush()
        db.add_all(
            [
                Attendance(
                    employee_id=employee.id,
                    attendance_date=date(2024, 2, 5),
                    shift_id=shift.id,
                    check_in_time=datetime(2024, 2, 5, 9, 20),
                    check_out_time=datetime(2024, 2, 5, 16),
                    total_work_minutes=360,
                    attendance_status="Present",
                ),
                Attendance(
                    employee_id=employee.id,
                    attendance_date=date(2024, 2, 10),
                    shift_id=shift.id,
                    attendance_status="Half Day",
                ),
                Attendance(
                    employee_id=employee.id,
                    attendance_date=date(2024, 2, 14),
                    shift_id=shift.id,
                    attendance_status="Half Day",
                ),
                Attendance(
                    employee_id=employee.id,
                    attendance_date=date(2024, 2, 12),
                    shift_id=shift.id,
                    attendance_status="Holiday",
                ),
                Attendance(
                    employee_id=employee.id,
                    attendance_date=date(2024, 2, 13),
                    shift_id=shift.id,
                    attendance_status="Absent",
                ),
            ]
        )
        db.flush()
        corrected = db.query(Attendance).filter_by(
            employee_id=employee.id, attendance_date=date(2024, 2, 13)
        ).one()
        db.add(
            AttendanceCorrection(
                attendance_id=corrected.id,
                employee_id=employee.id,
                original_status="Absent",
                corrected_status="Present",
                status="approved",
            )
        )
        create_leave(db, employee, paid, date(2024, 2, 6), date(2024, 2, 6))
        create_leave(db, employee, unpaid, date(2024, 2, 7), date(2024, 2, 7))
        create_leave(
            db,
            employee,
            paid,
            date(2024, 2, 14),
            date(2024, 2, 14),
            days=Decimal("0.50"),
        )
        create_leave(
            db, employee, paid, date(2024, 2, 8), date(2024, 2, 8), status="pending"
        )
        create_leave(
            db, employee, unpaid, date(2024, 2, 9), date(2024, 2, 9), status="rejected"
        )
        employee_id = employee.id
        department_id = department.id
        designation_id = designation.id
        db.commit()

    response = client.get(
        "/api/v1/hrms/attendance/monthly-summary",
        params={"month": 2, "year": 2024},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["pagination"]["total_records"] == 1
    summary = body["employees"][0]
    assert summary["total_calendar_days"] == 29
    assert summary["working_days"] == 24
    assert Decimal(summary["present_days"]) == Decimal("3.00")
    assert Decimal(summary["absent_days"]) == Decimal("18.50")
    assert Decimal(summary["paid_leave_days"]) == Decimal("1.50")
    assert Decimal(summary["unpaid_leave_days"]) == Decimal("1.00")
    assert Decimal(summary["half_days"]) == Decimal("2.00")
    assert summary["holidays"] == 1
    assert summary["weekly_offs"] == 4
    assert summary["late_days"] == 1
    assert summary["early_departure_days"] == 1
    assert Decimal(summary["total_working_hours"]) == Decimal("6.00")
    assert summary["missing_check_in_days"] == 3
    assert summary["missing_check_out_days"] == 3

    filtered = client.get(
        "/api/v1/hrms/attendance/monthly-summary",
        params={
            "month": 2,
            "year": 2024,
            "department_id": department_id,
            "designation_id": designation_id,
            "attendance_status": "Present",
        },
    )
    assert filtered.status_code == 200
    assert filtered.json()["pagination"]["total_records"] == 1

    detail = client.get(
        f"/api/v1/hrms/attendance/monthly-summary/{employee_id}",
        params={"month": 2, "year": 2024},
    )
    assert detail.status_code == 200
    assert Decimal(detail.json()["employee"]["present_days"]) == Decimal("3.00")

    exported = client.get(
        "/api/v1/hrms/attendance/monthly-summary/export",
        params={"month": 2, "year": 2024},
    )
    assert exported.status_code == 200
    assert "text/csv" in exported.headers["content-type"]
    assert "EMP-SUMMARY" in exported.text


def test_summary_handles_no_attendance_join_date_and_pagination(attendance_client):
    client, test_session = attendance_client
    with test_session() as db:
        department = Department(name="Operations")
        db.add(department)
        first = create_employee(
            db,
            "EMP-JOINED",
            department="Operations",
            joining_date=date(2024, 2, 15),
            resignation_date=date(2024, 2, 29),
        )
        second = create_employee(db, "EMP-NO-RECORD", department="Operations")
        unscheduled = create_employee(
            db, "EMP-UNSCHEDULED", department="Operations"
        )
        shift = create_shift(db, "OPS")
        assign_shift(db, first, shift, start=date(2024, 2, 1))
        assign_shift(db, second, shift, start=date(2024, 2, 1))
        department_id = department.id
        db.commit()
        unscheduled_id = unscheduled.id

    response = client.get(
        "/api/v1/hrms/attendance/monthly-summary",
        params={
            "month": 2,
            "year": 2024,
            "department_id": department_id,
            "page": 1,
            "page_size": 1,
        },
    )
    assert response.status_code == 200
    assert response.json()["pagination"]["total_records"] == 3
    assert len(response.json()["employees"]) == 1
    assert response.json()["employees"][0]["employee_id"] == first.id
    assert response.json()["employees"][0]["total_calendar_days"] == 15
    assert response.json()["employees"][0]["working_days"] == 13
    assert Decimal(response.json()["employees"][0]["absent_days"]) == Decimal("13.00")

    second_page = client.get(
        "/api/v1/hrms/attendance/monthly-summary",
        params={
            "month": 2,
            "year": 2024,
            "department_id": department_id,
            "page": 2,
            "page_size": 1,
        },
    )
    assert second_page.status_code == 200
    assert second_page.json()["employees"][0]["employee_id"] == second.id
    assert Decimal(second_page.json()["employees"][0]["present_days"]) == Decimal("0.00")

    third_page = client.get(
        "/api/v1/hrms/attendance/monthly-summary",
        params={
            "month": 2,
            "year": 2024,
            "department_id": department_id,
            "page": 3,
            "page_size": 1,
        },
    )
    assert third_page.status_code == 200
    assert third_page.json()["employees"][0]["employee_id"] == unscheduled_id
    assert third_page.json()["employees"][0]["working_days"] == 0
    assert third_page.json()["employees"][0]["absent_days"] == "0.00"

    unscheduled_response = client.get(
        "/api/v1/hrms/attendance/monthly-summary",
        params={"month": 2, "year": 2024, "employee_id": unscheduled_id},
    )
    assert unscheduled_response.status_code == 200


def test_overnight_shift_and_future_dates_are_handled(attendance_client):
    client, test_session = attendance_client
    with test_session() as db:
        employee = create_employee(db, "EMP-NIGHT")
        night_shift = create_shift(
            db,
            "NIGHT",
            start=time(22),
            end=time(6),
            break_minutes=30,
            weekly_off_days="Saturday",
            overnight=True,
        )
        assign_shift(db, employee, night_shift, start=date(2024, 2, 1))
        db.add(
            Attendance(
                employee_id=employee.id,
                attendance_date=date(2024, 2, 2),
                shift_id=night_shift.id,
                check_in_time=datetime(2024, 2, 2, 22),
                check_out_time=datetime(2024, 2, 3, 5, 30),
                break_minutes=30,
                attendance_status="Present",
            )
        )
        employee_id = employee.id
        current_employee = create_employee(db, "EMP-FUTURE")
        current_shift = create_shift(
            db, "CURRENT", weekly_off_days=None, break_minutes=0
        )
        assign_shift(
            db,
            current_employee,
            current_shift,
            start=date.today().replace(day=1),
        )
        current_employee_id = current_employee.id
        db.commit()

    overnight = client.get(
        f"/api/v1/hrms/attendance/monthly-summary/{employee_id}",
        params={"month": 2, "year": 2024},
    )
    assert overnight.status_code == 200
    assert overnight.json()["employee"]["early_departure_days"] == 1
    assert Decimal(overnight.json()["employee"]["total_working_hours"]) == Decimal("7.00")
    assert overnight.json()["employee"]["weekly_offs"] == 4

    today = date.today()
    future = client.get(
        f"/api/v1/hrms/attendance/monthly-summary/{current_employee_id}",
        params={"month": today.month, "year": today.year},
    )
    assert future.status_code == 200
    assert Decimal(future.json()["employee"]["absent_days"]) == Decimal(today.day)
    assert future.json()["employee"]["total_calendar_days"] == monthrange(
        today.year, today.month
    )[1]


def test_month_validation_and_live_checkin_checkout_updates(attendance_client):
    client, test_session = attendance_client
    assert client.get(
        "/api/v1/hrms/attendance/monthly-summary", params={"month": 13, "year": 2024}
    ).status_code == 422
    assert client.get(
        "/api/v1/hrms/attendance/monthly-summary", params={"month": 1, "year": 1899}
    ).status_code == 422

    with test_session() as db:
        employee = create_employee(db, "EMP-LIVE")
        shift = create_shift(db, "LIVE", weekly_off_days=None)
        assign_shift(db, employee, shift, start=date.today().replace(day=1))
        employee_id = employee.id
        shift_id = shift.id
        db.commit()

    now = datetime.now().replace(microsecond=0)
    checked_in = client.post(
        "/api/v1/hrms/attendance/check-in",
        json={
            "employee_id": employee_id,
            "attendance_date": date.today().isoformat(),
            "shift_id": shift_id,
            "check_in_time": now.isoformat(),
            "attendance_status": "Present",
        },
    )
    assert checked_in.status_code == 201, checked_in.text
    route = f"/api/v1/hrms/attendance/monthly-summary/{employee_id}"
    before_checkout = client.get(
        route, params={"month": date.today().month, "year": date.today().year}
    )
    assert before_checkout.status_code == 200
    assert Decimal(before_checkout.json()["employee"]["present_days"]) == Decimal("1.00")
    assert before_checkout.json()["employee"]["missing_check_out_days"] == 1

    checked_out = client.post(
        "/api/v1/hrms/attendance/check-out",
        json={
            "employee_id": employee_id,
            "attendance_date": date.today().isoformat(),
            "check_out_time": (now.replace(hour=(now.hour + 1) % 24)).isoformat(),
            "total_work_minutes": 60,
        },
    )
    assert checked_out.status_code == 200, checked_out.text
    after_checkout = client.get(
        route, params={"month": date.today().month, "year": date.today().year}
    )
    assert after_checkout.status_code == 200
    assert Decimal(after_checkout.json()["employee"]["total_working_hours"]) == Decimal("1.00")
    assert after_checkout.json()["employee"]["missing_check_out_days"] == 0


def test_invalid_attendance_status_is_rejected_as_validation_error(attendance_client):
    client, _ = attendance_client
    response = client.get(
        "/api/v1/hrms/attendance/monthly-summary",
        params={"attendance_status": "Not a status"},
    )
    assert response.status_code == 422
    write_response = client.post(
        "/api/v1/hrms/attendance/check-in",
        json={"employee_id": 1, "attendance_status": "Not a status"},
    )
    assert write_response.status_code == 422
