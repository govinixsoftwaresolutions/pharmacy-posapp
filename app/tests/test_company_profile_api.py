from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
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

    monkeypatch.setattr(settings, "media_directory", str(tmp_path))
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()


def test_company_profile_crud_and_single_profile_constraint(client):
    endpoint = "/api/v1/company-profile"
    assert client.get(endpoint).status_code == 200
    assert client.get(endpoint).json() is None

    created = client.post(
        endpoint,
        json={
            "company_name": "  Arogya Pharmacy  ",
            "email": "billing@arogya.example",
            "phone_number": "+91 (98765) 43210",
            "pincode": "560001",
            "gstin": "29ABCDE1234F1Z5",
            "default_print_format": "80mm",
        },
    )
    assert created.status_code == 201
    assert created.json()["id"] == 1
    assert created.json()["company_name"] == "Arogya Pharmacy"
    assert created.json()["default_print_format"] == "80mm"
    assert client.post(endpoint, json={"company_name": "Second Pharmacy"}).status_code == 409

    replaced = client.put(
        endpoint,
        json={
            "company_name": "Arogya Medicals",
            "city": "Bengaluru",
            "default_print_format": "A5",
        },
    )
    assert replaced.status_code == 200
    assert replaced.json()["company_display_name"] is None

    patched = client.patch(endpoint, json={"invoice_footer": "Thank you"})
    assert patched.status_code == 200
    assert patched.json()["company_name"] == "Arogya Medicals"
    assert patched.json()["city"] == "Bengaluru"
    assert patched.json()["invoice_footer"] == "Thank you"
    assert client.patch(endpoint, json={"company_name": None}).status_code == 422
    assert client.patch(endpoint, json={"mobile_number": "123"}).status_code == 422
    assert client.patch(endpoint, json={}).status_code == 422


def test_company_profile_validates_fields(client):
    endpoint = "/api/v1/company-profile"
    assert client.post(endpoint, json={"company_name": " "}).status_code == 422
    assert client.post(
        endpoint, json={"company_name": "Pharmacy", "email": "bad"}
    ).status_code == 422
    assert client.post(
        endpoint, json={"company_name": "Pharmacy", "phone_number": "123"}
    ).status_code == 422
    assert client.post(
        endpoint, json={"company_name": "Pharmacy", "pincode": "1234"}
    ).status_code == 422
    assert client.post(
        endpoint, json={"company_name": "Pharmacy", "gstin": "invalid"}
    ).status_code == 422


def test_company_logo_upload_and_removal(client):
    client.post("/api/v1/company-profile", json={"company_name": "Arogya"})
    content = BytesIO()
    Image.new("RGB", (4, 4), "white").save(content, format="PNG")

    uploaded = client.post(
        "/api/v1/company-profile/logo",
        files={"file": ("logo.png", content.getvalue(), "image/png")},
    )
    assert uploaded.status_code == 200
    assert uploaded.json()["company_logo"].startswith("company-logos/")
    image = client.get("/api/v1/company-profile/logo/image")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"

    invalid_type = client.post(
        "/api/v1/company-profile/logo",
        files={"file": ("logo.svg", b"<svg/>", "image/svg+xml")},
    )
    assert invalid_type.status_code == 415
    oversized = client.post(
        "/api/v1/company-profile/logo",
        files={"file": ("large.png", b"x" * (5 * 1024 * 1024 + 1), "image/png")},
    )
    assert oversized.status_code == 413
    assert client.delete("/api/v1/company-profile/logo").status_code == 204
    assert client.get("/api/v1/company-profile/logo/image").status_code == 404
    assert client.get("/api/v1/company-profile").json()["company_logo"] is None
