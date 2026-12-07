from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app


@pytest.fixture
def gst_report_client():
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
        yield client
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.mark.parametrize(
    ("period", "expected_start"),
    [
        ("today", lambda today: today),
        ("last_7_days", lambda today: today - timedelta(days=6)),
        ("last_30_days", lambda today: today - timedelta(days=29)),
        ("last_90_days", lambda today: today - timedelta(days=89)),
        ("monthly", lambda today: today.replace(day=1)),
        (
            "quarterly",
            lambda today: date(today.year, ((today.month - 1) // 3) * 3 + 1, 1),
        ),
        (
            "financial_year",
            lambda today: date(today.year if today.month >= 4 else today.year - 1, 4, 1),
        ),
    ],
)
def test_gst_report_supported_periods(gst_report_client, period, expected_start):
    today = date.today()

    response = gst_report_client.get(
        "/api/v1/reports/gst",
        params={"period": period},
    )

    assert response.status_code == 200, response.text
    assert response.json()["start_date"] == expected_start(today).isoformat()
    assert response.json()["end_date"] == today.isoformat()
    assert response.json()["items"] == []


def test_gst_report_custom_period(gst_report_client):
    response = gst_report_client.get(
        "/api/v1/reports/gst",
        params={
            "period": "custom",
            "start_date": "2026-11-01",
            "end_date": "2026-11-20",
        },
    )

    assert response.status_code == 200
    assert response.json()["start_date"] == "2026-11-01"
    assert response.json()["end_date"] == "2026-11-20"


@pytest.mark.parametrize(
    ("params", "expected_detail"),
    [
        (
            {"period": "custom", "start_date": "2026-11-01"},
            "Both start_date and end_date are required together.",
        ),
        (
            {
                "period": "custom",
                "start_date": "2026-11-20",
                "end_date": "2026-11-01",
            },
            "start_date must be on or before end_date.",
        ),
        (
            {"period": "custom"},
            "Custom period requires start_date and end_date.",
        ),
    ],
)
def test_gst_report_rejects_invalid_date_ranges(
    gst_report_client, params, expected_detail
):
    response = gst_report_client.get("/api/v1/reports/gst", params=params)

    assert response.status_code == 422
    assert response.json()["detail"] == expected_detail


@pytest.mark.parametrize("hsn_code_id", ["0", "9999"])
def test_gst_report_rejects_invalid_hsn_code_ids(gst_report_client, hsn_code_id):
    response = gst_report_client.get(
        "/api/v1/reports/gst",
        params={"period": "last_30_days", "hsn_code_id": hsn_code_id},
    )

    assert response.status_code == 422
