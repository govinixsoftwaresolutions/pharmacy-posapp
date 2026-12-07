from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import get_current_user
from app.main import app
from app.models import Customer


@pytest.fixture
def prescription_client():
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
    with test_session() as db:
        patient = Customer(
            customer_code="CUST-PRESCRIPTION-TEST",
            name="Prescription Test Patient",
            customer_name="Prescription Test Patient",
            credit_limit=Decimal("0"),
        )
        db.add(patient)
        db.commit()
        patient_id = patient.id

    with TestClient(app) as client:
        yield client, patient_id

    app.dependency_overrides.clear()
    engine.dispose()


def test_doctor_and_prescription_crud_and_duplicate_rollback(prescription_client):
    client, patient_id = prescription_client
    unauthorized = client.get("/api/v1/doctors")
    assert unauthorized.status_code == 401
    app.dependency_overrides[get_current_user] = lambda: object()

    doctor_response = client.post(
        "/api/v1/doctors",
        json={"doctor_name": "Prescription Test Doctor"},
    )
    assert doctor_response.status_code == 201, doctor_response.text
    doctor = doctor_response.json()

    doctor_read = client.get(f"/api/v1/doctors/{doctor['id']}")
    assert doctor_read.status_code == 200
    doctor_update = client.put(
        f"/api/v1/doctors/{doctor['id']}",
        json={"doctor_name": "Updated Prescription Doctor"},
    )
    assert doctor_update.status_code == 200
    assert doctor_update.json()["doctor_name"] == "Updated Prescription Doctor"

    payload = {
        "prescription_number": "RX-TEST-0001",
        "patient_id": patient_id,
        "doctor_id": doctor["id"],
        "issue_date": date.today().isoformat(),
        "items": [{"medicine_name": "Test medicine"}],
    }
    created = client.post("/api/v1/prescriptions", json=payload)
    assert created.status_code == 201, created.text
    prescription = created.json()
    assert prescription["prescription_number"] == payload["prescription_number"]

    listed = client.get("/api/v1/prescriptions")
    assert listed.status_code == 200
    assert any(item["id"] == prescription["id"] for item in listed.json())

    duplicate = client.post("/api/v1/prescriptions", json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_prescription_number"

    updated = client.put(
        f"/api/v1/prescriptions/{prescription['id']}",
        json={"notes": "Updated after duplicate rollback"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["notes"] == "Updated after duplicate rollback"

    deleted = client.delete(f"/api/v1/prescriptions/{prescription['id']}")
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/prescriptions/{prescription['id']}").status_code == 404
