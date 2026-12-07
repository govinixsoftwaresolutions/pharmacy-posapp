from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import Base, get_db
from app.core.security import _create_token, hash_password
from app.main import app
from app.models import AuthSession, Permission, Role, RolePermission, User


@pytest.fixture
def auth_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, expire_on_commit=False)
    with test_session() as db:
        role = Role(name="auth-test-role")
        db.add(role)
        db.flush()
        user = User(
            role_id=role.id,
            username="auth-test-user",
            email="auth-test@example.com",
            full_name="Auth Test",
            password_hash=hash_password("auth-test-password"),
            is_active=True,
        )
        db.add(user)
        db.commit()

    def override_get_db():
        with test_session() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, test_session
    app.dependency_overrides.clear()
    engine.dispose()


def test_login_refresh_rotates_session_and_rejects_reuse(auth_client):
    client, test_session = auth_client
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "auth-test-user", "password": "auth-test-password"},
    )

    assert login.status_code == 200
    assert login.json()["expires_in"] == settings.access_token_expire_minutes * 60
    assert "httponly" in login.headers["set-cookie"].lower()
    assert "max-age=315360000" in login.headers["set-cookie"].lower()
    original_refresh = login.cookies["refresh_token"]
    assert client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    ).status_code == 200

    refreshed = client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200
    assert refreshed.json()["access_token"] != login.json()["access_token"]
    rotated_refresh = refreshed.cookies["refresh_token"]
    assert rotated_refresh != original_refresh

    replay = client.post(
        "/api/v1/auth/refresh",
        cookies={"refresh_token": original_refresh},
    )
    assert replay.status_code == 401

    with test_session() as db:
        sessions = db.scalars(select(AuthSession).order_by(AuthSession.id)).all()
    assert len(sessions) == 2
    assert sessions[0].revoked_at is not None
    assert sessions[0].last_used_at is not None
    assert sessions[1].revoked_at is None
    assert sessions[1].expires_at is None

    renewed = client.post(
        "/api/v1/auth/refresh",
        cookies={"refresh_token": rotated_refresh},
    )
    assert renewed.status_code == 200
    assert client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    ).status_code == 401


def test_logout_revokes_refresh_session(auth_client):
    client, test_session = auth_client
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "auth-test-user", "password": "auth-test-password"},
    )
    refresh_token = login.cookies["refresh_token"]

    logout = client.post("/api/v1/auth/logout")
    assert logout.status_code == 204
    assert client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    ).status_code == 401
    assert client.post(
        "/api/v1/auth/refresh",
        cookies={"refresh_token": refresh_token},
    ).status_code == 401

    with test_session() as db:
        session = db.scalar(select(AuthSession))
        assert session is not None
        assert session.revoked_at is not None


def test_expired_access_token_is_unauthorized(auth_client, monkeypatch):
    client, _ = auth_client
    monkeypatch.setattr(settings, "access_token_expire_minutes", -1)
    expired_login = client.post(
        "/api/v1/auth/login",
        json={"username": "auth-test-user", "password": "auth-test-password"},
    )

    assert expired_login.status_code == 200
    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {expired_login.json()['access_token']}"},
    )
    assert response.status_code == 401


def test_access_token_without_expiration_is_unauthorized(auth_client):
    client, test_session = auth_client
    with test_session() as db:
        user = db.scalar(select(User).where(User.username == "auth-test-user"))
        assert user is not None
        token = _create_token(user.id, "access", None)

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401


def test_expired_refresh_token_is_unauthorized(auth_client):
    client, test_session = auth_client
    with test_session() as db:
        user = db.scalar(select(User).where(User.username == "auth-test-user"))
        assert user is not None
        token = _create_token(
            user.id,
            "refresh",
            datetime.now(timezone.utc) - timedelta(seconds=1),
            "expired-refresh-token",
        )

    response = client.post(
        "/api/v1/auth/refresh",
        cookies={"refresh_token": token},
    )
    assert response.status_code == 401


def test_disabled_user_cannot_refresh_session(auth_client):
    client, test_session = auth_client
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "auth-test-user", "password": "auth-test-password"},
    )
    with test_session() as db:
        user = db.scalar(select(User).where(User.username == "auth-test-user"))
        assert user is not None
        user.is_active = False
        db.commit()

    response = client.post(
        "/api/v1/auth/refresh",
        cookies={"refresh_token": login.cookies["refresh_token"]},
    )
    assert response.status_code == 401
    assert "max-age=0" in response.headers["set-cookie"].lower()


def test_admin_can_list_and_revoke_an_individual_session(auth_client):
    client, test_session = auth_client
    user_login = client.post(
        "/api/v1/auth/login",
        json={"username": "auth-test-user", "password": "auth-test-password"},
    )
    user_headers = {
        "Authorization": f"Bearer {user_login.json()['access_token']}"
    }
    user_id = client.get("/api/v1/auth/me", headers=user_headers).json()["id"]

    with test_session() as db:
        admin_role = Role(name="auth-test-admin-role")
        db.add(admin_role)
        db.flush()
        manage_permission = Permission(
            code="system.identity.manage",
            description="Manage user sessions.",
        )
        view_permission = Permission(
            code="system.identity.view",
            description="View user sessions.",
        )
        db.add_all([manage_permission, view_permission])
        db.flush()
        db.add_all(
            [
                RolePermission(
                    role_id=admin_role.id,
                    permission_id=manage_permission.id,
                ),
                RolePermission(
                    role_id=admin_role.id,
                    permission_id=view_permission.id,
                ),
            ]
        )
        admin = User(
            role_id=admin_role.id,
            username="auth-test-admin",
            email="auth-test-admin@example.com",
            full_name="Auth Test Admin",
            password_hash=hash_password("auth-test-admin-password"),
            is_active=True,
        )
        db.add(admin)
        db.commit()

    denied = client.get(
        f"/api/v1/auth/users/{user_id}/sessions",
        headers=user_headers,
    )
    assert denied.status_code == 403

    admin_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": "auth-test-admin",
            "password": "auth-test-admin-password",
        },
    )
    admin_headers = {
        "Authorization": f"Bearer {admin_login.json()['access_token']}"
    }
    sessions = client.get(
        f"/api/v1/auth/users/{user_id}/sessions",
        headers=admin_headers,
    )
    assert sessions.status_code == 200
    assert len(sessions.json()) == 1
    session_id = sessions.json()[0]["id"]

    revoked = client.delete(
        f"/api/v1/auth/users/{user_id}/sessions/{session_id}",
        headers=admin_headers,
    )
    assert revoked.status_code == 204
    assert client.get("/api/v1/auth/me", headers=user_headers).status_code == 401
    assert client.post(
        "/api/v1/auth/refresh",
        cookies={"refresh_token": user_login.cookies["refresh_token"]},
    ).status_code == 401
