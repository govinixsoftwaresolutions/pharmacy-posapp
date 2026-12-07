from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine

from app.core.database import Base, get_db
from app.core.security import hash_password
from app.main import app
from app.models import LeaveBalance, Permission, Role, RolePermission, User


@pytest.fixture
def hrms_client():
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


def create_user(client: TestClient, test_session, *, username: str, permissions: list[str]):
    with test_session() as db:
        role = Role(name=f"{username}-role")
        db.add(role)
        db.flush()
        user = User(
            role_id=role.id,
            username=username,
            email=f"{username}@example.com",
            full_name=username.title(),
            password_hash=hash_password("test-password-long-enough"),
            is_active=True,
        )
        db.add(user)
        db.flush()
        for code in permissions:
            permission = db.scalar(select(Permission).where(Permission.code == code))
            if permission is None:
                permission = Permission(code=code, description=code)
                db.add(permission)
                db.flush()
            db.add(RolePermission(role_id=role.id, permission_id=permission.id))
        db.commit()
        return {"id": user.id, "role_id": role.id, "username": username}


def login(client: TestClient, *, username: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "test-password-long-enough"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def create_employee(client: TestClient, *, username: str, user_id: int) -> int:
    response = client.post(
        "/api/v1/hrms/employees",
        json={
            "employee_code": f"EMP-{username}",
            "employee_name": username.title(),
            "user_id": user_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def create_paid_leave(
    client: TestClient,
    test_session,
    *,
    employee_id: int,
    name: str = "Annual",
) -> int:
    leave_type_response = client.post(
        "/api/v1/hrms/leave-types",
        json={"name": name, "is_paid": True, "max_days_per_year": 20},
    )
    assert leave_type_response.status_code == 201, leave_type_response.text
    leave_type_id = leave_type_response.json()["id"]
    with test_session() as db:
        db.add(
            LeaveBalance(
                employee_id=employee_id,
                leave_type_id=leave_type_id,
                year=date.today().year,
                available_days=Decimal("10.00"),
                used_days=Decimal("0.00"),
            )
        )
        db.commit()
    return leave_type_id


def test_login_and_me_return_authenticated_identity_without_sensitive_data(hrms_client):
    client, test_session = hrms_client
    user = create_user(
        client,
        test_session,
        username="login-user",
        permissions=["hrms.leave.view"],
    )
    headers = login(client, username="login-user")

    response = client.get("/api/v1/auth/me", headers=headers)
    assert response.status_code == 200
    assert response.json()["id"] == user["id"]
    assert response.json()["permissions"] == ["hrms.leave.view"]
    assert "password_hash" not in response.text

    assert client.post(
        "/api/v1/auth/login",
        json={"username": "login-user", "password": "wrong-password"},
    ).status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer malformed"}
    ).status_code == 401


def test_leave_approval_rejection_and_cancellation_balance_audit(hrms_client):
    client, test_session = hrms_client
    employee_user = create_user(
        client,
        test_session,
        username="leave-employee",
        permissions=["hrms.leave.view", "hrms.leave.create"],
    )
    manager_user = create_user(
        client,
        test_session,
        username="leave-manager",
        permissions=[
            "hrms.leave.view",
            "hrms.leave.view_all",
            "hrms.leave.approve",
            "hrms.leave.reject",
        ],
    )
    employee_id = create_employee(
        client, username="leave-employee", user_id=employee_user["id"]
    )
    leave_type_id = create_paid_leave(client, test_session, employee_id=employee_id)
    employee_headers = login(client, username="leave-employee")
    manager_headers = login(client, username="leave-manager")
    year = date.today().year

    created = client.post(
        "/api/v1/hrms/leave-requests",
        headers=employee_headers,
        json={
            "employee_id": employee_id,
            "leave_type_id": leave_type_id,
            "start_date": f"{year}-06-01",
            "end_date": f"{year}-06-02",
            "reason": "Personal leave",
        },
    )
    assert created.status_code == 201, created.text
    leave_id = created.json()["id"]
    assert created.json()["status"] == "pending"

    approved = client.post(
        f"/api/v1/hrms/leave-requests/{leave_id}/approve",
        headers=manager_headers,
        json={"remarks": "Approved"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["approved_by"] == manager_user["id"]
    assert approved.json()["approval_remarks"] == "Approved"

    with test_session() as db:
        balance = db.scalar(
            select(LeaveBalance).where(
                LeaveBalance.employee_id == employee_id,
                LeaveBalance.leave_type_id == leave_type_id,
                LeaveBalance.year == year,
            )
        )
        assert balance.available_days == Decimal("8.00")
        assert balance.used_days == Decimal("2.00")

    assert (
        client.post(
            f"/api/v1/hrms/leave-requests/{leave_id}/approve",
            headers=manager_headers,
            json={},
        ).status_code
        == 409
    )

    history = client.get(
        "/api/v1/hrms/leave-requests/history",
        headers=manager_headers,
        params={"leave_request_id": leave_id},
    )
    assert history.status_code == 200
    assert [row["new_status"] for row in history.json()] == ["approved", "pending"]

    cancelled = client.post(
        f"/api/v1/hrms/leave-requests/{leave_id}/cancel",
        headers=employee_headers,
        json={"remarks": "Plans changed"},
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    history_after_cancel = client.get(
        "/api/v1/hrms/leave-requests/history",
        headers=manager_headers,
        params={"leave_request_id": leave_id},
    )
    assert [row["new_status"] for row in history_after_cancel.json()] == [
        "cancelled",
        "approved",
        "pending",
    ]
    with test_session() as db:
        balance = db.scalar(
            select(LeaveBalance).where(
                LeaveBalance.employee_id == employee_id,
                LeaveBalance.leave_type_id == leave_type_id,
                LeaveBalance.year == year,
            )
        )
        assert balance.available_days == Decimal("10.00")
        assert balance.used_days == Decimal("0.00")


def test_leave_rejection_and_self_approval_are_blocked(hrms_client):
    client, test_session = hrms_client
    user = create_user(
        client,
        test_session,
        username="self-reviewer",
        permissions=[
            "hrms.leave.view",
            "hrms.leave.create",
            "hrms.leave.approve",
            "hrms.leave.reject",
        ],
    )
    employee_id = create_employee(client, username="self-reviewer", user_id=user["id"])
    create_user(
        client,
        test_session,
        username="leave-rejector",
        permissions=["hrms.leave.view", "hrms.leave.reject"],
    )
    leave_type_id = create_paid_leave(client, test_session, employee_id=employee_id)
    headers = login(client, username="self-reviewer")
    manager_headers = login(client, username="leave-rejector")
    year = date.today().year

    created = client.post(
        "/api/v1/hrms/leave-requests",
        headers=headers,
        json={
            "employee_id": employee_id,
            "leave_type_id": leave_type_id,
            "start_date": f"{year}-07-01",
            "end_date": f"{year}-07-01",
        },
    )
    assert created.status_code == 201, created.text
    leave_id = created.json()["id"]
    assert client.post(
        f"/api/v1/hrms/leave-requests/{leave_id}/approve",
        headers=headers,
        json={},
    ).status_code == 403

    rejected = client.post(
        f"/api/v1/hrms/leave-requests/{leave_id}/reject",
        headers=manager_headers,
        json={"remarks": "Insufficient coverage"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["rejection_reason"] == "Insufficient coverage"

    pending = client.get("/api/v1/hrms/leave-requests/pending", headers=manager_headers)
    assert pending.status_code == 200
    assert all(request["status"] == "pending" for request in pending.json())


def test_leave_access_requires_permission(hrms_client):
    client, test_session = hrms_client
    create_user(client, test_session, username="no-leave-permission", permissions=[])
    headers = login(client, username="no-leave-permission")
    assert client.get("/api/v1/hrms/leave-requests", headers=headers).status_code == 403
    assert client.get("/api/v1/hrms/leave-requests").status_code == 401
    assert client.get("/api/v1/roles").status_code == 401


def test_leave_view_permission_is_scoped_to_own_employee(hrms_client):
    client, test_session = hrms_client
    viewer = create_user(
        client,
        test_session,
        username="leave-viewer",
        permissions=["hrms.leave.view"],
    )
    requester = create_user(
        client,
        test_session,
        username="leave-requester",
        permissions=["hrms.leave.view", "hrms.leave.create"],
    )
    viewer_employee_id = create_employee(
        client, username="leave-viewer", user_id=viewer["id"]
    )
    requester_employee_id = create_employee(
        client, username="leave-requester", user_id=requester["id"]
    )
    viewer_leave_type_id = create_paid_leave(
        client, test_session, employee_id=viewer_employee_id
    )
    requester_leave_type_id = create_paid_leave(
        client,
        test_session,
        employee_id=requester_employee_id,
        name="Annual for requester",
    )
    requester_headers = login(client, username="leave-requester")
    viewer_headers = login(client, username="leave-viewer")
    year = date.today().year

    created = client.post(
        "/api/v1/hrms/leave-requests",
        headers=requester_headers,
        json={
            "employee_id": requester_employee_id,
            "leave_type_id": requester_leave_type_id,
            "start_date": f"{year}-08-01",
            "end_date": f"{year}-08-01",
        },
    )
    assert created.status_code == 201, created.text
    leave_id = created.json()["id"]

    listed = client.get("/api/v1/hrms/leave-requests", headers=viewer_headers)
    assert listed.status_code == 200
    assert listed.json() == []
    assert client.get(
        "/api/v1/hrms/leave-requests",
        headers=viewer_headers,
        params={"employee_id": requester_employee_id},
    ).json() == []
    assert client.get(
        f"/api/v1/hrms/leave-requests/{leave_id}", headers=viewer_headers
    ).status_code == 404
    assert client.get(
        "/api/v1/hrms/leave-requests/history",
        headers=viewer_headers,
        params={"leave_request_id": leave_id},
    ).json() == []

    balances = client.get("/api/v1/hrms/leave-balances", headers=viewer_headers)
    assert balances.status_code == 200
    assert {row["employee_id"] for row in balances.json()} == {viewer_employee_id}
