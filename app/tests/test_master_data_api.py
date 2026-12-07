import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models import Permission, Role, RolePermission, User


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, expire_on_commit=False)
    with test_session() as db:
        admin_role = Role(name="test-admin")
        registration_role = Role(
            name="public-registration",
            description="Restricted role assigned to public account registrations.",
        )
        db.add(admin_role)
        db.add(registration_role)
        db.flush()
        admin_user = User(
            role_id=admin_role.id,
            username="test-admin",
            email="test-admin@example.com",
            full_name="Test Admin",
            password_hash=hash_password("test-admin-password"),
            is_active=True,
        )
        db.add(admin_user)
        for code in ("system.identity.view", "system.identity.manage"):
            permission = Permission(code=code, description=code)
            db.add(permission)
            db.flush()
            db.add(RolePermission(role_id=admin_role.id, permission_id=permission.id))
        db.commit()

    def override_get_db():
        with test_session() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    headers = {"Authorization": f"Bearer {create_access_token(admin_user.id)}"}
    with TestClient(app, headers=headers) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture
def anonymous_client(client):
    with TestClient(app) as test_client:
        yield test_client


def test_swagger_lists_core_crud_routes(client):
    schema = client.get("/api/v1/openapi.json").json()
    for path in (
        "/api/v1/categories",
        "/api/v1/products",
        "/api/v1/batches",
        "/api/v1/suppliers",
        "/api/v1/customers",
        "/api/v1/roles",
        "/api/v1/users",
    ):
        assert path in schema["paths"]
        assert {"get", "post"} <= schema["paths"][path].keys()
        assert {"get", "patch", "delete"} <= schema["paths"][f"{path}/{{record_id}}"].keys()


def test_admin_user_creation_assigns_multiple_existing_roles(client, anonymous_client):
    identity = client.get("/api/v1/auth/me")
    assert identity.status_code == 200
    assert identity.json()["role"] == "test-admin"
    assert identity.json()["permissions"] == [
        "system.identity.manage",
        "system.identity.view",
    ]

    schema = client.get("/api/v1/openapi.json").json()
    operation = schema["paths"]["/api/v1/users"]["post"]
    assert operation["security"] == [{"HTTPBearer": []}]
    assert schema["paths"]["/api/v1/roles"]["post"]["security"] == [
        {"HTTPBearer": []}
    ]
    assert schema["paths"]["/api/v1/users/admin"]["post"]["security"] == [
        {"HTTPBearer": []}
    ]
    admin_operation = schema["paths"]["/api/v1/users/admin"]["post"]
    assert admin_operation["security"] == [{"HTTPBearer": []}]
    assert operation["requestBody"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/UserCreate"
    )
    create_fields = schema["components"]["schemas"]["UserCreate"]["properties"]
    assert set(create_fields) == {"role_id", "username", "email", "full_name", "password", "is_active"}
    assert create_fields["password"]["minLength"] == 8
    assert schema["paths"]["/api/v1/users"]["get"]["security"] == [{"HTTPBearer": []}]
    assert "security" not in schema["paths"]["/api/v1/auth/login"]["post"]
    registration_operation = schema["paths"]["/api/v1/users/register"]["post"]
    assert "security" not in registration_operation
    registration_fields = schema["components"]["schemas"]["UserRegistrationCreate"]["properties"]
    assert "role_id" in registration_fields

    roles = client.get("/api/v1/roles").json()
    assert len(roles) >= 2
    assert client.get("/api/v1/users").status_code == 200
    created_role = client.post("/api/v1/roles", json={"name": "identity-rbac-test"})
    assert created_role.status_code == 201, created_role.text
    for index, role in enumerate(roles[:2]):
        payload = {
            "role_id": role["id"],
            "username": f"admin-created-{index}",
            "email": f"admin-created-{index}@example.com",
            "full_name": f"Admin Created {index}",
            "password": "a-long-test-password",
            "is_active": index == 0,
        }
        path = "/api/v1/users" if index == 0 else "/api/v1/users/admin"
        response = client.post(path, json=payload)
        assert response.status_code == 201, response.text
        assert response.json()["role_id"] == role["id"]
        assert response.json()["is_active"] is payload["is_active"]
        assert "password_hash" not in response.json()

    unauthenticated_admin_create = anonymous_client.post(
        "/api/v1/users",
        json={
            "role_id": roles[0]["id"],
            "username": "anonymous-admin-create",
            "email": "anonymous-admin-create@example.com",
            "full_name": "Anonymous Admin Create",
            "password": "a-long-test-password",
        },
    )
    assert unauthenticated_admin_create.status_code == 401
    assert anonymous_client.get("/api/v1/users").status_code == 401
    invalid_token = anonymous_client.get(
        "/api/v1/users",
        headers={"Authorization": "Bearer invalid"},
    )
    assert invalid_token.status_code == 401

    unauthenticated_other_protected_api = anonymous_client.get(
        "/api/v1/roles"
    )
    assert unauthenticated_other_protected_api.status_code == 401


def test_public_registration_is_separate_and_restricted(client, anonymous_client):
    registration_role_id = next(
        role["id"]
        for role in client.get("/api/v1/roles").json()
        if role["name"] == "public-registration"
    )
    registration_payload = {
        "role_id": registration_role_id,
        "username": "anonymous-user",
        "email": "anonymous@example.com",
        "full_name": "Anonymous User",
        "password": "a-long-test-password",
    }
    response = anonymous_client.post(
        "/api/v1/users/register", json=registration_payload
    )
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["is_active"] is True
    assert "password_hash" not in created

    login = anonymous_client.post(
        "/api/v1/auth/login",
        json={
            "username": registration_payload["username"],
            "password": registration_payload["password"],
        },
    )
    assert login.status_code == 200
    registration_headers = {
        "Authorization": f"Bearer {login.json()['access_token']}",
    }
    identity = anonymous_client.get(
        "/api/v1/auth/me",
        headers=registration_headers,
    )
    assert identity.status_code == 200
    assert identity.json()["role"] == "public-registration"
    assert identity.json()["permissions"] == []
    assert anonymous_client.get(
        "/api/v1/users", headers=registration_headers
    ).status_code == 403
    assert anonymous_client.get(
        "/api/v1/roles", headers=registration_headers
    ).status_code == 403
    assert anonymous_client.post(
        "/api/v1/roles",
        headers=registration_headers,
        json={"name": "unauthorized-role"},
    ).status_code == 403
    assert anonymous_client.post(
        "/api/v1/users/admin",
        headers=registration_headers,
        json={
            "role_id": registration_role_id,
            "username": "unauthorized-admin-create",
            "email": "unauthorized-admin-create@example.com",
            "full_name": "Unauthorized Admin Create",
            "password": "a-long-test-password",
        },
    ).status_code == 403
    assert anonymous_client.post(
        "/api/v1/users",
        headers=registration_headers,
        json={
            **registration_payload,
            "username": "unauthorized-user-create",
            "email": "unauthorized-user-create@example.com",
        },
    ).status_code == 403

    rejected_role = anonymous_client.post(
        "/api/v1/users/register",
        json={
            **registration_payload,
            "username": "registration-role-override",
            "role_id": next(
                role["id"]
                for role in client.get("/api/v1/roles").json()
                if role["name"] != "public-registration"
            ),
        },
    )
    assert rejected_role.status_code == 403
    assert rejected_role.json()["detail"] == (
        "Public registration can only use the restricted registration role."
    )


def test_user_creation_rejects_missing_inactive_and_unapproved_roles(
    client, anonymous_client
):
    registration_role = next(
        role
        for role in client.get("/api/v1/roles").json()
        if role["name"] == "public-registration"
    )
    payload = {
        "role_id": 999999,
        "username": "invalid-role",
        "email": "invalid-role@example.com",
        "full_name": "Invalid Role",
        "password": "password8",
    }
    missing = client.post("/api/v1/users/admin", json=payload)
    assert missing.status_code == 422
    assert missing.json()["detail"] == "Selected role does not exist."

    deactivated = client.patch(
        f"/api/v1/roles/{registration_role['id']}", json={"is_active": False}
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    inactive = client.post(
        "/api/v1/users/admin", json={**payload, "role_id": registration_role["id"]}
    )
    assert inactive.status_code == 422
    assert inactive.json()["detail"] == "Selected role is inactive."
    public_inactive = anonymous_client.post(
        "/api/v1/users/register",
        json={
            "role_id": registration_role["id"],
            "username": "inactive-public-role",
            "email": "inactive-public-role@example.com",
            "full_name": "Inactive Public Role",
            "password": "a-long-test-password",
        },
    )
    assert public_inactive.status_code == 422
    assert public_inactive.json()["detail"] == "Selected role is inactive."


def test_admin_user_creation_persists_requested_user_active_state(client):
    registration_role_id = next(
        role["id"]
        for role in client.get("/api/v1/roles").json()
        if role["name"] == "public-registration"
    )
    response = client.post(
        "/api/v1/users",
        json={
            "role_id": registration_role_id,
            "username": "inactive-registration",
            "email": "inactive-registration@example.com",
            "full_name": "Inactive Registration",
            "password": "password8",
            "is_active": False,
        },
    )
    assert response.status_code == 201
    assert response.json()["is_active"] is False
    assert client.get(f"/api/v1/users/{response.json()['id']}").json()["is_active"] is False


def test_user_creation_rejects_password_shorter_than_eight_characters(client):
    registration_role_id = next(
        role["id"]
        for role in client.get("/api/v1/roles").json()
        if role["name"] == "public-registration"
    )
    response = client.post(
        "/api/v1/users/register",
        json={
            "role_id": registration_role_id,
            "username": "short-password",
            "email": "short-password@example.com",
            "full_name": "Short Password",
            "password": "1234567",
        },
    )
    assert response.status_code == 422
    assert any(
        item["type"] == "string_too_short"
        for item in response.json()["error"]["details"]
    )


def test_product_crud_and_conflict_responses(client):
    category_response = client.post(
        "/api/v1/categories", json={"name": "Analgesics"}
    )
    assert category_response.status_code == 201
    category_id = category_response.json()["id"]

    product = {
        "category_id": category_id,
        "sku": "PARA-500",
        "name": "Paracetamol",
        "reorder_level": "10",
    }
    created = client.post("/api/v1/products", json=product)
    assert created.status_code == 201
    product_id = created.json()["id"]

    assert client.get("/api/v1/products").json()[0]["sku"] == "PARA-500"
    assert client.patch(
        f"/api/v1/products/{product_id}", json={"name": "Paracetamol 500 mg"}
    ).json()["name"] == "Paracetamol 500 mg"
    assert client.get("/api/v1/products/999").status_code == 404
    assert client.post("/api/v1/products", json=product).status_code == 409
    assert client.post(
        "/api/v1/products",
        json={**product, "sku": "PARA-501", "barcode": "1234567890128"},
    ).status_code == 201
    duplicate_barcode = client.post(
        "/api/v1/products",
        json={**product, "sku": "PARA-502", "barcode": "1234567890128"},
    )
    assert duplicate_barcode.status_code == 409
    assert duplicate_barcode.json()["error"]["code"] == "duplicate_barcode"
    assert duplicate_barcode.json()["detail"] == "Product barcode already exists."

    related_delete = client.delete(f"/api/v1/categories/{category_id}")
    assert related_delete.status_code == 409
    assert related_delete.json()["error"]["code"] == "related_record_conflict"


def test_user_api_never_returns_password_hash(client):
    registration_role_id = next(
        role["id"]
        for role in client.get("/api/v1/roles").json()
        if role["name"] == "public-registration"
    )
    response = client.post(
        "/api/v1/users/register",
        json={
            "role_id": registration_role_id,
            "username": "pharmacist1",
            "email": "pharmacist@example.com",
            "full_name": "Test Pharmacist",
            "password": "a-long-test-password",
        },
    )
    assert response.status_code == 201
    assert "password_hash" not in response.json()
    assert "password" not in response.json()
    assert "password_hash" not in client.get("/api/v1/users").text


def test_user_registration_reports_duplicate_fields(client):
    registration_role_id = next(
        role["id"]
        for role in client.get("/api/v1/roles").json()
        if role["name"] == "public-registration"
    )
    user_data = {
        "role_id": registration_role_id,
        "username": "ashok",
        "email": "ashok@example.com",
        "full_name": "Ashok",
        "password": "a-long-test-password",
    }

    created = client.post("/api/v1/users/register", json=user_data)
    assert created.status_code == 201
    unchanged_values = client.patch(
        f"/api/v1/users/{created.json()['id']}",
        json={"username": user_data["username"], "email": user_data["email"]},
    )
    assert unchanged_values.status_code == 200

    duplicate_username = client.post(
        "/api/v1/users/register",
        json={**user_data, "email": "different@example.com"},
    )
    assert duplicate_username.status_code == 409
    assert duplicate_username.json()["detail"] == "Username 'ashok' already exists."
    assert duplicate_username.json()["error"] == {
        "code": "duplicate_username",
        "message": "Username 'ashok' already exists.",
        "field": "username",
    }

    duplicate_email = client.post(
        "/api/v1/users/register",
        json={**user_data, "username": "different-user"},
    )
    assert duplicate_email.status_code == 409
    assert duplicate_email.json()["detail"] == (
        "Email 'ashok@example.com' already exists."
    )
    assert duplicate_email.json()["error"]["field"] == "email"


def test_missing_required_user_field_returns_422(client):
    response = client.post("/api/v1/users/register", json={"username": "missing-role"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_user_update_rejects_null_required_fields(client):
    registration_role_id = next(
        role["id"]
        for role in client.get("/api/v1/roles").json()
        if role["name"] == "public-registration"
    )
    user = client.post(
        "/api/v1/users/register",
        json={
            "role_id": registration_role_id,
            "username": "pharmacist1",
            "email": "pharmacist@example.com",
            "full_name": "Test Pharmacist",
            "password": "a-long-test-password",
        },
    )
    response = client.patch(f"/api/v1/users/{user.json()['id']}", json={"email": None})
    assert response.status_code == 422
    assert response.json()["detail"] == "email cannot be null."
